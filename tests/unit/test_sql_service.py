"""SQL boundary tests: parse/resolution, credentials, budgets, driver result handling."""
from decimal import Decimal
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from src.chat.chat_service import ChatServiceError
from src.chat.history_store import ChatHistoryStore, HistoryError
from src.chat.sql_service import DatabaseConfig, DatabaseService, MAX_ROWS, normalize_sql


@pytest.fixture
def config():
    return DatabaseConfig(password="unit-password", collection="shop", enabled=True)


@pytest.mark.parametrize("sql", [
    "SELECT COUNT(*) AS n FROM orders",
    "SELECT DATE_FORMAT(paid_at, '%Y-%m') AS month, SUM(paid_amount) AS sales FROM orders GROUP BY month",
    "WITH r AS (SELECT order_item_id,SUM(refund_amount) AS amount FROM refunds GROUP BY order_item_id) "
    "SELECT SUM(i.paid_amount-COALESCE(r.amount,0)) AS net FROM order_items i LEFT JOIN r ON r.order_item_id=i.order_item_id",
    "SELECT customer_id FROM orders UNION SELECT customer_id FROM customers",
    "SELECT o.order_id FROM rag_demo_shop.orders o WHERE EXISTS (SELECT 1 FROM order_items i WHERE i.order_id=o.order_id)",
])
def test_select_and_cte_queries_are_bounded(config, sql):
    executed, tables = normalize_sql(sql, config, set(config.allowed_tables))
    assert executed.endswith(f"LIMIT {MAX_ROWS + 1}")
    assert tables and tables.issubset(config.allowed_tables)


@pytest.mark.parametrize("sql", [
    "DELETE FROM orders", "UPDATE orders SET paid_amount=0", "DROP TABLE orders",
    "SELECT * FROM orders; SELECT * FROM customers", "SELECT * FROM mysql.user",
    "SELECT * FROM other.orders", "SELECT * FROM orders FOR UPDATE", "SELECT * FROM orders LOCK IN SHARE MODE",
    "SELECT * FROM orders INTO OUTFILE '/tmp/leak'", "SELECT * INTO @x FROM orders",
    "SELECT @@version FROM orders", "SELECT @x:=order_id FROM orders",
    "SELECT SLEEP(10) FROM orders", "SELECT LOAD_FILE('/tmp/secret') FROM orders",
    "SELECT GET_LOCK('x',10) FROM orders", "SELECT custom_udf(order_id) FROM orders",
    "SELECT /*+ MAX_EXECUTION_TIME(0) */ * FROM orders", "SELECT * FROM orders -- hint",
    "SELECT * FROM orders WHERE EXISTS (SELECT 1 FROM secret)",
    "WITH x AS (SELECT * FROM other.orders) SELECT * FROM x",
    "WITH RECURSIVE x AS (SELECT 1 UNION ALL SELECT 1 FROM x) SELECT * FROM x",
    "SELECT * FROM orders LIMIT @n", "SELECT * FROM secret", "SELECT 1",
])
def test_unsafe_or_out_of_scope_queries_rejected(config, sql):
    with pytest.raises(ChatServiceError) as error:
        normalize_sql(sql, config, set(config.allowed_tables))
    assert error.value.code == "SQL_NOT_ALLOWED"


def test_schema_must_have_been_read_and_existing_limit_preserved(config):
    with pytest.raises(ChatServiceError):
        normalize_sql("SELECT * FROM orders", config, set())
    sql, _ = normalize_sql("SELECT * FROM orders LIMIT 10", config, {"orders"})
    assert sql.endswith("LIMIT 10")
    sql, _ = normalize_sql("SELECT * FROM orders LIMIT 999999", config, {"orders"})
    assert sql.endswith(f"LIMIT {MAX_ROWS + 1}")


class Cursor:
    def __init__(self, connection):
        self.connection = connection
        self.description = [("category",), ("net_sales",)]
        self.statement = ""

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def execute(self, sql, params=None):
        self.statement = sql
        self.connection.executed.append((sql, params))
        if self.connection.error and sql.startswith("SELECT") and "information_schema" not in sql:
            raise self.connection.error

    def fetchall(self):
        if self.statement == "SHOW GRANTS":
            return [(grant,) for grant in self.connection.grants]
        if "information_schema.TABLES" in self.statement:
            return [(name, "模拟表") for name in self.connection.tables]
        if "information_schema.COLUMNS" in self.statement:
            return [("order_id", "bigint", "NO", "PRI", "订单号")]
        return []

    def fetchmany(self, count):
        assert count == MAX_ROWS + 1
        return self.connection.rows[:count]


class Connection:
    def __init__(self):
        self.executed = []
        self.grants = ["GRANT USAGE ON *.* TO `reader`@`localhost`", "GRANT SELECT ON `rag_demo_shop`.* TO `reader`@`localhost`"]
        self.tables = DatabaseConfig().allowed_tables
        self.rows = [("家居", Decimal("123.40"))]
        self.closed = False
        self.error = None

    def cursor(self):
        return Cursor(self)

    def rollback(self):
        pass

    def close(self):
        self.closed = True


@pytest.fixture
def service(tmp_path):
    connection = Connection()
    connector = Mock(return_value=connection)
    store = ChatHistoryStore(tmp_path / "chat.db")
    return DatabaseService(store, tmp_path, connector), connection, connector


def test_credentials_encrypted_persisted_and_never_returned(service, config):
    db, _, connector = service
    result = db.save(config)
    assert result["password_configured"] and "password" not in result
    assert "unit-password" not in db.store.get_setting("mysql_source")
    assert db.config().password.get_secret_value() == "unit-password"
    assert db.resolve(config.model_copy(update={"password": None})).password.get_secret_value() == "unit-password"
    with pytest.raises(HistoryError):
        db.resolve(config.model_copy(update={"host": "other-host", "password": None}))
    assert connector.call_args.kwargs["read_timeout"] == 15
    assert db.disable()["enabled"] is False
    assert db.config().password.get_secret_value() == "unit-password"


def test_driver_uses_readonly_transaction_and_exact_decimals(service, config):
    db, conn, _ = service
    result = db.query(config, "SELECT category,SUM(paid_amount) AS net_sales FROM products JOIN order_items USING(product_id) GROUP BY category", set(config.allowed_tables))
    assert result["rows"] == [["家居", "123.40"]] and result["truncated"] is False
    statements = [sql for sql, _ in conn.executed]
    assert "START TRANSACTION READ ONLY" in statements
    assert "SET SESSION max_execution_time = 10000" in statements
    assert conn.closed


def test_row_and_payload_truncation_is_explicit(service, config):
    db, conn, _ = service
    conn.rows = [("品类", Decimal("1.10"))] * (MAX_ROWS + 1)
    result = db.query(config, "SELECT * FROM products", {"products"})
    assert result["row_count"] == MAX_ROWS and result["truncated"] and result["status"] == "truncated"
    conn.rows = [("x" * 1001, 1)]
    result = db.query(config, "SELECT * FROM products", {"products"})
    assert result["truncated"] and not result["rows"]


@pytest.mark.parametrize("grant", [
    "GRANT SELECT, UPDATE ON `rag_demo_shop`.* TO `reader`@`localhost`",
    "GRANT ALL PRIVILEGES ON *.* TO `reader`@`localhost`",
    "GRANT `some_role`@`%` TO `reader`@`localhost`",
    "GRANT SELECT ON *.* TO `reader`@`localhost` WITH GRANT OPTION",
])
def test_write_admin_or_role_permissions_rejected(service, config, grant):
    db, conn, _ = service
    conn.grants = [grant]
    with pytest.raises(ChatServiceError) as error:
        db.inspect(config)
    assert error.value.code == "DATABASE_NOT_READONLY"


def test_metadata_search_and_describe_only_allowlisted_tables(service, config):
    db, conn, _ = service
    assert db.schema(config, search="order")["total"] == 2
    result = db.schema(config, tables=["orders"])
    assert result["described"] == ["orders"] and result["tables"][0]["columns"][0]["name"] == "order_id"
    with pytest.raises(ChatServiceError):
        db.schema(config, tables=["secret"])


def test_driver_errors_are_classified_without_raw_messages(service, config):
    db, conn, _ = service
    for code, expected in [(1064, "SQL_QUERY_FAILED"), (3024, "SQL_TIMEOUT"), (1045, "DATABASE_UNAVAILABLE")]:
        conn.error = Exception(code, "unit-password C:/private/database")
        with pytest.raises(ChatServiceError) as error:
            db.query(config, "SELECT * FROM orders", {"orders"})
        assert error.value.code == expected and "unit-password" not in str(error.value)


def test_sql_example_files_pass_the_same_validator(config):
    from src.chat.sql_service import normalize_sql
    from scripts.prepare_sql_demo import ROOT
    import sqlglot
    sql = (ROOT / "docs/sql_demo/03_analysis_examples.sql").read_text(encoding="utf-8")
    # Agent must use literal dates: variables/comments in human-oriented examples are not allowed.
    sql = "\n".join(line for line in sql.splitlines() if not line.startswith("--"))
    sql = sql.replace("@as_of", "'2026-11-01 00:00:00'")
    statements = sqlglot.parse(sql, read="mysql")
    for tree in statements:
        if isinstance(tree, (sqlglot.exp.Select, sqlglot.exp.Union)):
            normalize_sql(tree.sql(dialect="mysql"), config, set(config.allowed_tables))
