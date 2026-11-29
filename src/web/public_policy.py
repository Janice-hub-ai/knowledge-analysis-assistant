"""Conservative network boundaries for the public BYOK deployment."""
import os
from urllib.parse import urlsplit

from src.chat.history_store import HistoryError


def public_worker():
    return os.environ.get("RAG_PUBLIC_WORKER") == "1"


def validate_model_url(value):
    if not public_worker() or not value:
        return
    parsed = urlsplit(value)
    defaults = "api.openai.com,api.deepseek.com,dashscope.aliyuncs.com,dashscope-intl.aliyuncs.com"
    allowed = {host.strip().lower() for host in os.environ.get("PUBLIC_MODEL_HOSTS", defaults).split(",") if host.strip()}
    host = (parsed.hostname or "").lower()
    if (parsed.scheme != "https" or parsed.port not in {None, 443} or parsed.username or parsed.password or host not in allowed):
        raise HistoryError("MODEL_HOST_NOT_ALLOWED", "云端仅支持管理员批准的 HTTPS 模型地址，请使用列表中的官方服务地址。", 422)


def validate_database_host(host):
    if not public_worker():
        return
    allowed = {value.strip().lower() for value in os.environ.get("PUBLIC_SQL_HOSTS", "").split(",") if value.strip()}
    if host.lower() not in allowed:
        raise HistoryError("DATABASE_HOST_NOT_ALLOWED", "该云端数据库地址尚未开放，请联系管理员授权；本机数据库不能直接用于云端连接。", 422)


def require_user_key(settings, component, api_key=None):
    if not public_worker():
        return
    config = getattr(settings, component)
    name = {"openai": "OPENAI_API_KEY", "qwen": "DASHSCOPE_API_KEY", "deepseek": "DEEPSEEK_API_KEY"}.get(config.provider)
    if not name or not (api_key or config.api_key or os.environ.get(name)):
        raise HistoryError("USER_API_KEY_REQUIRED", "请先在模型与服务中配置你自己的回答模型和向量模型 API Key；平台不会使用其他人的密钥。", 422)
    validate_model_url(config.base_url)
