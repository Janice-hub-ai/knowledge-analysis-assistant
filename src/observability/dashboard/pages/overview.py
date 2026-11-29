"""Overview page – system configuration and data statistics.

Displays:
- Component configuration cards (LLM, Embedding, VectorStore …)
- Collection statistics (document count, chunk count, image count)
"""

from __future__ import annotations

from pathlib import Path
from html import escape
import json
from typing import Any, Dict

import streamlit as st

from src.observability.dashboard.services.config_service import ConfigService
from src.observability.dashboard.ui import component_heading, page_header, section_heading
_PROVIDER_LABELS = {
    "openai": "OpenAI",
    "azure": "Azure OpenAI",
    "deepseek": "DeepSeek",
    "ollama": "Ollama（本地）",
    "qwen": "通义千问（百炼）",
    "chroma": "ChromaDB（本地）",
    "hybrid": "混合检索",
    "recursive": "递归分块",
}


def _provider_label(provider: str) -> str:
    return _PROVIDER_LABELS.get(provider, provider)


def _safe_collection_stats() -> Dict[str, Any]:
    """Attempt to load collection statistics from ChromaDB.

    Returns empty dict on failure so the page still renders.
    """
    try:
        from src.core.settings import load_settings, resolve_path
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        settings = load_settings()
        persist_dir = str(
            resolve_path(settings.vector_store.persist_directory)
        )
        client = chromadb.PersistentClient(
            path=persist_dir,
            settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True),
        )
        stats: Dict[str, Any] = {}
        for col in client.list_collections():
            name = col.name if hasattr(col, "name") else str(col)
            collection = client.get_collection(name)
            stats[name] = {"chunk_count": collection.count()}
        return stats
    except Exception:
        return {}


def _trace_counts() -> dict[str, int]:
    from src.core.settings import resolve_path
    counts = {"ingestion": 0, "query": 0}
    path = resolve_path("logs/traces.jsonl")
    if path.is_file():
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                try:
                    trace_type = json.loads(line).get("trace_type")
                    if trace_type in counts:
                        counts[trace_type] += 1
                except (ValueError, AttributeError):
                    continue
    return counts


def render() -> None:
    """Render live statistics and a readable summary of the active components."""
    page_header("系统概览", "了解知识库与模型的当前状态，让每一次问答都有清晰的依据。", "管理工作台")
    stats = _safe_collection_stats()
    traces = _trace_counts()
    metrics = [("知识库数量", len(stats)),
               ("已存储文本块", sum(value.get("chunk_count", 0) for value in stats.values())),
               ("文档导入记录", traces["ingestion"]), ("知识检索记录", traces["query"])]
    columns = st.columns(4)
    for column, (label, count) in zip(columns, metrics):
        with column:
            st.metric(label, f"{count:,}")

    section_heading("当前服务配置", "问答、检索与文档处理正在使用的组件。可在“模型与服务”中调整配置。")
    try:
        cards = ConfigService().get_component_cards()
    except Exception as exc:
        st.error(f"加载配置失败：{exc}")
        return
    labels = {
        "LLM": ("回答模型", "根据参考资料组织清晰的回答"),
        "向量嵌入": ("向量模型", "理解问题与资料的语义关系"),
        "向量数据库": ("向量存储", "保存资料及其向量索引"),
        "检索": ("检索策略", "结合语义匹配与关键词召回"),
        "检索重排": ("检索重排", "进一步整理参考资料的相关顺序"),
        "图像理解模型": ("图片理解", "处理文档中的图片与图表"),
        "文档导入": ("文档处理", "将文档整理为可检索的文本块"),
    }
    field_labels = {"temperature": "温度", "max_tokens": "最大输出长度", "dimensions": "向量维度",
        "persist_directory": "存储目录", "dense_top_k": "稠密检索数量", "sparse_top_k": "稀疏检索数量",
        "fusion_top_k": "融合结果数量", "enabled": "是否启用", "top_k": "重排数量",
        "max_image_size": "图片最大尺寸", "chunk_size": "分块大小", "chunk_overlap": "分块重叠长度", "batch_size": "批处理大小"}
    for start in range(0, len(cards), 3):
        row = st.columns(3)
        for column, card in zip(row, cards[start:start + 3]):
            with column, st.container(border=True, key=f"component_{start}_{cards.index(card)}"):
                title, description = labels.get(card.name, (card.name, "当前服务组件"))
                component_heading(title, description)
                model = card.model if card.model and card.model != "-" else _provider_label(card.provider)
                st.markdown(f'<div class="dash-model-name">{escape(str(model))}</div>'
                            f'<span class="dash-provider">{escape(_provider_label(card.provider))}</span>',
                            unsafe_allow_html=True)
                with st.expander("查看参数"):
                    for key, value in card.extra.items():
                        if isinstance(value, bool):
                            value = "已启用" if value else "未启用"
                        st.text(f"{field_labels.get(key, key)}：{value}")

    section_heading("知识库分布", "查看各知识库已存储的文本块数量。")
    if stats:
        values = sorted(stats.items())
        for start in range(0, len(values), 3):
            row = st.columns(3)
            for column, (name, info) in zip(row, values[start:start + 3]):
                with column:
                    st.metric(name, f"{info.get('chunk_count', 0):,}")
                    st.caption("尚未导入资料" if info.get("chunk_count", 0) == 0 else "个可检索文本块")
    else:
        st.info("还没有可显示的知识库。前往“文档导入”添加资料后，即可在这里查看统计。")
