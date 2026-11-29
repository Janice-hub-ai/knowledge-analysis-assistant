"""Knowledge assistant HTTP entry point. No MCP server or client is involved."""

from __future__ import annotations

import logging
import hmac
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Callable, Literal
from uuid import uuid4
from urllib.parse import quote, urlsplit, urlunsplit

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from starlette.exceptions import HTTPException

from src.chat.chat_service import ChatService, ChatServiceError
from src.chat.history_store import ChatHistoryStore, HistoryError
from src.core.settings import REPO_ROOT, load_settings, resolve_path
from src.web.management import ManagementService, router as management_router
from src.web.admin import AdminService, router as admin_router
from src.web.datasource import router as datasource_router
from src.chat.sql_service import DatabaseService

logger = logging.getLogger(__name__)
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

DASHBOARD_ROUTES = {"admin": "", "admin/data": "_page_data_browser",
    "admin/ingestions": "_page_ingestion_traces", "admin/queries": "_page_query_traces",
    "admin/evaluations": "_page_evaluation_panel"}


def dashboard_url(page: str = "") -> str:
    try:
        target = urlsplit(os.environ.get("CHAT_ADMIN_URL", "http://localhost:8501/"))
        if target.scheme not in {"http", "https"} or not target.hostname or target.username or target.password:
            raise ValueError("Invalid dashboard address")
    except ValueError:
        target = urlsplit("http://localhost:8501/")
    return urlunsplit((target.scheme, target.netloc, target.path.rstrip("/") + "/" + page, "", ""))


class Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateConversation(Payload):
    collection: Text = Field(max_length=256)


class UpdateConversation(Payload):
    title: Text | None = Field(default=None, max_length=80)
    collection: Text | None = Field(default=None, max_length=256)


class AskQuestion(Payload):
    question: Text = Field(max_length=4000)
    request_id: Text = Field(max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


class Feedback(Payload):
    value: Literal["like", "dislike"] | None


class Favorite(Payload):
    is_favorite: bool = Field(strict=True)


def list_collections() -> tuple[list[str], str]:
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    settings = load_settings()
    directory = resolve_path(settings.vector_store.persist_directory)
    if not directory.exists():
        return [], settings.vector_store.collection_name
    client = chromadb.PersistentClient(path=str(directory),
                                      settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True))
    items = []
    for item in client.list_collections():
        name = item.name if hasattr(item, "name") else str(item)
        if client.get_collection(name).count() > 0:
            items.append(name)
    return sorted(items), settings.vector_store.collection_name


def public_sources(sources: list[dict]) -> list[dict]:
    """Normalize legacy citations too, without leaking paths or internal metadata."""
    return [{**({key: s[key] for key in ("kind", "sql", "columns", "rows", "row_count", "truncated", "queried_at", "elapsed_ms", "status", "tables") if key in s} if s.get("kind") == "sql" else {}),
             "index": s.get("index", i + 1), "chunk_id": s.get("chunk_id", ""),
             "file_name": str(s.get("file_name") or s.get("source") or "未知文件").replace("\\", "/").rsplit("/", 1)[-1],
             "page": s.get("page"), "text_snippet": s.get("text_snippet", "")}
            for i, s in enumerate(sources)]


def public_message(message: dict) -> dict:
    return {**message, "sources": public_sources(message.get("sources", []))}


def create_app(database_path: str | Path | None = None,
               collection_provider: Callable = list_collections,
               chat_service: ChatService | None = None,
               frontend_dir: Path | None = None, management_root: Path | None = None,
               ingestion_runner: Callable | None = None, evaluation_runner: Callable | None = None,
               agent_service=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.store = ChatHistoryStore(database_path)
        app.state.store.recover_interrupted_requests()
        root = management_root or (Path(database_path).parent / "management" if database_path else REPO_ROOT)
        app.state.management = ManagementService(root, runner=ingestion_runner)
        app.state.admin = AdminService(app.state.management, runner=evaluation_runner)
        app.state.datasource = DatabaseService(app.state.store, root)
        try:
            yield
        finally:
            app.state.admin.close()
            app.state.management.close()

    app = FastAPI(title="知识问答助手 API", version="1.0.0", lifespan=lifespan)
    app.include_router(management_router)
    app.include_router(admin_router)
    app.include_router(datasource_router)
    service = chat_service or ChatService()
    # Existing injected chat services remain full application test doubles.
    agent = agent_service or chat_service
    dist = (frontend_dir or REPO_ROOT / "frontend/dist").resolve()

    @app.middleware("http")
    async def identify_request(request: Request, call_next):
        token = os.environ.get("RAG_WORKER_TOKEN")
        if token and not hmac.compare_digest(request.headers.get("X-Workspace-Token", ""), token):
            return JSONResponse(status_code=403, content={"code": "FORBIDDEN", "message": "不能直接访问用户运行服务。"})
        request.state.request_id = uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def error(request: Request, status: int, code: str, message: str):
        return JSONResponse(status_code=status, content={"code": code, "message": message,
                                                        "request_id": request.state.request_id})

    @app.exception_handler(HistoryError)
    async def history_error(request: Request, exc: HistoryError):
        return error(request, exc.status, exc.code, str(exc))

    @app.exception_handler(ChatServiceError)
    async def chat_error(request: Request, exc: ChatServiceError):
        return error(request, 503, exc.code, str(exc))

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        return error(request, 422, "INVALID_INPUT", "输入格式不正确，请检查问题长度或必填项。")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        return error(request, exc.status_code, "NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR",
                     "请求的内容不存在。" if exc.status_code == 404 else "无法处理此请求。")

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        logger.error("HTTP request failed (%s)", request.state.request_id,
                     exc_info=(type(exc), exc, exc.__traceback__))
        return error(request, 500, "INTERNAL_ERROR", "服务暂时不可用，请稍后重试。")

    def available() -> tuple[list[str], str]:
        try:
            return collection_provider()
        except Exception as exc:
            logger.exception("Unable to list knowledge collections")
            raise ChatServiceError("暂时无法读取知识库，请检查后台服务。", "COLLECTIONS_UNAVAILABLE") from exc

    def validate_collection(name: str) -> None:
        if name not in available()[0]:
            raise HistoryError("COLLECTION_NOT_FOUND", "该知识库不存在或尚未导入资料，请重新选择。", 422)

    @app.get("/api/v1/health")
    def health():
        return {"status": "ok", "admin_url": dashboard_url()}

    @app.get("/api/v1/auth/me")
    def local_account():
        return {"enabled": False, "user": None}

    @app.get("/api/v1/collections")
    def collections():
        items, default = available()
        return {"items": items, "default_collection": default if default in items else next(iter(items), None)}

    @app.post("/api/v1/conversations", status_code=201)
    def create(body: CreateConversation, request: Request):
        validate_collection(body.collection)
        store = request.app.state.store
        return store.get_conversation(store.create_conversation("新对话", body.collection))

    @app.get("/api/v1/conversations")
    def conversations(request: Request, q: str = Query(default="", max_length=200),
                      page: int = Query(default=1, ge=1), limit: int = Query(default=20, ge=1, le=100)):
        return request.app.state.store.conversation_page(q, page, limit)

    @app.get("/api/v1/conversations/{conversation_id}")
    def conversation(conversation_id: str, request: Request):
        store = request.app.state.store
        return {**store.get_conversation(conversation_id),
                "messages": [public_message(m) for m in store.get_messages(conversation_id)]}

    @app.patch("/api/v1/conversations/{conversation_id}")
    def update(conversation_id: str, body: UpdateConversation, request: Request):
        if body.collection is not None:
            validate_collection(body.collection)
        return request.app.state.store.update_conversation(conversation_id, title=body.title, collection=body.collection)

    @app.delete("/api/v1/conversations/{conversation_id}")
    def delete(conversation_id: str, request: Request):
        store = request.app.state.store
        store.get_conversation(conversation_id)
        store.delete_conversation(conversation_id)
        return {"deleted": True}

    @app.post("/api/v1/conversations/{conversation_id}/messages")
    def ask(conversation_id: str, body: AskQuestion, request: Request):
        request.state.request_id = body.request_id
        store = request.app.state.store
        request.app.state.management.assert_idle(store.get_conversation(conversation_id)["collection"])
        cached = store.reserve_request(conversation_id, body.request_id, body.question)
        if cached is None:
            try:
                chat = store.get_conversation(conversation_id)
                validate_collection(chat["collection"])
                started = time.monotonic()
                mode = store.get_setting("chat_mode", "agent")
                selected_service = service
                if mode == "agent":
                    if agent is not None:
                        selected_service = agent
                    else:
                        from src.chat.agent_service import KnowledgeAgentService
                        selected_service = KnowledgeAgentService(database_service=request.app.state.datasource)
                with request.app.state.management.reading(chat["collection"]):
                    answer, sources = selected_service.answer(
                        body.question, history=store.get_messages(conversation_id), collection=chat["collection"],
                        system_prompt=store.get_setting("system_prompt", ChatService.SYSTEM_PROMPT),
                        request_id=body.request_id, conversation_id=conversation_id,
                    )
                cached = store.complete_request(conversation_id, body.request_id, body.question,
                                                answer, sources, int((time.monotonic() - started) * 1000))
            except BaseException:
                store.fail_request(body.request_id)
                raise
        response = store.request_response(cached)
        response["user_message"] = public_message(response["user_message"])
        response["assistant_message"] = public_message(response["assistant_message"])
        return response

    @app.get("/api/v1/messages/{message_id}/export.docx")
    def export_word(message_id: int, request: Request):
        from src.web.report_export import DOCX_TYPE, export_docx
        report = request.app.state.store.export_message(message_id)
        report["sources"] = public_sources(report["sources"])
        try:
            data, filename = export_docx(report)
        except ValueError as exc:
            raise HistoryError("EXPORT_TOO_LARGE", "报告内容或表格过大，请缩小导出范围。", 422) from exc
        return Response(data, media_type=DOCX_TYPE, headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}",
            "Cache-Control": "no-store",
        })

    @app.put("/api/v1/messages/{message_id}/feedback")
    def feedback(message_id: int, body: Feedback, request: Request):
        request.app.state.store.set_feedback(message_id, body.value)
        return {"value": body.value}

    @app.put("/api/v1/messages/{message_id}/favorite")
    def favorite(message_id: int, body: Favorite, request: Request):
        request.app.state.store.set_favorite(message_id, body.is_favorite)
        return {"is_favorite": body.is_favorite}

    @app.get("/api/v1/favorites")
    def favorites(request: Request, page: int = Query(default=1, ge=1),
                  limit: int = Query(default=20, ge=1, le=100)):
        result = request.app.state.store.favorite_page(page, limit)
        result["items"] = [public_message(m) for m in result["items"]]
        return result

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str, request: Request):
        if path == "api" or path.startswith("api/"):
            return error(request, 404, "NOT_FOUND", "接口不存在。")
        if path in DASHBOARD_ROUTES:
            return RedirectResponse(dashboard_url(DASHBOARD_ROUTES[path]), status_code=302)
        file = (dist / path).resolve()
        if file.is_relative_to(dist) and file.is_file():
            return FileResponse(file)
        if path in {"", "history", "favorites", "documents", "settings", "datasource"} or re.fullmatch(r"chat/[a-zA-Z0-9_-]+", path):
            if (dist / "index.html").is_file():
                return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})
            return error(request, 503, "FRONTEND_NOT_BUILT", "请先构建前端，或通过前端开发服务访问。")
        return error(request, 404, "NOT_FOUND", "请求的文件不存在。")

    return app


app = create_app()
