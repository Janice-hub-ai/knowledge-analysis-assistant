"""Local, single-source MySQL configuration. Passwords never round-trip to the browser."""
from fastapi import APIRouter, Request

from src.chat.history_store import HistoryError
from src.chat.sql_service import DatabaseConfig

router = APIRouter(prefix="/api/v1/datasource")


def validate_collection(body, request):
    if body.collection and body.collection not in request.app.state.management.catalog()[0]:
        raise HistoryError("COLLECTION_NOT_FOUND", "请先选择已导入指标说明的知识库。", 422)


@router.get("")
def config_get(request: Request):
    return request.app.state.datasource.public_config()


@router.post("/test")
def config_test(body: DatabaseConfig, request: Request):
    service = request.app.state.datasource
    tables = service.inspect(service.resolve(body))
    return {"success": True, "tables": tables, "message": "连接成功，只读权限和开放表已验证。"}


@router.put("")
def config_save(body: DatabaseConfig, request: Request):
    validate_collection(body, request)
    return request.app.state.datasource.save(body)


@router.post("/disable")
def config_disable(request: Request):
    return request.app.state.datasource.disable()
