"""Standalone local chat UI for the Modular RAG knowledge base."""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import Any

import streamlit as st

from src.chat.chat_service import ChatService, ChatServiceError
from src.chat.history_store import ChatHistoryStore
from src.core.settings import load_settings, resolve_path


SUGGESTIONS = [
    "总结一下知识库中的主要内容",
    "知识库里有哪些值得关注的主题？",
    "帮我查找某个概念出现在哪些资料中",
    "请根据资料整理一份简明的操作步骤",
]
VIEWS = {
    "chat": "新对话",
    "history": "历史记录",
    "favorites": "问题收藏",
    "prompt": "提示词管理",
}


def _apply_styles() -> None:
    st.markdown(
        """
        <style>
        :root { --rag-primary: #4F6EF7; --rag-ink: #1D2129; }
        .stApp { background: #F5F7FB; color: var(--rag-ink); }
        [data-testid="stMain"] { color:#1D2129; }
        [data-testid="stHeader"] { background:transparent; }
        [data-testid="stBottom"] { background:rgba(245,247,251,.97); }
        label, [data-testid="stWidgetLabel"] p { color:#687184 !important; }
        [data-testid="stSidebar"] { background:#fff; border-right:1px solid #E9ECF2; }
        [data-testid="stSidebar"] > div:first-child { padding-top:1rem; }
        [data-testid="stSidebar"] p, [data-testid="stSidebar"] label { color:#737D90 !important; }
        [data-testid="stMainBlockContainer"] { max-width:1120px; padding-top:2rem; padding-bottom:5rem; }
        [data-testid="stChatMessage"] { background:rgba(255,255,255,.94); border:1px solid #E9ECF2; border-radius:18px; box-shadow:0 2px 8px rgba(0,0,0,.035); }
        [data-testid="stChatInput"] { border:1px solid #DFE4EE; border-radius:16px; box-shadow:0 4px 18px rgba(35,48,88,.08); background:#fff; }
        [data-testid="stChatInput"] textarea { min-height:58px; }
        [data-testid="stBaseButton-primary"] { background:var(--rag-primary); border-color:var(--rag-primary); }
        [data-testid="stBaseButton-primary"] p { color:#fff !important; }
        [data-testid="stBaseButton-secondary"] { background:#fff !important; color:#374151 !important; border:1px solid #E3E7F0 !important; }
        [data-testid="stBaseButton-secondary"] p { color:#374151 !important; }
        [data-testid="stSidebar"] [data-testid="stBaseButton-primary"] { background:var(--rag-primary) !important; }
        [data-testid="stSidebar"] [data-testid="stLinkButton"] { background:#fff !important; color:#374151 !important; border:1px solid #E3E7F0 !important; }
        [data-testid="stSidebar"] [data-testid="stLinkButton"] p { color:#374151 !important; }
        [data-testid="stSidebar"] [data-testid="stBaseLinkButton-secondary"] { background:#fff !important; color:#374151 !important; border:1px solid #E3E7F0 !important; }
        [data-testid="stSidebar"] [data-testid="stBaseLinkButton-secondary"] p { color:#374151 !important; }
        [data-testid="stTextAreaRootElement"] { background:#fff !important; border:1px solid #DFE4EE !important; }
        textarea { background:#fff !important; color:#1D2129 !important; border:1px solid #DFE4EE !important; border-radius:14px !important; caret-color:#1D2129; }
        textarea::placeholder { color:#8791A3 !important; }
        [data-testid="stTextAreaRootElement"] textarea { border:none !important; }
        [data-testid="stSelectbox"] [role="group"] { background:#fff !important; color:#1D2129 !important; border:1px solid #DFE4EE !important; }
        [data-testid="stSelectbox"] input[role="combobox"] { background:#fff !important; color:#1D2129 !important; }
        [data-testid="stToggle"] label { color:#687184 !important; }
        .rag-brand { display:flex; align-items:center; gap:11px; padding:5px 7px 18px; }
        .rag-brand-icon { width:36px;height:36px;border-radius:11px;background:var(--rag-primary);color:#fff;display:flex;align-items:center;justify-content:center;font-size:19px; }
        .rag-brand-name { font-size:17px;font-weight:700;color:#202534; }
        .rag-empty-icon { width:54px;height:54px;border-radius:17px;margin:10px auto 18px;background:#E9EDFF;color:var(--rag-primary);display:flex;align-items:center;justify-content:center;font-size:26px; }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _list_collections(fallback: str) -> list[str]:
    try:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        settings = load_settings()
        client = chromadb.PersistentClient(
            path=str(resolve_path(settings.vector_store.persist_directory)),
            settings=ChromaSettings(anonymized_telemetry=False, allow_reset=True),
        )
        names = [item.name if hasattr(item, "name") else str(item) for item in client.list_collections()]
        return sorted(set(names)) or [fallback]
    except Exception:
        return [fallback]


def _display_title(title: str, max_length: int = 30) -> str:
    normalized = " ".join(title.split())
    return normalized if len(normalized) <= max_length else normalized[:max_length - 1] + "…"


def _render_sidebar(store: ChatHistoryStore) -> None:
    with st.sidebar:
        st.markdown(
            '<div class="rag-brand"><div class="rag-brand-icon">✦</div>'
            '<div class="rag-brand-name">知识库问答</div></div>',
            unsafe_allow_html=True,
        )

        st.caption("用户端")
        for view, label, icon in (
            ("chat", "新对话", "✦"),
            ("history", "历史记录", "◷"),
            ("favorites", "问题收藏", "♡"),
        ):
            if st.button(
                f"{icon}  {label}",
                key=f"nav_{view}",
                type="primary" if st.session_state.chat_view == view else "secondary",
                use_container_width=True,
            ):
                st.session_state.chat_view = view
                if view == "chat":
                    st.session_state.active_chat_id = None
                st.rerun()

        st.markdown("<div style='height:12px'></div>", unsafe_allow_html=True)
        st.caption("管理端")
        if st.button(
            "▤  提示词管理",
            key="nav_prompt",
            type="primary" if st.session_state.chat_view == "prompt" else "secondary",
            use_container_width=True,
        ):
            st.session_state.chat_view = "prompt"
            st.rerun()
        st.link_button(
            "⚙  模型配置",
            "http://localhost:8501/_page_service_settings",
            use_container_width=True,
        )

        if st.session_state.chat_view == "chat":
            st.markdown("<div style='height:18px'></div>", unsafe_allow_html=True)
            st.caption("最近对话")
            active_id = st.session_state.get("active_chat_id")
            for item in store.list_conversations(limit=20):
                if st.button(
                    _display_title(item["title"]),
                    key=f"chat_open_{item['id']}",
                    type="primary" if item["id"] == active_id else "secondary",
                    use_container_width=True,
                    help=item["title"],
                ):
                    st.session_state.active_chat_id = item["id"]
                    st.rerun()

        st.markdown("<div style='height:20px'></div>", unsafe_allow_html=True)
        st.caption("本机用户 · 问答基于已导入资料")
        st.link_button("打开后台管理", "http://localhost:8501", use_container_width=True)


def _render_sources(sources: list[dict[str, Any]]) -> None:
    if not sources:
        return
    with st.expander(f"📚 查看引用来源（{len(sources)}）"):
        for index, source in enumerate(sources):
            raw_path = str(source.get("source", "未知文档")).replace("\\", "/")
            filename = PurePosixPath(raw_path).name or "未知文档"
            title = source.get("metadata", {}).get("title")
            page = source.get("page")
            label = f"[{source.get('index', '?')}] {title or filename}"
            if page is not None:
                label += f" · 第 {page} 页"
            st.markdown(f"**{label}**")
            st.caption(filename)
            snippet = source.get("text_snippet", "").strip()
            if snippet:
                st.markdown(f"> {snippet}")
            if index < len(sources) - 1:
                st.divider()


def _render_message(message: dict[str, Any], store: ChatHistoryStore) -> None:
    role = message.get("role", "assistant")
    with st.chat_message(role, avatar="🧑" if role == "user" else "✦"):
        st.markdown(message.get("content", ""))
        if role != "assistant":
            return
        _render_sources(message.get("sources", []))
        if not message.get("id"):
            return
        col_like, col_dislike, col_favorite, col_followup = st.columns([1, 1, 1.4, 1.5])
        with col_like:
            label = "👍 已点赞" if message.get("feedback") == "like" else "👍 有帮助"
            if st.button(label, key=f"like_{message['id']}"):
                store.set_feedback(message["id"], "like")
                st.rerun()
        with col_dislike:
            label = "👎 已反馈" if message.get("feedback") == "dislike" else "👎 需改进"
            if st.button(label, key=f"dislike_{message['id']}"):
                store.set_feedback(message["id"], "dislike")
                st.rerun()
        with col_favorite:
            label = "★ 已收藏" if message.get("is_favorite") else "☆ 收藏回答"
            if st.button(label, key=f"favorite_{message['id']}"):
                store.toggle_favorite(message["id"])
                st.rerun()
        with col_followup:
            if st.button("↪ 继续追问", key=f"followup_{message['id']}"):
                st.session_state.pending_prompt = "请结合上面的回答和引用资料，再进一步解释。"
                st.rerun()


def _render_home(collections: list[str]) -> str | None:
    st.markdown('<div class="rag-empty-icon">✦</div>', unsafe_allow_html=True)
    st.markdown(
        "<h1 style='text-align:center;font-size:30px;font-weight:680;margin:0 0 8px'>"
        "今天想查询什么知识？</h1>",
        unsafe_allow_html=True,
    )
    st.markdown(
        "<p style='text-align:center;color:#7B8497;margin-bottom:27px'>"
        "根据已导入资料回答，并附上参考来源</p>",
        unsafe_allow_html=True,
    )

    with st.form("home_question_form", clear_on_submit=True):
        prompt_col, send_col = st.columns([0.86, 0.14], vertical_alignment="bottom")
        with prompt_col:
            question = st.text_area(
                "问题输入",
                label_visibility="collapsed",
                placeholder="请输入您的问题…",
                height=92,
            )
        with send_col:
            submitted = st.form_submit_button("发送", type="primary", use_container_width=True)

    control_col, collection_col = st.columns([1, 2])
    with control_col:
        st.toggle("深度思考模式", key="deep_thinking")
    with collection_col:
        if st.session_state.get("selected_collection") not in collections:
            st.session_state.selected_collection = collections[0]
        st.selectbox("知识库范围", collections, key="selected_collection")

    st.markdown("#### 大家都在问")
    for row_start in (0, 2):
        columns = st.columns(2)
        for column, suggestion in zip(columns, SUGGESTIONS[row_start:row_start + 2]):
            with column:
                if st.button(suggestion, key=f"suggestion_{row_start}_{suggestion}", use_container_width=True):
                    return suggestion
    return question.strip() if submitted and question.strip() else None


def _render_history(store: ChatHistoryStore) -> None:
    st.header("历史记录")
    conversations = store.list_conversations()
    if not conversations:
        st.info("还没有历史对话。")
        return
    for item in conversations:
        with st.container(border=True):
            left, right = st.columns([0.82, 0.18])
            with left:
                st.markdown(f"**{item['title']}**")
                st.caption(item["updated_at"])
            with right:
                if st.button("打开", key=f"history_{item['id']}"):
                    st.session_state.active_chat_id = item["id"]
                    st.session_state.chat_view = "chat"
                    st.rerun()


def _render_favorites(store: ChatHistoryStore) -> None:
    st.header("问题收藏")
    favorites = store.list_favorites()
    if not favorites:
        st.info("收藏的回答会显示在这里。")
        return
    for item in favorites:
        with st.container(border=True):
            st.caption(f"问题：{item['question'] or item['title']}")
            st.markdown(item["content"])
            _render_sources(item["sources"])
            if st.button("查看所在对话", key=f"favorite_chat_{item['id']}"):
                st.session_state.active_chat_id = item["conversation_id"]
                st.session_state.chat_view = "chat"
                st.rerun()


def _render_prompt_settings(store: ChatHistoryStore) -> None:
    st.header("提示词管理")
    st.caption("自定义知识库助手的回答规则。本设置保存在本机，不包含模型密钥。")
    current_prompt = store.get_setting("system_prompt", ChatService.SYSTEM_PROMPT)
    if st.session_state.get("prompt_editor_source") != current_prompt:
        st.session_state.prompt_editor = current_prompt
        st.session_state.prompt_editor_source = current_prompt
    with st.form("assistant_prompt_form"):
        st.text_area("系统提示词", key="prompt_editor", height=260)
        if st.form_submit_button("保存提示词", type="primary"):
            updated = st.session_state.prompt_editor.strip()
            if not updated:
                st.error("提示词不能为空。")
            else:
                store.set_setting("system_prompt", updated)
                st.session_state.prompt_editor_source = updated
                st.success("提示词已保存，后续回答将使用新规则。")


def _render_chat(store: ChatHistoryStore) -> None:
    settings = load_settings()
    collections = _list_collections(settings.vector_store.collection_name)
    if st.session_state.get("selected_collection") not in collections:
        st.session_state.selected_collection = settings.vector_store.collection_name if settings.vector_store.collection_name in collections else collections[0]

    active_id = st.session_state.get("active_chat_id")
    messages = store.get_messages(active_id) if active_id else []
    suggested_question = None
    if not messages:
        suggested_question = _render_home(collections)
    else:
        conversation = next((item for item in store.list_conversations() if item["id"] == active_id), None)
        st.subheader(conversation["title"] if conversation else "知识库问答")
        control_left, control_right = st.columns([1, 2])
        with control_left:
            st.toggle("深度思考模式", key="deep_thinking")
        with control_right:
            st.selectbox("知识库范围", collections, key="selected_collection")
        for message in messages:
            _render_message(message, store)

    typed_question = st.chat_input("继续提问…") if messages else None
    pending_question = st.session_state.pop("pending_prompt", None)
    question = pending_question or suggested_question or typed_question
    if not question or not question.strip():
        return
    question = question.strip()

    if not active_id:
        active_id = store.create_conversation(question)
        st.session_state.active_chat_id = active_id
    store.add_message(active_id, "user", question)
    try:
        with st.spinner("正在检索知识库并整理回答…"):
            answer, sources = ChatService().answer(
                question,
                history=messages,
                collection=st.session_state.selected_collection,
                deep_thinking=st.session_state.get("deep_thinking", False),
                system_prompt=store.get_setting("system_prompt", ChatService.SYSTEM_PROMPT),
            )
    except ChatServiceError as exc:
        answer, sources = str(exc), []
    except Exception:
        answer, sources = "处理问题时遇到异常，请检查后台服务状态后重试。", []
    store.add_message(active_id, "assistant", answer, sources)
    st.rerun()


def render() -> None:
    st.set_page_config(
        page_title="知识库问答",
        page_icon="💬",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    _apply_styles()
    store = ChatHistoryStore()
    st.session_state.setdefault("chat_view", "chat")
    if "active_chat_id" not in st.session_state:
        previous = store.list_conversations(limit=1)
        st.session_state.active_chat_id = previous[0]["id"] if previous else None
    st.session_state.setdefault("deep_thinking", False)
    _render_sidebar(store)

    view = st.session_state.chat_view
    if view == "history":
        _render_history(store)
    elif view == "favorites":
        _render_favorites(store)
    elif view == "prompt":
        _render_prompt_settings(store)
    else:
        _render_chat(store)


if __name__ == "__main__":
    render()

