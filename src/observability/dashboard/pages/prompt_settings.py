"""Dashboard editor for the same prompt consumed by HTTP chat."""
import streamlit as st

from src.chat.chat_service import ChatService
from src.chat.history_store import ChatHistoryStore
from src.observability.dashboard.ui import page_header


def render() -> None:
    page_header("问答提示词", "设置助手的回答规则与表达风格，保存后从下一轮问答生效。")
    store = ChatHistoryStore()
    st.subheader("问答模式")
    current_mode = store.get_setting("chat_mode", "agent")
    if st.session_state.get("dashboard_mode_source") != current_mode:
        st.session_state.dashboard_mode_editor = current_mode
        st.session_state.dashboard_mode_source = current_mode
    with st.form("dashboard_mode_form"):
        mode = st.radio("选择问答模式", ["agent", "rag"], key="dashboard_mode_editor",
            format_func=lambda value: "Agent：自主、多次检索" if value == "agent" else "普通 RAG：一次检索后回答")
        st.caption("Agent 默认启用，每轮最多 3 次检索、5 次模型调用，使用最近 5 条历史消息。模式保存后下一轮问答生效。")
        if st.form_submit_button("保存问答模式", type="primary"):
            store.set_setting("chat_mode", mode)
            st.session_state.dashboard_mode_source = mode
            st.success("问答模式已保存，下一轮问答生效。")
    st.subheader("系统提示词")
    current = store.get_setting("system_prompt", ChatService.SYSTEM_PROMPT)
    if st.session_state.get("dashboard_prompt_source") != current:
        st.session_state.dashboard_prompt_editor = current
        st.session_state.dashboard_prompt_source = current

    def restore_default():
        # Fill the editor only; the user explicitly saves to apply the default.
        st.session_state.dashboard_prompt_editor = ChatService.SYSTEM_PROMPT

    with st.form("dashboard_prompt_form"):
        st.text_area("系统提示词", key="dashboard_prompt_editor", height=320, max_chars=20000)
        st.caption("提示词保存在本机问答历史库，与问答助手共用；已有设置和对话记录继续保留。")
        save, restore = st.columns([1, 1])
        with save:
            submitted = st.form_submit_button("保存提示词", type="primary", use_container_width=True)
        with restore:
            st.form_submit_button("填入默认提示词", on_click=restore_default, use_container_width=True)
        if submitted:
            updated = st.session_state.dashboard_prompt_editor.strip()
            if not updated:
                st.error("提示词不能为空。")
            else:
                store.set_setting("system_prompt", updated)
                st.session_state.dashboard_prompt_source = updated
                st.success("提示词已保存，后续回答将使用新规则。")
