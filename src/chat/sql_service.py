"""Direct MySQL access for the Agent. No MCP, unrestricted SQL, or client secrets."""
from __future__ import annotations

from contextlib import contextmanager
import ctypes
from datetime import date, datetime
from decimal import Decimal
import json
import os
from pathlib import Path
import re
from threading import BoundedSemaphore, RLock
import time

from cryptography.fernet import Fernet
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
import sqlglot
from sqlglot import exp
from sqlglot.errors import ErrorLevel
from sqlglot.optimizer.scope import traverse_scope

from src.chat.chat_service import ChatServiceError
from src.chat.history_store import HistoryError

DEFAULT_TABLES = ["customers", "products", "orders", "order_items", "refunds"]
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
QUERY_TIMEOUT_MS = 10000
MAX_ROWS = 200
MAX_BYTES = 48000
FUNCTIONS = set("""SUM AVG MIN MAX COUNT ROUND ABS CEIL CEILING FLOOR MOD POWER SQRT
    COALESCE IF IFNULL NULLIF CASE CAST TRY_CAST CONVERT CONCAT CONCAT_WS LOWER UPPER
    TRIM LTRIM RTRIM SUBSTRING SUBSTR LENGTH CHAR_LENGTH CHARACTER_LENGTH REPLACE
    YEAR MONTH DAY DAY_OF_MONTH DAYOFMONTH HOUR MINUTE SECOND QUARTER WEEK WEEK_OF_YEAR
    DATE DATE_FORMAT TIME_TO_STR STR_TO_DATE STR_TO_TIME DATE_ADD DATE_SUB DATE_DIFF
    DATEDIFF TIMESTAMPDIFF TIMESTAMP_DIFF EXTRACT CURRENT_DATE CURRENT_TIMESTAMP NOW
    ROW_NUMBER RANK DENSE_RANK LAG LEAD FIRST_VALUE LAST_VALUE NTILE
    STR_POSITION INSTR STR_TO_UNIX UNIX_TO_STR TS_OR_DS_TO_DATE TS_OR_DS_ADD
    DATE_TRUNC TIMESTAMP_TRUNC TIME_STR_TO_TIME INTERVAL TS_OR_DS_TO_TIMESTAMP
    AND OR NOT EXISTS""".split())


class DatabaseConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = False
    host: str = Field(default="127.0.0.1", min_length=1, max_length=253)
    port: int = Field(default=3306, ge=1, le=65535)
    database: str = "rag_demo_shop"
    username: str = Field(default="rag_demo_reader", min_length=1, max_length=64)
    password: SecretStr | None = None
    collection: str = Field(default="", max_length=256)
    allowed_tables: list[str] = Field(default_factory=lambda: DEFAULT_TABLES.copy(), min_length=1, max_length=100)

    @field_validator("database")
    @classmethod
    def identifier(cls, value):
        if not IDENTIFIER.fullmatch(value):
            raise ValueError("数据库名称格式无效")
        if value.lower() in {"mysql", "sys", "performance_schema", "information_schema"}:
            raise ValueError("不能连接系统库")
        return value

    @field_validator("allowed_tables")
    @classmethod
    def tables(cls, values):
        if any(not IDENTIFIER.fullmatch(value) for value in values):
            raise ValueError("表名格式无效")
        return list(dict.fromkeys(values))

    @field_validator("host", "username")
    @classmethod
    def connection_text(cls, value):
        if not value.strip() or any(c.isspace() for c in value) or any(c in value for c in "/\\@'\";:"):
            raise ValueError("连接信息格式无效")
        return value.strip()

    @field_validator("password")
    @classmethod
    def password_length(cls, value):
        if value and len(value.get_secret_value()) > 4096:
            raise ValueError("密码过长")
        return value

    @model_validator(mode="after")
    def ready(self):
        if self.username.lower() in {"root", "mysql.sys", "mysql.session"}:
            raise ValueError("请使用单独的只读账号")
        if self.enabled and not self.collection:
            raise ValueError("启用数据源前需要绑定指标说明所在知识库")
        return self


def _dpapi(data: bytes, decrypt=False) -> bytes:
    """Windows key material is bound to the current OS user, not the repository."""
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]
    buffer = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    incoming, outgoing = Blob(len(data), buffer), Blob()
    fn = ctypes.windll.crypt32.CryptUnprotectData if decrypt else ctypes.windll.crypt32.CryptProtectData
    fn.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    fn.restype = wintypes.BOOL
    if not fn(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise OSError("Unable to access local database credential")
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        ctypes.windll.kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        ctypes.windll.kernel32.LocalFree(ctypes.cast(outgoing.data, ctypes.c_void_p))


def normalize_sql(sql: str, config: DatabaseConfig, described: set[str]) -> tuple[str, set[str]]:
    """Parse/resolve real table references, reject mutations/functions/hints, bound output."""
    try:
        if not sql.strip() or len(sql) > 12000:
            raise ValueError()
        statements = sqlglot.parse(sql, read="mysql", error_level=ErrorLevel.RAISE)
        if len(statements) != 1 or not isinstance(statements[0], (exp.Select, exp.Union)):
            raise ValueError()
        tree = statements[0]
        blocked = {"Into", "Lock", "Command", "Insert", "Update", "Delete", "Drop", "Create",
                   "Alter", "Merge", "Set", "Use", "Parameter", "SessionParameter", "Placeholder",
                   "Grant", "Revoke", "Execute", "Transaction", "Commit", "Rollback", "Hint"}
        for node in tree.walk():
            if node.__class__.__name__ in blocked or node.comments:
                raise ValueError()
            if isinstance(node, exp.With) and node.args.get("recursive"):
                raise ValueError()
            if isinstance(node, exp.Func):
                name = node.name.upper() if isinstance(node, exp.Anonymous) else node.sql_name()
                if name not in FUNCTIONS:
                    raise ValueError(f"Unsupported function: {name}")
        referenced = set()
        for scope in traverse_scope(tree):
            for _, source in scope.selected_sources.values():
                if isinstance(source, exp.Table):
                    if source.catalog or (source.db and source.db != config.database):
                        raise ValueError()
                    if source.name not in config.allowed_tables:
                        raise ValueError()
                    referenced.add(source.name)
        if not referenced or not referenced.issubset(described):
            raise ValueError()
        limit = tree.args.get("limit")
        count = MAX_ROWS + 1
        if limit:
            expression = limit.expression
            if not isinstance(expression, exp.Literal) or not expression.is_int or int(expression.this) < 0:
                raise ValueError()
            count = min(count, int(expression.this))
        tree = tree.limit(count, copy=True)
        return tree.sql(dialect="mysql"), referenced
    except Exception as exc:
        raise ChatServiceError("SQL 未通过只读校验。请先查看表结构，只查询已开放的表；不支持多语句、系统库、变量、自定义函数或查询提示。", "SQL_NOT_ALLOWED") from exc


def json_value(value):
    if isinstance(value, Decimal):
        return str(value)  # Preserve DECIMAL precision; never float financial values.
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, bytes):
        return "[二进制内容已省略]"
    return value


class DatabaseService:
    def __init__(self, store, root: Path, connect=None):
        self.store, self.root = store, Path(root)
        self.connector = connect
        self.guard = RLock()
        self.slots = BoundedSemaphore(2)

    def _fernet(self):
        path = self.root / "data/secrets/mysql.key"
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            key = Fernet.generate_key()
            data = _dpapi(key) if os.name == "nt" else key
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                pass
            else:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(data)
        data = path.read_bytes()
        return Fernet(_dpapi(data, decrypt=True) if os.name == "nt" else data)

    def config(self) -> DatabaseConfig:
        raw = self.store.get_setting("mysql_source", "")
        if not raw:
            return DatabaseConfig()
        try:
            value = json.loads(raw)
            encrypted = value.pop("password_encrypted", None)
            value["password"] = self._fernet().decrypt(encrypted.encode()).decode() if encrypted else None
            return DatabaseConfig.model_validate(value)
        except Exception as exc:
            raise HistoryError("DATABASE_CONFIG_UNAVAILABLE", "无法读取本机数据源配置，请重新配置连接。", 503) from exc

    def public_config(self):
        config = self.config()
        return {**config.model_dump(exclude={"password"}), "password_configured": bool(config.password)}

    def resolve(self, body: DatabaseConfig) -> DatabaseConfig:
        old = self.config()
        password = body.password
        if not password or not password.get_secret_value():
            # Do not copy a secret into an unrelated host or account when editing settings.
            if (body.host, body.port, body.username) == (old.host, old.port, old.username):
                password = old.password
        if not password or not password.get_secret_value():
            raise HistoryError("DATABASE_PASSWORD_REQUIRED", "请在本机填写只读账号密码。", 422)
        return body.model_copy(update={"password": password})

    def save(self, body: DatabaseConfig):
        with self.guard:
            config = self.resolve(body)
            self.inspect(config)  # Enabling/saving requires a successful real connection and privilege check.
            raw = config.model_dump(exclude={"password"})
            raw["password_encrypted"] = self._fernet().encrypt(config.password.get_secret_value().encode()).decode()
            self.store.set_setting("mysql_source", json.dumps(raw, ensure_ascii=False))
            return self.public_config()

    def disable(self):
        with self.guard:
            value = self.store.get_setting("mysql_source", "")
            if value:
                raw = json.loads(value)
                raw["enabled"] = False
                self.store.set_setting("mysql_source", json.dumps(raw, ensure_ascii=False))
        return self.public_config()

    @contextmanager
    def session(self, config):
        from src.web.public_policy import validate_database_host
        validate_database_host(config.host)
        if not self.slots.acquire(blocking=False):
            raise ChatServiceError("数据查询正在处理中，请稍后重试。", "DATABASE_BUSY")
        connection = None
        try:
            import pymysql
            connector = self.connector or pymysql.connect
            connection = connector(host=config.host, port=config.port, user=config.username,
                password=config.password.get_secret_value() if config.password else "", database=config.database,
                charset="utf8mb4", connect_timeout=5, read_timeout=15, write_timeout=5,
                autocommit=False, local_infile=False, cursorclass=pymysql.cursors.SSCursor)
            with connection.cursor() as cursor:
                cursor.execute("SET SESSION max_execution_time = 10000")
                cursor.execute("SET SESSION lock_wait_timeout = 5")
                cursor.execute("START TRANSACTION READ ONLY")
            yield connection
        except (HistoryError, ChatServiceError):
            raise
        except Exception as exc:
            code = exc.args[0] if exc.args else None
            if code in {3024, 1205, 2013}:
                raise ChatServiceError("查询超时，请缩小时间范围或简化查询。", "SQL_TIMEOUT") from exc
            if code in {1064, 1054, 1146, 1052, 1055, 1305, 1142}:
                raise ChatServiceError("查询无法执行，请根据已查看的表结构修正字段、关联或分组。", "SQL_QUERY_FAILED") from exc
            raise ChatServiceError("无法连接或读取 MySQL，请在数据源管理中检查服务、只读账号和数据库。", "DATABASE_UNAVAILABLE") from exc
        finally:
            try:
                if connection is not None:
                    connection.rollback()
            except Exception:
                pass
            finally:
                try:
                    if connection is not None:
                        connection.close()
                finally:
                    self.slots.release()

    @staticmethod
    def _privileges(connection):
        with connection.cursor() as cursor:
            cursor.execute("SHOW GRANTS")
            grants = [row[0] for row in cursor.fetchall()]
        # A dedicated SELECT-only account: reject roles, grant options, write/admin permissions.
        if not grants or any(not re.match(r"^GRANT (?:USAGE|SELECT) ON .+ TO .+$", grant, re.I)
                             or "WITH GRANT OPTION" in grant.upper() for grant in grants):
            raise ChatServiceError("当前账号权限过大或包含角色，请使用仅有 SELECT 权限的独立只读账号。", "DATABASE_NOT_READONLY")

    def inspect(self, config):
        with self.session(config) as connection:
            self._privileges(connection)
            with connection.cursor() as cursor:
                placeholders = ",".join(["%s"] * len(config.allowed_tables))
                cursor.execute("SELECT TABLE_NAME, TABLE_COMMENT FROM information_schema.TABLES "
                    f"WHERE TABLE_SCHEMA=%s AND TABLE_TYPE='BASE TABLE' AND TABLE_NAME IN ({placeholders}) ORDER BY TABLE_NAME",
                    (config.database, *config.allowed_tables))
                tables = [{"name": row[0], "comment": row[1]} for row in cursor.fetchall()]
        if {row["name"] for row in tables} != set(config.allowed_tables):
            raise ChatServiceError("部分开放表不存在或账号无权读取，请核对表名和 SELECT 授权。", "DATABASE_TABLES_UNAVAILABLE")
        return tables

    def schema(self, config, search="", tables=None):
        catalog = self.inspect(config)
        matches = [row for row in catalog if search.casefold() in (row["name"] + " " + row["comment"]).casefold()]
        if not tables:
            return {"tables": matches[:20], "total": len(matches), "described": [],
                    "message": "用 tables 参数指定至多 5 张表读取字段和外键，之后才能查询。"}
        if len(tables) > 5 or not set(tables).issubset(config.allowed_tables):
            raise ChatServiceError("每次最多查看五张已开放表。", "SQL_NOT_ALLOWED")
        result = []
        with self.session(config) as connection:
            for table in tables:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, COLUMN_KEY, COLUMN_COMMENT "
                        "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s ORDER BY ORDINAL_POSITION",
                        (config.database, table))
                    columns = [dict(zip(["name", "type", "nullable", "key", "comment"], row)) for row in cursor.fetchall()]
                    cursor.execute("SELECT COLUMN_NAME, REFERENCED_TABLE_NAME, REFERENCED_COLUMN_NAME "
                        "FROM information_schema.KEY_COLUMN_USAGE WHERE TABLE_SCHEMA=%s AND TABLE_NAME=%s "
                        "AND REFERENCED_TABLE_NAME IS NOT NULL", (config.database, table))
                    keys = [dict(zip(["column", "target_table", "target_column"], row)) for row in cursor.fetchall()]
                # Do not reveal relations to tables outside the allowlist.
                keys = [key for key in keys if key["target_table"] in config.allowed_tables]
                result.append({"name": table, "columns": columns[:80], "foreign_keys": keys,
                               "columns_truncated": len(columns) > 80})
        return {"tables": result, "total": len(result), "described": tables}

    def query(self, config, sql, described):
        executed, tables = normalize_sql(sql, config, described)
        started = time.monotonic()
        with self.session(config) as connection:
            self._privileges(connection)
            with connection.cursor() as cursor:
                cursor.execute(executed)
                columns = [column[0] for column in cursor.description]
                if len(columns) > 30 or len(set(columns)) != len(columns):
                    raise ChatServiceError("结果列过多或存在同名列，请使用明确字段与唯一别名。", "SQL_RESULT_INVALID")
                raw = cursor.fetchmany(MAX_ROWS + 1)
                truncated = len(raw) > MAX_ROWS
                rows, used = [], 0
                for raw_row in raw[:MAX_ROWS]:
                    row = [json_value(value) for value in raw_row]
                    if any(isinstance(value, str) and len(value) > 1000 for value in row):
                        truncated = True
                        break
                    size = len(json.dumps(row, ensure_ascii=False).encode())
                    if used + size > MAX_BYTES:
                        truncated = True
                        break
                    rows.append(row)
                    used += size
        return {"sql": executed, "tables": sorted(tables), "columns": columns, "rows": rows,
                "row_count": len(rows), "truncated": truncated,
                "queried_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "elapsed_ms": round((time.monotonic() - started) * 1000),
                "status": "truncated" if truncated else "ok" if rows else "empty"}
