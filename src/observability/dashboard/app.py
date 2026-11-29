"""Modular RAG Dashboard – multi-page Streamlit application.

Entry-point: ``streamlit run src/observability/dashboard/app.py``

Pages are registered via ``st.navigation()`` and rendered by their
respective modules under ``pages/``.  Pages not yet implemented show
a placeholder message.
"""

from __future__ import annotations

import streamlit as st
from src.observability.dashboard.ui import apply_theme, frontend_url, sidebar_brand, sidebar_label


# ── Page definitions ─────────────────────────────────────────────────

def _page_overview() -> None:
    from src.observability.dashboard.pages.overview import render
    render()


def _page_data_browser() -> None:
    from src.observability.dashboard.pages.data_browser import render
    render()


def _page_ingestion_manager() -> None:
    from src.observability.dashboard.pages.ingestion_manager import render
    render()


def _page_ingestion_traces() -> None:
    from src.observability.dashboard.pages.ingestion_traces import render
    render()


def _page_query_traces() -> None:
    from src.observability.dashboard.pages.query_traces import render
    render()


def _page_evaluation_panel() -> None:
    from src.observability.dashboard.pages.evaluation_panel import render
    render()


def _page_service_settings() -> None:
    from src.observability.dashboard.pages.service_settings import render
    render()


def _page_prompt_settings() -> None:
    from src.observability.dashboard.pages.prompt_settings import render
    render()


# ── Navigation ───────────────────────────────────────────────────────

pages = [
    st.Page(_page_overview, title="系统概览", icon=":material/dashboard:", default=True),
    st.Page(_page_data_browser, title="数据浏览", icon=":material/folder_open:"),
    st.Page(_page_ingestion_manager, title="文档导入", icon=":material/upload_file:"),
    st.Page(_page_ingestion_traces, title="导入记录", icon=":material/history:"),
    st.Page(_page_query_traces, title="检索记录", icon=":material/manage_search:"),
    st.Page(_page_evaluation_panel, title="评估面板", icon=":material/analytics:"),
    st.Page(_page_service_settings, title="模型与服务", icon=":material/tune:"),
    st.Page(_page_prompt_settings, title="问答提示词", icon=":material/edit_note:", url_path="prompt"),
]


def main() -> None:
    st.set_page_config(
        page_title="知问 · 管理工作台",
        page_icon="📘",
        layout="wide",
        initial_sidebar_state="auto",
    )

    apply_theme()
    nav = st.navigation(pages, position="hidden")
    with st.sidebar:
        sidebar_brand()
        st.link_button("打开问答助手", frontend_url(), icon=":material/chat_bubble_outline:",
                       type="primary", use_container_width=True)
        sidebar_label("工作区")
        for page in pages[:3]:
            st.page_link(page, use_container_width=True)
        sidebar_label("分析与评估")
        for page in pages[3:6]:
            st.page_link(page, use_container_width=True)
        sidebar_label("服务管理")
        for page in pages[6:]:
            st.page_link(page, use_container_width=True)
        st.markdown('<div class="dash-sidebar-note">管理知识 · 观察运行 · 持续改进</div>', unsafe_allow_html=True)
    nav.run()


if __name__ == "__main__":
    main()
else:
    # When run directly via `streamlit run app.py`
    main()
