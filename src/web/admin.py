"""React administration: existing data/trace stores and durable evaluation jobs."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import logging
import math
from pathlib import Path
import re
import sqlite3
import time
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated

from src.chat.chat_service import ChatService
from src.chat.history_store import HistoryError
from src.core.settings import REPO_ROOT, load_settings
from src.web.management import collection_name

logger = logging.getLogger(__name__)
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
METRICS = {"custom": ["hit_rate", "mrr"],
           "ragas": ["faithfulness", "answer_relevancy", "context_precision"]}
PATH_KEYS = {"source", "source_path", "file_path", "path", "source_file", "persist_directory", "test_set_path"}


def public_data(value, key=""):
    """Legacy traces may contain paths, exception messages and credentials."""
    if any(word in key.lower() for word in ("api_key", "secret", "password", "authorization", "access_token")):
        return "[已隐藏]"
    if key.lower() in {"error", "exception", "traceback", "fallback_reason", "error_message"}:
        return "执行失败，请检查模型设置或服务日志。" if value else value
    if isinstance(value, dict):
        return {k: public_data(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [public_data(v, key) for v in value]
    if isinstance(value, str):
        if key in PATH_KEYS:
            return value.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
        # Catch paths embedded inside legacy chunk metadata and error strings too.
        value = re.sub(r"(?i)\b[A-Z]:[/\\][^\s\"<>|]+", "[本机路径]", value)
        value = re.sub(r"(?<![\w:/])/(?:home|Users|tmp|var|etc|opt|root)/[^\s\"<>]+", "[本机路径]", value)
        return re.sub(r"\bsk-[A-Za-z0-9_-]{8,}", "[已隐藏]", value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def read_jsonl(path):
    if not path.is_file():
        return []
    rows = []
    with path.open(encoding="utf-8", errors="replace") as source:
        for line in source:
            try:
                row = json.loads(line)
                if isinstance(row, dict):
                    rows.append(row)
            except (ValueError, TypeError):
                continue
    return rows


def page_of(items, page, limit):
    return {"items": items[(page - 1) * limit:page * limit], "total": len(items), "page": page, "limit": limit}


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TestCase(Payload):
    query: Text = Field(max_length=4000)
    expected_chunk_ids: list[Annotated[str, StringConstraints(max_length=500)]] = Field(default_factory=list, max_length=100)
    expected_sources: list[str] = Field(default_factory=list, max_length=100)
    reference_answer: str | None = Field(default=None, max_length=20000)
    answer: str | None = Field(default=None, max_length=20000)


class Evaluation(Payload):
    collection: Text = Field(max_length=63)
    backend: Literal["custom", "ragas", "composite"] = "custom"
    top_k: int = Field(default=5, ge=1, le=20)
    test_cases: list[TestCase] = Field(min_length=1, max_length=50)
    name: Text = Field(default="网页评估", max_length=80)


class Prompt(Payload):
    system_prompt: Text = Field(max_length=20000)


class Reset(Payload):
    confirmation: Literal["清空全部知识库"]


class ChatMode(Payload):
    mode: Literal["agent", "rag"]


def ragas_available():
    return importlib.util.find_spec("ragas") is not None


def evaluate_cases(body: Evaluation, settings, progress):
    """Use the same retriever and evaluators, without EvalRunner's error/answer fallbacks."""
    from src.core.query_engine.retrieval_service import RetrievalService
    from src.libs.evaluator.custom_evaluator import CustomEvaluator
    from src.observability.evaluation.ragas_evaluator import RagasEvaluator

    evaluators = []
    if body.backend in {"custom", "composite"}:
        evaluators.append(CustomEvaluator(settings, metrics=METRICS["custom"]))
    if body.backend in {"ragas", "composite"}:
        evaluators.append(RagasEvaluator(settings, metrics=METRICS["ragas"]))
    retriever = RetrievalService(settings)
    results = []
    started = time.monotonic()
    for i, case in enumerate(body.test_cases):
        tick = time.monotonic()
        evidence = retriever.retrieve(case.query, top_k=body.top_k, collection=body.collection, source="web_evaluation")
        chunks = [{"id": r.chunk_id, "text": r.text, "metadata": r.metadata} for r in evidence.results]
        # LLM-as-judge evaluates the user's actual answer, never concatenated chunks.
        scores = {}
        for evaluator in evaluators:
            if not chunks and isinstance(evaluator, CustomEvaluator):
                scores.update(hit_rate=0.0, mrr=0.0)
                continue
            scores.update(evaluator.evaluate(query=case.query, retrieved_chunks=chunks,
                generated_answer=case.answer, ground_truth={"ids": case.expected_chunk_ids}))
        expected = METRICS["custom"] if body.backend == "custom" else METRICS["ragas"]
        if body.backend == "composite":
            expected = METRICS["custom"] + METRICS["ragas"]
        if any(k not in scores or not math.isfinite(float(scores[k])) for k in expected):
            raise ValueError("Evaluation returned incomplete or non-finite metrics")
        results.append({"query": case.query, "retrieved_chunk_ids": [c["id"] for c in chunks],
            "generated_answer": case.answer, "metrics": scores, "elapsed_ms": round((time.monotonic() - tick) * 1000, 2)})
        progress(i + 1)
    keys = results[0]["metrics"]
    return {"evaluator_name": body.backend, "query_count": len(results), "query_results": results,
        "aggregate_metrics": {key: sum(r["metrics"][key] for r in results) / len(results) for key in keys},
        "total_elapsed_ms": round((time.monotonic() - started) * 1000, 2)}


class AdminService:
    def __init__(self, manager, runner=None):
        self.manager = manager
        self.root = manager.root
        self.database = self.root / "data/db/web_evaluations.sqlite3"
        self.runner = runner or evaluate_cases
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="web-eval")
        with self.connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS evaluations (
              id TEXT PRIMARY KEY, name TEXT NOT NULL, collection TEXT NOT NULL, backend TEXT NOT NULL,
              status TEXT NOT NULL, completed INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL,
              payload TEXT, report TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""")
            db.execute("UPDATE evaluations SET status='failed', error='服务曾重启，请重新运行评估。' WHERE status IN ('queued','running')")

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def close(self):
        self.executor.shutdown(wait=True)

    def busy(self):
        with self.connect() as db:
            return db.execute("SELECT 1 FROM evaluations WHERE status IN ('queued','running')").fetchone() is not None

    def update(self, job_id, **values):
        values["updated_at"] = datetime.now(timezone.utc).isoformat()
        with self.connect() as db:
            db.execute("UPDATE evaluations SET " + ",".join(f"{k}=?" for k in values) + " WHERE id=?", (*values.values(), job_id))

    @staticmethod
    def public_job(row, detail=False):
        result = dict(row)
        result.pop("payload", None)
        report = json.loads(result.pop("report") or "null")
        result["aggregate_metrics"] = report.get("aggregate_metrics", {}) if report else {}
        if detail:
            result["report"] = report
        return public_data(result)

    def legacy(self):
        rows = []
        for entry in read_jsonl(self.root / "logs/eval_history.jsonl"):
            ident = "legacy_" + hashlib.sha256(json.dumps(entry, sort_keys=True).encode()).hexdigest()[:24]
            rows.append({"id": ident, "name": "原后台评估", "collection": entry.get("collection", "未记录"),
                "backend": entry.get("evaluator_name", "历史评估"), "status": "succeeded", "total": entry.get("query_count", 0),
                "completed": entry.get("query_count", 0), "created_at": entry.get("timestamp", ""),
                "updated_at": entry.get("timestamp", ""), "aggregate_metrics": entry.get("aggregate_metrics", {}), "report": entry})
        return public_data(rows)

    def jobs(self):
        with self.connect() as db:
            items = [self.public_job(r) for r in db.execute("SELECT * FROM evaluations ORDER BY created_at DESC")]
        items += [{k: v for k, v in e.items() if k != "report"} for e in self.legacy()]
        return sorted(items, key=lambda row: row["created_at"], reverse=True)

    def job(self, ident):
        with self.connect() as db:
            row = db.execute("SELECT * FROM evaluations WHERE id=?", (ident,)).fetchone()
        if row:
            return self.public_job(row, True)
        for entry in self.legacy():
            if entry["id"] == ident:
                return entry
        raise HistoryError("NOT_FOUND", "评估记录不存在。", 404)

    def submit(self, body):
        collection_name(body.collection)
        if body.backend in {"ragas", "composite"}:
            if not ragas_available():
                raise HistoryError("EVALUATOR_UNAVAILABLE", "尚未安装 Ragas 评估依赖，请先安装 ragas、datasets。", 422)
            if any(not c.answer or not c.answer.strip() for c in body.test_cases):
                raise HistoryError("ANSWER_REQUIRED", "Ragas 评估需要为每个问题填写待评估回答（answer）。", 422)
        if body.backend in {"custom", "composite"} and any(not c.expected_chunk_ids or any(not v.strip() for v in c.expected_chunk_ids) for c in body.test_cases):
            raise HistoryError("LABELS_REQUIRED", "命中率和 MRR 需要为每个问题填写 expected_chunk_ids，可在数据浏览中复制。", 422)
        with self.manager.guard:
            self.manager.assert_writable()
            if self.busy():
                raise HistoryError("EVALUATION_BUSY", "已有评估正在运行，请等待完成。", 409)
            if body.collection not in self.manager.catalog()[0]:
                raise HistoryError("NOT_FOUND", "知识库不存在。", 404)
            settings = load_settings()
            ident = uuid4().hex
            now = datetime.now(timezone.utc).isoformat()
            with self.connect() as db:
                db.execute("INSERT INTO evaluations(id,name,collection,backend,status,total,payload,created_at,updated_at) VALUES (?,?,?,?,'queued',?,?,?,?)",
                    (ident, body.name, body.collection, body.backend, len(body.test_cases), body.model_dump_json(), now, now))
            # Reserve a read operation until the job completes, including time in the queue.
            self.manager.active_reads += 1
            try:
                self.executor.submit(self._run, ident, body, settings)
            except BaseException:
                self.manager.active_reads -= 1
                self.update(ident, status="failed", error="任务未能启动，请重新运行评估。")
                raise
        return self.job(ident)

    def _run(self, ident, body, settings):
        try:
            self.update(ident, status="running")
            report = self.runner(body, settings, lambda completed: self.update(ident, completed=completed))
            self.update(ident, status="succeeded", completed=len(body.test_cases), report=json.dumps(report, ensure_ascii=False, allow_nan=False))
        except Exception:
            logger.exception("Evaluation failed: %s", ident)
            self.update(ident, status="failed", error="评估失败，请核对模型服务、测试集和评估依赖。未生成有效分数。")
        finally:
            with self.manager.guard:
                self.manager.active_reads -= 1

    def traces(self):
        return sorted(read_jsonl(self.root / "logs/traces.jsonl"), key=lambda row: str(row.get("started_at", "")), reverse=True)


router = APIRouter(prefix="/api/v1/admin", tags=["React 管理"])


@router.get("/overview")
def overview(request: Request):
    from src.observability.dashboard.services.config_service import ConfigService
    from src.observability.dashboard.services.data_service import DataService
    manager = request.app.state.management
    collections, _ = manager.catalog()
    data = DataService()
    stats = []
    for name in collections:
        docs = data.list_documents(name)
        stats.append({"name": name, "documents": len(docs), "chunks": sum(d["chunk_count"] for d in docs),
            "images": sum(d["image_count"] for d in docs)})
    traces = request.app.state.admin.traces()
    return public_data({"collections": stats, "components": [asdict(c) for c in ConfigService().get_component_cards()],
        "traces": {kind: sum(t.get("trace_type") == kind for t in traces) for kind in ("query", "ingestion")},
        "import_busy": manager.busy(), "evaluation_busy": request.app.state.admin.busy()})


def document_service(request, collection, document_id):
    from src.observability.dashboard.services.data_service import DataService
    collection = collection_name(collection)
    if collection not in request.app.state.management.catalog()[0]:
        raise HistoryError("NOT_FOUND", "知识库不存在。", 404)
    data = DataService()
    if not any(d["source_hash"] == document_id for d in data.list_documents(collection)):
        raise HistoryError("NOT_FOUND", "文档不存在。", 404)
    return data


@router.get("/documents/{document_id}/chunks")
def chunks(document_id: str, request: Request, collection: str, q: str = Query(default="", max_length=200),
           page: int = Query(default=1, ge=1), limit: int = Query(default=20, ge=1, le=100)):
    data = document_service(request, collection, document_id)
    # Read directly so storage faults do not masquerade as an empty document.
    data._ensure_stores(collection)
    values = data._chroma.collection.get(where={"doc_hash": document_id}, include=["documents", "metadatas"])
    items = [{"id": ident, "text": values["documents"][i] or "", "metadata": values["metadatas"][i] or {}}
             for i, ident in enumerate(values["ids"])]
    if q:
        items = [c for c in items if q.casefold() in (c["id"] + c["text"]).casefold()]
    return public_data(page_of(items, page, limit))


@router.get("/documents/{document_id}/images")
def images(document_id: str, request: Request, collection: str):
    data = document_service(request, collection, document_id)
    values = data.get_images(document_id, collection)
    return {"items": [{"id": v["image_id"], "page": v.get("page_num"),
        "url": f"/api/v1/admin/documents/{quote(document_id, safe='')}/images/{quote(v['image_id'], safe='')}?collection={quote(collection, safe='')}"}
        for v in values if v.get("collection") == collection]}


@router.get("/documents/{document_id}/images/{image_id}")
def image_file(document_id: str, image_id: str, request: Request, collection: str):
    data = document_service(request, collection, document_id)
    image = next((v for v in data.get_images(document_id, collection) if v["image_id"] == image_id and v.get("collection") == collection), None)
    if image:
        path = Path(image["file_path"])
        if not path.is_absolute():
            path = request.app.state.admin.root / path
        path = path.resolve()
        if path.is_relative_to((request.app.state.admin.root / "data/images").resolve()) and path.is_file() and path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
            return FileResponse(path, headers={"Cache-Control": "private, max-age=60"})
    raise HistoryError("NOT_FOUND", "图片不存在或不可访问。", 404)


@router.get("/traces")
def traces(request: Request, kind: Literal["query", "ingestion"], q: str = Query(default="", max_length=200),
           collection: str = "", page: int = Query(default=1, ge=1), limit: int = Query(default=20, ge=1, le=100)):
    items = []
    for row in request.app.state.admin.traces():
        meta = row.get("metadata") or {}
        if row.get("trace_type") != kind or (collection and meta.get("collection") != collection):
            continue
        name = str(meta.get("query") if kind == "query" else meta.get("source_path", meta.get("file_path", "文档导入")))
        if q.casefold() not in (name + str(row.get("trace_id", ""))).casefold():
            continue
        items.append({"id": row.get("trace_id"), "name": name if kind == "query" else public_data(name, "source_path"),
            "collection": meta.get("collection", "未记录"), "created_at": row.get("started_at"),
            "elapsed_ms": row.get("total_elapsed_ms", row.get("elapsed_ms", 0)),
            "status": "failed" if meta.get("error") else "succeeded", "source": meta.get("source", "legacy"),
            "stages": len(row.get("stages") or [])})
    return public_data(page_of(items, page, limit))


@router.get("/traces/{trace_id}")
def trace_detail(trace_id: str, request: Request):
    row = next((r for r in request.app.state.admin.traces() if r.get("trace_id") == trace_id), None)
    if row is None:
        raise HistoryError("NOT_FOUND", "追踪记录不存在。", 404)
    return public_data(row)


@router.get("/evaluation-options")
def evaluation_options(request: Request):
    fixture = REPO_ROOT / "tests/fixtures/golden_test_set.json"
    cases = json.loads(fixture.read_text(encoding="utf-8")).get("test_cases", []) if fixture.is_file() else []
    available = ragas_available()
    return {"backends": [{"id": "custom", "label": "检索评估 · 命中率 / MRR", "available": True},
        {"id": "ragas", "label": "回答评估 · Ragas", "available": available},
        {"id": "composite", "label": "综合评估 · 检索 + 回答", "available": available}], "test_cases": cases}


@router.post("/evaluations", status_code=202)
def evaluation_submit(body: Evaluation, request: Request):
    return request.app.state.admin.submit(body)


@router.get("/evaluations")
def evaluations(request: Request, page: int = Query(default=1, ge=1), limit: int = Query(default=20, ge=1, le=100)):
    return page_of(request.app.state.admin.jobs(), page, limit)


@router.get("/evaluations/{ident}")
def evaluation(ident: str, request: Request):
    return request.app.state.admin.job(ident)


@router.get("/prompt")
def prompt_get(request: Request):
    return {"system_prompt": request.app.state.store.get_setting("system_prompt", ChatService.SYSTEM_PROMPT), "default_prompt": ChatService.SYSTEM_PROMPT}


@router.get("/chat-mode")
def chat_mode_get(request: Request):
    return {"mode": request.app.state.store.get_setting("chat_mode", "agent")}


@router.put("/chat-mode")
def chat_mode_save(body: ChatMode, request: Request):
    request.app.state.store.set_setting("chat_mode", body.mode)
    return {"mode": body.mode}


@router.put("/prompt")
def prompt_save(body: Prompt, request: Request):
    request.app.state.store.set_setting("system_prompt", body.system_prompt)
    return {"saved": True}


@router.post("/reset")
def reset(body: Reset, request: Request):
    from src.observability.dashboard.services.data_service import DataService
    manager = request.app.state.management
    with manager.guard:
        manager.assert_writable()
        if request.app.state.admin.busy():
            raise HistoryError("EVALUATION_BUSY", "请等待评估结束后再清空。", 409)
        result = DataService().reset_all()
        if result.get("errors"):
            raise HistoryError("RESET_INCOMPLETE", "部分资料清理失败，请检查服务日志后重试。", 503)
    return {"cleared": True, "summary": public_data(result)}
