"""Web document ingestion and model settings, shared with the existing dashboard."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import sqlite3
from threading import RLock
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator
from starlette.concurrency import run_in_threadpool

from src.chat.history_store import HistoryError
from src.core.settings import REPO_ROOT, load_settings, resolve_path
from src.observability.dashboard.services import model_config_service as config_service

logger = logging.getLogger(__name__)
MAX_UPLOAD = 30 * 1024 * 1024
STAGES = {"queued": "等待处理", "starting": "准备导入", "integrity": "检查文件",
          "load": "读取文档", "split": "切分正文", "transform": "整理资料",
          "embed": "生成向量", "upsert": "写入知识库", "complete": "导入完成"}
LABELS = {"openai": "OpenAI / 兼容接口", "azure": "Azure OpenAI", "deepseek": "DeepSeek",
          "qwen": "通义千问（百炼）", "ollama": "Ollama（本地）"}
DEFAULTS = {
    "llm": {"openai": {"model": "", "base_url": "https://api.openai.com/v1"},
            "qwen": {"model": "qwen-plus", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1"},
            "deepseek": {"model": "deepseek-flash", "base_url": "https://api.deepseek.com"},
            "azure": {"model": "", "base_url": ""},
            "ollama": {"model": "", "base_url": "http://localhost:11434"}},
    "embedding": {"openai": {"model": "text-embedding-3-small", "base_url": "https://api.openai.com/v1", "dimensions": 1536},
                  "qwen": {"model": "text-embedding-v4", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "dimensions": 1024},
                  "azure": {"model": "", "base_url": "", "dimensions": 1536},
                  "ollama": {"model": "", "base_url": "http://localhost:11434", "dimensions": 768}},
}


def collection_name(name: str) -> str:
    name = name.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,61}[A-Za-z0-9]", name):
        raise HistoryError("INVALID_COLLECTION", "知识库标识需为 3–63 位字母、数字、下划线或短横线，以字母数字开头和结尾。", 422)
    return name


class ModelConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: str = Field(min_length=1, max_length=32)
    model: str = Field(min_length=1, max_length=200)
    base_url: str | None = Field(default=None, max_length=500)
    azure_endpoint: str | None = Field(default=None, max_length=500)
    api_version: str | None = Field(default=None, max_length=100)
    deployment_name: str | None = Field(default=None, max_length=200)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, ge=1, le=200000)
    dimensions: int | None = Field(default=None, ge=1, le=10000)
    api_key: SecretStr | None = None

    @field_validator("provider", "model")
    @classmethod
    def required_text(cls, value):
        if not value.strip():
            raise ValueError("不能为空")
        return value.strip()

    @field_validator("base_url", "azure_endpoint")
    @classmethod
    def http_url(cls, value):
        if not value or not value.strip():
            return None
        parsed = urlsplit(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError("需要填写 HTTP 或 HTTPS 地址")
        return value.strip().rstrip("/")

    @field_validator("api_key")
    @classmethod
    def valid_secret(cls, value):
        if value and (len(value.get_secret_value()) > 4096 or any(c in value.get_secret_value() for c in "\r\n")):
            raise ValueError("密钥格式无效")
        return value


class KnowledgeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    collection_name: str


def vector_client(settings):
    import chromadb
    from chromadb.config import Settings as ChromaSettings
    path = resolve_path(settings.vector_store.persist_directory)
    if not path.exists():
        return None
    return chromadb.PersistentClient(path=str(path), settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True))


def run_ingestion(path: Path, collection: str, settings, progress) -> dict:
    from src.core.trace import TraceCollector, TraceContext
    from src.ingestion.pipeline import IngestionPipeline
    from src.libs.loader.file_integrity import SQLiteIntegrityChecker

    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    checker = SQLiteIntegrityChecker(str(resolve_path("data/db/ingestion_history.db")))
    try:
        for previous in checker.list_processed():
            if previous["file_hash"] == digest:
                if previous.get("collection") == collection:
                    return {"chunk_count": 0, "image_count": 0, "skipped": True}
                raise HistoryError("DOCUMENT_EXISTS", "相同内容已在其他知识库中导入，请使用原知识库或先移除原文档。", 409)
    finally:
        checker.close()
    trace = TraceContext(trace_type="ingestion")
    trace.metadata.update(source="web", source_path=path.name, collection=collection)
    pipeline = None
    try:
        pipeline = IngestionPipeline(settings, collection=collection)
        result = pipeline.run(str(path), trace=trace, on_progress=progress)
        if not result.success:
            raise RuntimeError("Ingestion pipeline failed: " + str(result.error))
        return {"chunk_count": result.chunk_count, "image_count": result.image_count,
                "skipped": result.stages.get("integrity", {}).get("skipped", False)}
    except Exception:
        if pipeline is not None:
            # Remove partial indexes for this newly imported document, if storage failed.
            try:
                from src.observability.dashboard.services.data_service import DataService
                DataService().delete_document(str(path), collection=collection, source_hash=digest)
            except Exception:
                logger.exception("Unable to clean partially ingested document")
        raise
    finally:
        if pipeline is not None:
            pipeline.close()
            pipeline.integrity_checker.close()
        TraceCollector().collect(trace)


class ManagementService:
    def __init__(self, root: Path = REPO_ROOT, runner=None):
        self.root = Path(root)
        self.database = self.root / "data/db/web_ingestions.sqlite3"
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.guard = RLock()
        self.active_reads = 0
        self.runner = runner or run_ingestion
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="web-import")
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS ingestions (
              id TEXT PRIMARY KEY, file_name TEXT NOT NULL, file_path TEXT NOT NULL,
              collection TEXT NOT NULL, status TEXT NOT NULL, stage TEXT NOT NULL,
              progress INTEGER NOT NULL DEFAULT 0, result_json TEXT, error TEXT,
              created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
            db.execute("UPDATE ingestions SET status='failed', error='服务曾重启，导入未完成，请重新上传。' WHERE status IN ('queued','running')")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def close(self):
        self.executor.shutdown(wait=True)

    def busy(self, collection: str | None = None) -> bool:
        with self.connect() as db:
            sql = "SELECT 1 FROM ingestions WHERE status IN ('queued','running')"
            params = ()
            if collection is not None:
                sql += " AND collection=?"
                params = (collection,)
            return db.execute(sql, params).fetchone() is not None

    def assert_idle(self, collection: str | None = None):
        if self.busy(collection):
            raise HistoryError("INGESTION_BUSY", "资料正在导入，请在完成后进行此操作。", 409)

    def assert_writable(self, collection: str | None = None):
        self.assert_idle(collection)
        if self.active_reads:
            raise HistoryError("KNOWLEDGE_BUSY", "问答或评估正在使用资料，请等待完成后再修改。", 409)

    @contextmanager
    def reading(self, collection=None):
        with self.guard:
            self.assert_idle(collection)
            self.active_reads += 1
        try:
            yield
        finally:
            with self.guard:
                self.active_reads -= 1

    @staticmethod
    def public_job(row) -> dict:
        value = dict(row)
        value.pop("file_path", None)
        value["stage_label"] = STAGES.get(value["stage"], value["stage"])
        value["result"] = json.loads(value.pop("result_json") or "null")
        return value

    def jobs(self) -> list[dict]:
        with self.connect() as db:
            return [self.public_job(row) for row in db.execute("SELECT * FROM ingestions ORDER BY created_at DESC LIMIT 30")]

    def job(self, job_id: str) -> dict:
        with self.connect() as db:
            row = db.execute("SELECT * FROM ingestions WHERE id=?", (job_id,)).fetchone()
        if row is None:
            raise HistoryError("NOT_FOUND", "导入任务不存在。", 404)
        return self.public_job(row)

    def update_job(self, job_id: str, **fields):
        fields["updated_at"] = datetime.now(timezone.utc).isoformat()
        with self.connect() as db:
            db.execute("UPDATE ingestions SET " + ",".join(f"{key}=?" for key in fields) + " WHERE id=?", (*fields.values(), job_id))

    def submit(self, name: str, collection: str, content: bytes) -> dict:
        from src.web.public_policy import require_user_key
        require_user_key(load_settings(), "embedding")
        from src.libs.loader.document_loader import DocumentLoader
        collection = collection_name(collection)
        name = Path(name.replace("\\", "/")).name
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).rstrip(". ")
        if not name or len(name) > 150 or Path(name).suffix.lower() not in DocumentLoader.SUPPORTED:
            raise HistoryError("INVALID_FILE", "请选择 PDF、TXT、MD 或 DOCX 文件，文件名不超过 150 字。", 422)
        if Path(name).stem.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(10)), *(f"LPT{i}" for i in range(10))}:
            name = "upload_" + name
        if not content or len(content) > MAX_UPLOAD:
            raise HistoryError("INVALID_FILE_SIZE", "文件不能为空，且每个文件不能超过 30 MB。", 413)
        with self.guard:
            if self.active_reads:
                raise HistoryError("KNOWLEDGE_BUSY", "问答或评估正在使用资料，请等待完成后再导入。", 409)
            settings = load_settings()
            with self.connect() as db:
                queued = db.execute("SELECT COUNT(*) FROM ingestions WHERE status IN ('queued','running')").fetchone()[0]
            if queued >= 20:
                raise HistoryError("QUEUE_FULL", "当前导入任务较多，请稍后再上传。", 429)
            job_id = uuid4().hex
            directory = self.root / "data/uploads" / job_id
            directory.mkdir(parents=True)
            path = directory / name
            path.write_bytes(content)
            now = datetime.now(timezone.utc).isoformat()
            with self.connect() as db:
                db.execute("INSERT INTO ingestions(id,file_name,file_path,collection,status,stage,created_at,updated_at) VALUES (?,?,?,?,'queued','queued',?,?)",
                           (job_id, name, str(path), collection, now, now))
            self.executor.submit(self._run, job_id, path, collection, settings)
        return self.job(job_id)

    def _run(self, job_id, path, collection, settings):
        self.update_job(job_id, status="running", stage="starting")
        def progress(stage, current, total):
            self.update_job(job_id, stage=stage, progress=max(0, min(99, int((current - 1) * 100 / max(1, total)))))
        try:
            result = self.runner(path, collection, settings, progress)
            self.update_job(job_id, status="succeeded", stage="complete", progress=100, result_json=json.dumps(result))
        except Exception as exc:
            logger.exception("Document import failed: %s", job_id)
            message = str(exc) if isinstance(exc, HistoryError) else "导入失败，请检查文件内容及模型设置后重新上传。"
            self.update_job(job_id, status="failed", error=message)

    def catalog(self):
        settings = load_settings()
        client = vector_client(settings)
        collections = [] if client is None else [item.name if hasattr(item, "name") else str(item) for item in client.list_collections()]
        locked = client is not None and any(client.get_collection(name).count() > 0 for name in collections)
        return sorted(collections), locked

    def public_settings(self):
        settings = load_settings()
        collections, locked = self.catalog()
        def public(component):
            config = getattr(settings, component)
            value = {key: val for key, val in asdict(config).items() if key != "api_key"}
            value["key_configured"] = bool(config.api_key) or config_service.api_key_is_configured(config.provider)
            value["providers"] = [{"id": name, "label": LABELS.get(name, name),
                "key_configured": config_service.api_key_is_configured(name),
                "requires_key": config_service.api_key_env_name(name) is not None,
                "defaults": DEFAULTS.get(component, {}).get(name, {})}
                for name in config_service.get_provider_options(component)]
            return value
        return {"llm": public("llm"), "embedding": public("embedding"), "embedding_locked": locked,
                "default_collection": settings.vector_store.collection_name, "collections": collections,
                "import_busy": self.busy()}

    def candidate(self, component: str, body: ModelConfig):
        from src.web.public_policy import validate_model_url
        validate_model_url(body.base_url)
        validate_model_url(body.azure_endpoint)
        if body.provider not in config_service.get_provider_options(component):
            raise HistoryError("INVALID_PROVIDER", "此服务商尚未接入，请选择列表中的服务商。", 422)
        if body.provider == "azure" and (not body.azure_endpoint or not body.deployment_name or not body.api_version):
            raise HistoryError("INVALID_CONFIG", "Azure 需要填写 Endpoint、部署名称及 API 版本。", 422)
        settings = load_settings()
        values = body.model_dump(exclude={"api_key"}, exclude_none=True)
        values = {k: v for k, v in values.items() if k in asdict(getattr(settings, component))}
        if component == "llm":
            values.pop("dimensions", None)
        else:
            values.pop("temperature", None)
            values.pop("max_tokens", None)
        # Clear fields that belong to the previous provider.
        if body.provider != "azure":
            values.update(azure_endpoint=None, api_version=None, deployment_name=None)
        else:
            values["base_url"] = None
        if body.base_url is None and body.provider != "azure":
            values["base_url"] = None
        config = replace(getattr(settings, component), **values)
        return settings, config, values

    def save_model(self, component: str, body: ModelConfig):
        with self.guard:
            self.assert_writable()
            settings, config, values = self.candidate(component, body)
            key = body.api_key.get_secret_value().strip() if body.api_key else ""
            if key and config_service.api_key_env_name(body.provider) is None:
                raise HistoryError("INVALID_CONFIG", "此服务商不使用 API Key，请清空密钥输入。", 422)
            if component == "embedding":
                keys = ("provider", "model", "dimensions", "base_url", "azure_endpoint", "deployment_name")
                changed = any(getattr(settings.embedding, key) != getattr(config, key) for key in keys)
                if changed and self.catalog()[1]:
                    raise HistoryError("EMBEDDING_IN_USE", "已有资料使用当前向量模型，请先移除资料后更换向量模型；回答模型可以随时切换。", 409)
            config_service.save_component_settings(component, values)
            if key:
                config_service.save_provider_api_key(body.provider, key)
            if component == "embedding" and changed:
                # Empty Chroma collections can still retain the old vector dimension.
                # Recreate those empty indexes on the next import.
                client = vector_client(settings)
                if client is not None:
                    for item in client.list_collections():
                        name = item.name if hasattr(item, "name") else str(item)
                        if client.get_collection(name).count() == 0:
                            client.delete_collection(name)
            return self.public_settings()

    def test_model(self, component: str, body: ModelConfig):
        from src.libs.llm import LLMFactory, Message
        from src.libs.embedding import EmbeddingFactory
        with self.guard:
            self.assert_writable()
            settings, config, _ = self.candidate(component, body)
            # Unsaved input keys are passed to this test only and never returned.
            candidate = replace(settings, **{component: replace(config, api_key=None)})
            key = body.api_key.get_secret_value().strip() if body.api_key else None
            if not key and getattr(settings, component).provider == body.provider:
                key = getattr(settings, component).api_key
            options = {"api_key": key} if key else {}
            try:
                if component == "llm":
                    response = LLMFactory.create(candidate, **options).chat([Message(role="user", content="请只回复：连接成功")], max_tokens=32, temperature=0)
                    if not response.content.strip():
                        raise ValueError("Empty model response")
                else:
                    vectors = EmbeddingFactory.create(candidate, **options).embed(["连接测试"])
                    if len(vectors) != 1 or len(vectors[0]) != config.dimensions:
                        raise ValueError("Embedding dimensions do not match configuration")
                return {"success": True, "message": "连接成功，当前配置可以正常调用。"}
            except Exception as exc:
                logger.warning("Model connection test failed (%s)", type(exc).__name__)
                raise HistoryError("MODEL_TEST_FAILED", "连接测试失败，请核对服务地址、模型名称、密钥及向量维度。", 503) from exc


router = APIRouter(prefix="/api/v1")


@router.get("/settings")
def settings_get(request: Request):
    return request.app.state.management.public_settings()


@router.put("/settings/knowledge")
def knowledge_save(body: KnowledgeConfig, request: Request):
    manager = request.app.state.management
    with manager.guard:
        manager.assert_writable()
        config_service.save_component_settings("vector_store", {"collection_name": collection_name(body.collection_name)})
        return manager.public_settings()


@router.put("/settings/{component}")
def settings_save(component: Literal["llm", "embedding"], body: ModelConfig, request: Request):
    return request.app.state.management.save_model(component, body)


@router.post("/settings/{component}/test")
def settings_test(component: Literal["llm", "embedding"], body: ModelConfig, request: Request):
    return request.app.state.management.test_model(component, body)


@router.post("/ingestions", status_code=202)
async def upload(request: Request, collection: str = Form(...), file: UploadFile = File(...)):
    try:
        content = await file.read(MAX_UPLOAD + 1)
        return await run_in_threadpool(request.app.state.management.submit, file.filename or "", collection, content)
    finally:
        await file.close()


@router.get("/ingestions")
def jobs_get(request: Request):
    return {"items": request.app.state.management.jobs()}


@router.get("/ingestions/{job_id}")
def job_get(job_id: str, request: Request):
    return request.app.state.management.job(job_id)


@router.get("/documents")
def documents(request: Request, collection: str = Query(...)):
    from src.observability.dashboard.services.data_service import DataService
    collection = collection_name(collection)
    if collection not in request.app.state.management.catalog()[0]:
        return {"items": []}
    values = DataService().list_documents(collection)
    return {"items": [{"id": doc["source_hash"], "file_name": Path(doc["source_path"]).name,
        "collection": collection, "chunk_count": doc["chunk_count"], "image_count": doc["image_count"],
        "processed_at": doc["processed_at"]} for doc in values if doc["chunk_count"] > 0]}


@router.delete("/documents/{document_id}")
def document_delete(document_id: str, request: Request, collection: str = Query(...)):
    from src.observability.dashboard.services.data_service import DataService
    manager = request.app.state.management
    collection = collection_name(collection)
    with manager.guard:
        manager.assert_writable(collection)
        if collection not in manager.catalog()[0]:
            raise HistoryError("NOT_FOUND", "知识库不存在。", 404)
        service = DataService()
        doc = next((d for d in service.list_documents(collection) if d["source_hash"] == document_id), None)
        if doc is None:
            raise HistoryError("NOT_FOUND", "文档不存在。", 404)
        result = service.delete_document(doc["source_path"], collection=collection, source_hash=document_id)
        if not result.success:
            raise HistoryError("DELETE_INCOMPLETE", "部分数据未能移除，请稍后重试。", 503)
        path = Path(doc["source_path"]).resolve()
        if path.is_relative_to((manager.root / "data/uploads").resolve()):
            path.unlink(missing_ok=True)
        return {"deleted": True}
