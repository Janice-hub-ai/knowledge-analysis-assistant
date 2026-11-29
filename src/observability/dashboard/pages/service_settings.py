"""Editable model/provider settings backed by config/settings.yaml."""

from __future__ import annotations

import streamlit as st

from src.core.settings import load_settings
from src.observability.dashboard.ui import page_header
from src.observability.dashboard.services.model_config_service import (
    api_key_env_name,
    api_key_is_configured,
    get_provider_options,
    save_component_settings,
    save_provider_api_key,
)


PROVIDER_LABELS = {
    "openai": "OpenAI",
    "azure": "Azure OpenAI",
    "deepseek": "DeepSeek",
    "ollama": "Ollama（本地）",
    "qwen": "通义千问（百炼）",
    "chroma": "ChromaDB（本地）",
}

LLM_MODEL_DEFAULTS = {
    "openai": ("gpt-4o", "https://api.openai.com/v1"),
    "azure": ("填写 Azure 部署名称", ""),
    "deepseek": ("deepseek-flash", "https://api.deepseek.com"),
    "qwen": ("qwen-plus", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
    "ollama": ("qwen2.5:7b", "http://localhost:11434"),
}
EMBEDDING_MODEL_DEFAULTS = {
    "openai": ("text-embedding-3-small", "https://api.openai.com/v1", 1536),
    "azure": ("填写 Azure 部署名称", "", 1536),
    "ollama": ("nomic-embed-text", "http://localhost:11434", 768),
    "qwen": ("text-embedding-v4", "https://dashscope.aliyuncs.com/compatible-mode/v1", 1024),
}
def _label(provider: str) -> str:
    return PROVIDER_LABELS.get(provider, provider)


def _initialize_state(settings) -> None:
    defaults = {
        "service_llm_provider": settings.llm.provider,
        "service_llm_model": settings.llm.model,
        "service_llm_base_url": settings.llm.base_url or "",
        "service_llm_azure_endpoint": settings.llm.azure_endpoint or "",
        "service_llm_api_version": settings.llm.api_version or "2024-02-15-preview",
        "service_llm_deployment": settings.llm.deployment_name or "",
        "service_llm_temperature": float(settings.llm.temperature),
        "service_llm_max_tokens": int(settings.llm.max_tokens),
        "service_embedding_provider": settings.embedding.provider,
        "service_embedding_model": settings.embedding.model,
        "service_embedding_base_url": settings.embedding.base_url or "",
        "service_embedding_azure_endpoint": settings.embedding.azure_endpoint or "",
        "service_embedding_api_version": settings.embedding.api_version or "2024-02-01",
        "service_embedding_deployment": settings.embedding.deployment_name or "",
        "service_embedding_dimensions": int(settings.embedding.dimensions),
        "service_vector_provider": settings.vector_store.provider,
        "service_vector_collection": settings.vector_store.collection_name,
        "service_vector_path": settings.vector_store.persist_directory,
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _llm_provider_changed() -> None:
    provider = st.session_state.get("service_llm_provider", "deepseek")
    model, base_url = LLM_MODEL_DEFAULTS.get(provider, ("", ""))
    st.session_state["service_llm_model"] = model
    st.session_state["service_llm_base_url"] = base_url
    st.session_state["service_llm_azure_endpoint"] = ""
    st.session_state["service_llm_deployment"] = ""


def _embedding_provider_changed() -> None:
    provider = st.session_state.get("service_embedding_provider", "qwen")
    model, base_url, dimensions = EMBEDDING_MODEL_DEFAULTS.get(provider, ("", "", 1024))
    st.session_state["service_embedding_model"] = model
    st.session_state["service_embedding_base_url"] = base_url
    st.session_state["service_embedding_dimensions"] = dimensions
    st.session_state["service_embedding_azure_endpoint"] = ""
    st.session_state["service_embedding_deployment"] = ""


def _save_llm() -> None:
    state = st.session_state
    provider = state["service_llm_provider"]
    is_azure = provider == "azure"
    if is_azure and (
        not state.get("service_llm_azure_endpoint", "").strip()
        or not state.get("service_llm_deployment", "").strip()
    ):
        state["service_settings_error"] = "Azure OpenAI 需要填写 Endpoint 和部署名称。"
        state.pop("service_settings_success", None)
        return
    base_url = None if is_azure else (state.get("service_llm_base_url", "").strip() or None)
    values = {
        "provider": provider,
        "model": state.get("service_llm_model", "").strip(),
        "base_url": base_url,
        "azure_endpoint": state.get("service_llm_azure_endpoint", "").strip() or None if is_azure else None,
        "api_version": state.get("service_llm_api_version", "").strip() or None if is_azure else None,
        "deployment_name": state.get("service_llm_deployment", "").strip() or None if is_azure else None,
        "temperature": float(state.get("service_llm_temperature", 0.0)),
        "max_tokens": int(state.get("service_llm_max_tokens", 4096)),
    }
    try:
        save_component_settings("llm", values)
        api_key = state.get("service_llm_api_key", "").strip()
        if api_key:
            save_provider_api_key(provider, api_key)
        state["service_llm_api_key"] = ""
        state["service_settings_success"] = "主模型配置已保存。系统概览将显示当前服务商和模型。"
        state.pop("service_settings_error", None)
    except Exception as exc:
        state["service_settings_error"] = f"主模型配置保存失败：{exc}"
        state.pop("service_settings_success", None)


def _save_embedding() -> None:
    state = st.session_state
    provider = state["service_embedding_provider"]
    is_azure = provider == "azure"
    if is_azure and (
        not state.get("service_embedding_azure_endpoint", "").strip()
        or not state.get("service_embedding_deployment", "").strip()
    ):
        state["service_settings_error"] = "Azure Embedding 需要填写 Endpoint 和部署名称。"
        state.pop("service_settings_success", None)
        return
    values = {
        "provider": provider,
        "model": state.get("service_embedding_model", "").strip(),
        "dimensions": int(state.get("service_embedding_dimensions", 1024)),
        "base_url": None if is_azure else (state.get("service_embedding_base_url", "").strip() or None),
        "azure_endpoint": state.get("service_embedding_azure_endpoint", "").strip() or None if is_azure else None,
        "api_version": state.get("service_embedding_api_version", "").strip() or None if is_azure else None,
        "deployment_name": state.get("service_embedding_deployment", "").strip() or None if is_azure else None,
    }
    try:
        save_component_settings("embedding", values)
        api_key = state.get("service_embedding_api_key", "").strip()
        if api_key:
            save_provider_api_key(provider, api_key)
        state["service_embedding_api_key"] = ""
        state["service_settings_success"] = "向量嵌入配置已保存。系统概览将显示当前服务商和模型。"
        state.pop("service_settings_error", None)
    except Exception as exc:
        state["service_settings_error"] = f"向量嵌入配置保存失败：{exc}"
        state.pop("service_settings_success", None)


def _save_vector_store() -> None:
    state = st.session_state
    try:
        save_component_settings(
            "vector_store",
            {
                "provider": state["service_vector_provider"],
                "collection_name": state.get("service_vector_collection", "").strip(),
                "persist_directory": state.get("service_vector_path", "").strip(),
            },
        )
        state["service_settings_success"] = "向量数据库配置已保存。"
        state.pop("service_settings_error", None)
    except Exception as exc:
        state["service_settings_error"] = f"向量数据库配置保存失败：{exc}"
        state.pop("service_settings_success", None)


def _show_result() -> None:
    error = st.session_state.pop("service_settings_error", None)
    success = st.session_state.pop("service_settings_success", None)
    if error:
        st.error(error)
    if success:
        st.success(success)


def _show_key_status(provider: str) -> None:
    env_name = api_key_env_name(provider)
    if env_name:
        status = "已配置" if api_key_is_configured(provider) else "尚未配置"
        st.caption(f"{env_name}：{status}。Key 只保存在本机 `.env.local`，不会显示在页面或写入 YAML。")


def render() -> None:
    page_header("模型与服务", "选择回答模型、向量模型及其服务连接，调整助手的工作方式。", "服务管理")

    try:
        settings = load_settings()
        _initialize_state(settings)
        _show_result()
    except Exception as exc:
        st.error(f"读取当前配置失败：{exc}")
        return

    st.subheader("回答模型")
    llm_providers = get_provider_options("llm")
    if st.session_state["service_llm_provider"] not in llm_providers:
        st.session_state["service_llm_provider"] = llm_providers[0]
    st.selectbox(
        "LLM 服务商",
        options=llm_providers,
        format_func=_label,
        key="service_llm_provider",
        on_change=_llm_provider_changed,
        help="选项来自后端 LLMFactory 的已注册服务商。",
    )
    provider = st.session_state["service_llm_provider"]
    if provider == "openai":
        st.caption("常用模型：gpt-4o、gpt-4o-mini、gpt-4.1。可直接输入其他 OpenAI API 支持的模型名。")
    elif provider == "deepseek":
        st.caption("常用模型：deepseek-flash、deepseek-chat。")
    elif provider == "ollama":
        st.caption("输入本机 Ollama 中已下载的模型名称，例如 qwen2.5:7b。")
    elif provider == "azure":
        st.caption("Azure OpenAI 的“模型名称”填写部署名称；还需填写资源 Endpoint 和 API 版本。")
    _show_key_status(provider)

    with st.form("service_llm_form"):
        st.text_input("模型名称", key="service_llm_model")
        if provider == "azure":
            st.text_input("Azure Endpoint", key="service_llm_azure_endpoint", placeholder="https://<resource>.openai.azure.com")
            st.text_input("Azure 部署名称", key="service_llm_deployment")
            st.text_input("API 版本", key="service_llm_api_version")
        else:
            st.text_input("API Base URL", key="service_llm_base_url", help="OpenAI-compatible 服务可在此填写兼容接口地址。")
        env_name = api_key_env_name(provider)
        if env_name:
            st.text_input(
                f"{_label(provider)} API Key（可选）",
                type="password",
                key="service_llm_api_key",
                placeholder="留空则保留已有 Key",
                help="Key 会写入本机 .env.local，并在页面刷新后清空输入框。",
            )
        llm_col1, llm_col2 = st.columns(2)
        with llm_col1:
            st.number_input("Temperature", min_value=0.0, max_value=2.0, step=0.1, key="service_llm_temperature")
        with llm_col2:
            st.number_input("最大生成长度（Tokens）", min_value=1, max_value=200000, step=256, key="service_llm_max_tokens")
        st.form_submit_button("保存主模型设置", on_click=_save_llm, type="primary")

    st.divider()
    st.subheader("向量模型")
    embedding_providers = get_provider_options("embedding")
    if st.session_state["service_embedding_provider"] not in embedding_providers:
        st.session_state["service_embedding_provider"] = embedding_providers[0]
    st.selectbox(
        "Embedding 服务商",
        options=embedding_providers,
        format_func=_label,
        key="service_embedding_provider",
        on_change=_embedding_provider_changed,
        help="选项来自后端 EmbeddingFactory 的已注册服务商。",
    )
    provider = st.session_state["service_embedding_provider"]
    if provider == "openai":
        st.caption("常用模型：text-embedding-3-small、text-embedding-3-large。")
    elif provider == "qwen":
        st.caption("常用模型：text-embedding-v4、text-embedding-v3；维度需与所选模型一致。")
    elif provider == "ollama":
        st.caption("输入本机 Ollama 中已下载的嵌入模型名称。")
    elif provider == "azure":
        st.caption("Azure OpenAI Embedding 的“模型名称”填写部署名称。")
    _show_key_status(provider)

    with st.form("service_embedding_form"):
        st.text_input("嵌入模型名称", key="service_embedding_model")
        st.number_input("向量维度", min_value=1, max_value=10000, step=1, key="service_embedding_dimensions")
        st.caption("更换模型后，请按该模型的文档设置向量维度；例如 text-embedding-v4 为 1024，text-embedding-3-large 为 3072。")
        if provider == "azure":
            st.text_input("Azure Endpoint", key="service_embedding_azure_endpoint", placeholder="https://<resource>.openai.azure.com")
            st.text_input("Azure 部署名称", key="service_embedding_deployment")
            st.text_input("API 版本", key="service_embedding_api_version")
        else:
            st.text_input("API Base URL", key="service_embedding_base_url", help="OpenAI-compatible Embedding 服务可在此填写兼容接口地址。")
        env_name = api_key_env_name(provider)
        if env_name:
            st.text_input(
                f"{_label(provider)} API Key（可选）",
                type="password",
                key="service_embedding_api_key",
                placeholder="留空则保留已有 Key",
                help="Key 会写入本机 .env.local，并在页面刷新后清空输入框。",
            )
        st.form_submit_button("保存 Embedding 设置", on_click=_save_embedding, type="primary")

    st.divider()
    st.subheader("向量数据库")
    vector_providers = get_provider_options("vector_store")
    if st.session_state["service_vector_provider"] not in vector_providers:
        st.session_state["service_vector_provider"] = vector_providers[0]
    st.caption(
        "此选项列表直接读取后端 VectorStoreFactory。当前后端仅注册了 ChromaDB；"
        "Qdrant、Pinecone 等未接入的数据库不会显示为可选项。"
    )
    st.selectbox(
        "向量数据库服务商",
        options=vector_providers,
        format_func=_label,
        key="service_vector_provider",
    )
    with st.form("service_vector_form"):
        st.text_input("集合名称", key="service_vector_collection")
        st.text_input("本地存储目录", key="service_vector_path")
        st.form_submit_button("保存向量数据库设置", on_click=_save_vector_store, type="primary")
