"""Mode selection uses the existing API persistence and transaction contracts."""
from unittest.mock import Mock

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from src.chat.chat_service import ChatServiceError
from src.chat.history_store import ChatHistoryStore
from src.web.app import create_app


def test_mode_defaults_to_agent_switches_next_turn_and_survives_restart(tmp_path):
    rag, agent = Mock(), Mock()
    rag.answer.return_value = ("普通 RAG", [])
    agent.answer.return_value = ("Agent 回答", [])
    path = tmp_path / "history.db"
    with TestClient(create_app(path, lambda: (["manuals"], "manuals"), rag, agent_service=agent)) as client:
        assert client.get('/api/v1/admin/chat-mode').json() == {'mode': 'agent'}
        chat = client.post('/api/v1/conversations', json={'collection': 'manuals'}).json()['id']
        route = f'/api/v1/conversations/{chat}/messages'
        body = {'question': '问题', 'request_id': 'first'}
        first = client.post(route, json=body)
        assert first.json()['assistant_message']['content'] == 'Agent 回答'
        assert client.post(route, json=body).json()['assistant_message']['id'] == first.json()['assistant_message']['id']
        assert agent.answer.call_count == 1
        assert client.put('/api/v1/admin/chat-mode', json={'mode': 'invalid'}).status_code == 422
        assert client.put('/api/v1/admin/chat-mode', json={'mode': 'rag'}).json() == {'mode': 'rag'}
        assert client.post(route, json=body).json()['assistant_message']['id'] == first.json()['assistant_message']['id']
        assert agent.answer.call_count == 1 and rag.answer.call_count == 0
        result = client.post(route, json={'question': '追问', 'request_id': 'second'})
        assert result.json()['assistant_message']['content'] == '普通 RAG'
        assert rag.answer.call_count == 1
        assert agent.answer.call_count == 1
    with TestClient(create_app(path)) as client:
        assert client.get('/api/v1/admin/chat-mode').json() == {'mode': 'rag'}


def test_agent_failure_keeps_history_clean_and_retry_has_no_duplicates(tmp_path):
    agent = Mock()
    agent.answer.side_effect = ChatServiceError('执行失败', 'AGENT_LIMIT_REACHED')
    with TestClient(create_app(tmp_path / 'chat.db', lambda: (['manuals'], 'manuals'), agent_service=agent)) as client:
        chat = client.post('/api/v1/conversations', json={'collection': 'manuals'}).json()['id']
        route = f'/api/v1/conversations/{chat}/messages'
        body = {'question': '问题', 'request_id': 'retry'}
        response = client.post(route, json=body)
        assert response.status_code == 503 and response.json()['code'] == 'AGENT_LIMIT_REACHED'
        assert client.get(f'/api/v1/conversations/{chat}').json()['messages'] == []
        agent.answer.side_effect = None
        agent.answer.return_value = ('回答', [])
        assert client.post(route, json=body).status_code == 200
        assert len(client.get(f'/api/v1/conversations/{chat}').json()['messages']) == 2


def test_dashboard_mode_changes_the_shared_setting_without_changing_prompt(tmp_path, monkeypatch):
    store = ChatHistoryStore(tmp_path / 'chat.db')
    store.set_setting('system_prompt', '保留规则')
    monkeypatch.setattr('src.observability.dashboard.pages.prompt_settings.ChatHistoryStore', lambda: store)
    def page():
        from src.observability.dashboard.pages.prompt_settings import render
        render()
    app = AppTest.from_function(page, default_timeout=10).run()
    assert not app.exception and app.radio[0].value == 'agent'
    app.radio[0].set_value('rag')
    next(b for b in app.button if b.label == '保存问答模式').click().run()
    assert not app.exception and store.get_setting('chat_mode') == 'rag'
    assert store.get_setting('system_prompt') == '保留规则'
