"""Standalone dashboard prompt edits are consumed by the HTTP assistant."""
from unittest.mock import Mock

from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from src.chat.history_store import ChatHistoryStore
from src.chat.chat_service import ChatService
from src.web.app import create_app


def test_dashboard_prompt_saves_to_the_existing_chat_store(tmp_path, monkeypatch):
    store = ChatHistoryStore(tmp_path / 'chat.db')
    store.set_setting('system_prompt', '已经保存的规则')
    monkeypatch.setattr('src.observability.dashboard.pages.prompt_settings.ChatHistoryStore', lambda: store)
    def page():
        from src.observability.dashboard.pages.prompt_settings import render
        render()
    app = AppTest.from_function(page, default_timeout=10).run()
    assert not app.exception
    assert app.text_area[0].value == '已经保存的规则'
    app.text_area[0].set_value('仅根据资料回答，并列出引用')
    next(b for b in app.button if b.label == '保存提示词').click().run()
    assert not app.exception
    assert store.get_setting('system_prompt') == '仅根据资料回答，并列出引用'
    model = Mock()
    model.answer.return_value = ('依据资料回答', [])
    with TestClient(create_app(tmp_path / 'chat.db', collection_provider=lambda: (['manuals'], 'manuals'), chat_service=model)) as client:
        conversation = client.post('/api/v1/conversations', json={'collection': 'manuals'}).json()['id']
        response = client.post(f'/api/v1/conversations/{conversation}/messages', json={'question': '如何使用？', 'request_id': 'prompt-check'})
        assert response.status_code == 200
        assert model.answer.call_args.kwargs['system_prompt'] == '仅根据资料回答，并列出引用'


def test_empty_prompt_is_rejected_and_defaults_require_save(tmp_path, monkeypatch):
    store = ChatHistoryStore(tmp_path / 'chat.db')
    store.set_setting('system_prompt', '原规则')
    monkeypatch.setattr('src.observability.dashboard.pages.prompt_settings.ChatHistoryStore', lambda: store)
    def page():
        from src.observability.dashboard.pages.prompt_settings import render
        render()
    app = AppTest.from_function(page, default_timeout=10).run()
    app.text_area[0].set_value('   ')
    next(b for b in app.button if b.label == '保存提示词').click().run()
    assert not app.exception
    assert app.error and store.get_setting('system_prompt') == '原规则'
    next(b for b in app.button if b.label == '填入默认提示词').click().run()
    assert not app.exception
    assert app.text_area[0].value == ChatService.SYSTEM_PROMPT
    assert store.get_setting('system_prompt') == '原规则'
    next(b for b in app.button if b.label == '保存提示词').click().run()
    assert store.get_setting('system_prompt') == ChatService.SYSTEM_PROMPT


def test_management_bookmarks_redirect_to_the_dashboard(tmp_path, monkeypatch):
    monkeypatch.setenv('CHAT_ADMIN_URL', 'http://localhost:8502/console/')
    with TestClient(create_app(tmp_path / 'chat.db')) as client:
        assert client.get('/api/v1/health').json()['admin_url'] == 'http://localhost:8502/console/'
        for path, page in [('/admin', ''), ('/admin/evaluations', '_page_evaluation_panel')]:
            response = client.get(path, follow_redirects=False)
            assert response.status_code == 302
            assert response.headers['location'] == 'http://localhost:8502/console/' + page
        monkeypatch.setenv('CHAT_ADMIN_URL', 'javascript:alert(1)')
        assert client.get('/api/v1/health').json()['admin_url'] == 'http://localhost:8501/'
        assert client.get('/api/v1/unknown').status_code == 404
