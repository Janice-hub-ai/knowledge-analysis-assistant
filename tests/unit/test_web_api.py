"""HTTP/storage contracts, using temporary databases and deterministic model doubles."""

import sqlite3
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from src.chat.chat_service import ChatServiceError
from src.chat.history_store import ChatHistoryStore
from src.web.app import create_app


class Answerer:
    def __init__(self):
        self.calls = []
        self.failure = False

    def answer(self, question, **kwargs):
        self.calls.append((question, kwargs))
        if self.failure:
            raise ChatServiceError("模型暂时不可用，请重试。")
        return "这是有依据的回答。[1]", [{"index": 1, "chunk_id": "chunk-1", "source": r"C:\private\manual.pdf",
                                   "page": 3, "text_snippet": "资料依据", "score": .82,
                                   "metadata": {"private": "secret"}}]


@pytest.fixture
def setup(tmp_path):
    model = Answerer()
    path = tmp_path / "history.sqlite3"
    app = create_app(path, lambda: (["manuals", "policies"], "manuals"), model)
    with TestClient(app) as client:
        yield client, model, path


def new_chat(client):
    response = client.post("/api/v1/conversations", json={"collection": "manuals"})
    assert response.status_code == 201
    return response.json()["id"]


def ask(client, chat, question="资料中的步骤是什么？", request_id="turn-1"):
    return client.post(f"/api/v1/conversations/{chat}/messages", json={"question": question, "request_id": request_id})


def test_real_routes_and_source_redaction(setup):
    client, model, _ = setup
    assert client.get("/api/v1/health").json()["status"] == "ok"
    assert client.get("/api/v1/collections").json()["default_collection"] == "manuals"
    chat = new_chat(client)
    response = ask(client, chat)
    assert response.status_code == 200
    data = response.json()
    assert data["user_message"]["id"] != data["assistant_message"]["id"]
    assert data["assistant_message"]["sources"] == [{"index": 1, "chunk_id": "chunk-1", "file_name": "manual.pdf", "page": 3, "text_snippet": "资料依据"}]
    assert "private" not in response.text and "score" not in response.text
    detail = client.get(f"/api/v1/conversations/{chat}").json()
    assert detail["title"] == "资料中的步骤是什么？"
    assert len(detail["messages"]) == 2
    assert model.calls[0][1]["history"] == []


def test_followup_and_conversation_isolation(setup):
    client, model, _ = setup
    chat = new_chat(client)
    ask(client, chat)
    ask(client, chat, "第一步呢？", "turn-2")
    assert [m["role"] for m in model.calls[-1][1]["history"]] == ["user", "assistant"]
    other = new_chat(client)
    ask(client, other, request_id="turn-other")
    assert model.calls[-1][1]["history"] == []


def test_idempotent_replay_after_restart(setup):
    client, model, path = setup
    chat = new_chat(client)
    original = ask(client, chat).json()
    assert ask(client, chat).json() == original
    assert len(model.calls) == 1
    replacement = Answerer()
    with TestClient(create_app(path, lambda: (["manuals"], "manuals"), replacement)) as restarted:
        assert ask(restarted, chat).json() == original
    assert replacement.calls == []
    assert ask(client, chat, "不同的问题", "turn-1").status_code == 409


def test_failure_rolls_back_and_retry_is_clean(setup):
    client, model, _ = setup
    chat = new_chat(client)
    model.failure = True
    response = ask(client, chat)
    assert response.status_code == 503
    assert response.json()["code"] == "GENERATION_FAILED"
    assert client.get(f"/api/v1/conversations/{chat}").json()["messages"] == []
    model.failure = False
    assert ask(client, chat).status_code == 200
    assert len(client.get(f"/api/v1/conversations/{chat}").json()["messages"]) == 2


def test_feedback_favorite_and_cascade(setup):
    client, _, _ = setup
    chat = new_chat(client)
    result = ask(client, chat).json()
    mid = result["assistant_message"]["id"]
    for value in ["like", "dislike", None]:
        assert client.put(f"/api/v1/messages/{mid}/feedback", json={"value": value}).status_code == 200
        assert client.get(f"/api/v1/conversations/{chat}").json()["messages"][-1]["feedback"] == value
    for _ in range(2):
        assert client.put(f"/api/v1/messages/{mid}/favorite", json={"is_favorite": True}).status_code == 200
    assert client.get("/api/v1/favorites").json()["total"] == 1
    assert "private" not in client.get("/api/v1/favorites").text
    assert client.put(f"/api/v1/messages/{result['user_message']['id']}/favorite", json={"is_favorite": True}).status_code == 422
    assert client.delete(f"/api/v1/conversations/{chat}").status_code == 200
    assert client.get("/api/v1/favorites").json()["total"] == 0
    assert client.get(f"/api/v1/conversations/{chat}").status_code == 404


@pytest.mark.parametrize("body", [
    {"question": " ", "request_id": "empty"},
    {"question": "a" * 4001, "request_id": "long"},
    {"question": "问题", "request_id": "bad/id"},
    {"question": "问题", "request_id": "id", "history": []},
    {"question": "问题", "request_id": "id", "system_prompt": "绕过约束"},
])
def test_validation_and_error_shape(setup, body):
    client, model, _ = setup
    response = client.post(f"/api/v1/conversations/{new_chat(client)}/messages", json=body)
    assert response.status_code == 422
    assert set(response.json()) == {"code", "message", "request_id"}
    assert not model.calls


def test_fixed_collection_and_legacy_binding(setup):
    client, _, path = setup
    chat = new_chat(client)
    assert client.patch(f"/api/v1/conversations/{chat}", json={"collection": "policies"}).status_code == 409
    legacy = ChatHistoryStore(path).create_conversation("旧记录")
    assert ask(client, legacy).json()["code"] == "COLLECTION_REQUIRED"
    assert client.patch(f"/api/v1/conversations/{legacy}", json={"collection": "manuals"}).status_code == 200
    assert ask(client, legacy).status_code == 200


def test_empty_or_unavailable_collections(tmp_path):
    with TestClient(create_app(tmp_path / "empty.db", lambda: ([], "missing"))) as client:
        assert client.get("/api/v1/collections").json() == {"items": [], "default_collection": None}
        assert client.post("/api/v1/conversations", json={"collection": "missing"}).status_code == 422
    def broken():
        raise RuntimeError("sk-secret-internal-error")
    with TestClient(create_app(tmp_path / "broken.db", broken)) as client:
        response = client.get("/api/v1/collections")
        assert response.status_code == 503 and "sk-secret" not in response.text


def test_pagination_literal_search_and_title(setup):
    client, _, _ = setup
    for i in range(23):
        chat = new_chat(client)
        client.patch(f"/api/v1/conversations/{chat}", json={"title": f"记录-{i}"})
    page = client.get("/api/v1/conversations?page=2").json()
    assert page["total"] == 23 and len(page["items"]) == 3
    assert client.get("/api/v1/conversations?q=%25").json()["total"] == 0
    assert client.get("/api/v1/conversations?q=记录-22").json()["total"] == 1


def test_concurrent_generation_and_delete_are_rejected(tmp_path):
    entered, release = Event(), Event()
    class Blocking(Answerer):
        def answer(self, question, **kwargs):
            entered.set()
            assert release.wait(10)
            return super().answer(question, **kwargs)
    model = Blocking()
    with TestClient(create_app(tmp_path / "busy.db", lambda: (["manuals"], "manuals"), model)) as client:
        chat = new_chat(client)
        with ThreadPoolExecutor(1) as executor:
            future = executor.submit(ask, client, chat)
            try:
                assert entered.wait(5)
                assert ask(client, chat).json()["code"] == "REQUEST_IN_PROGRESS"
                assert ask(client, chat, request_id="different").json()["code"] == "CONVERSATION_BUSY"
                assert client.delete(f"/api/v1/conversations/{chat}").status_code == 409
            finally:
                release.set()
            assert future.result().status_code == 200
        assert len(model.calls) == 1


def test_legacy_migration_retains_ids_and_sources(tmp_path):
    path = tmp_path / "legacy.db"
    with sqlite3.connect(path) as db:
        db.executescript("""
          CREATE TABLE conversations(id TEXT PRIMARY KEY,title TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
          CREATE TABLE messages(id INTEGER PRIMARY KEY AUTOINCREMENT,conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL,content TEXT NOT NULL,sources_json TEXT NOT NULL DEFAULT '[]',created_at TEXT NOT NULL);
          INSERT INTO conversations VALUES('old','旧标题','2026-01-01','2026-01-01');
          INSERT INTO messages VALUES(41,'old','assistant','旧回答','[{"source":"old.pdf"}]','2026-01-01');
        """)
    store = ChatHistoryStore(path)
    store.set_feedback(41, "like")
    store.set_favorite(41, True)
    again = ChatHistoryStore(path)
    message = again.get_messages("old")[0]
    assert message["id"] == 41 and message["sources"] == [{"source": "old.pdf"}]
    assert message["feedback"] == "like" and message["is_favorite"]
    assert again.get_conversation("old")["collection"] is None


def test_spa_fallback_does_not_swallow_api_or_asset_errors(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>Knowledge</html>")
    with TestClient(create_app(tmp_path / "spa.db", frontend_dir=dist)) as client:
        for path in ["/", "/history", "/favorites", "/chat/example", "/documents", "/settings"]:
            assert client.get(path).status_code == 200
            assert "text/html" in client.get(path).headers["content-type"]
        for path in ["/api/v1/not-real", "/assets/missing.js", "/not-a-route"]:
            assert client.get(path).status_code == 404
            assert client.get(path).headers["content-type"].startswith("application/json")


def test_catalog_and_retriever_share_chroma_client_settings(tmp_path, monkeypatch):
    """Listing collections must not prevent retrieval from opening the same store."""
    from src.libs.vector_store.chroma_store import ChromaStore
    from src.web.app import list_collections

    settings = SimpleNamespace(vector_store=SimpleNamespace(
        persist_directory=str(tmp_path / "chroma"), collection_name="sample"))
    monkeypatch.setattr("src.web.app.load_settings", lambda: settings)
    first = ChromaStore(settings, collection_name="sample")
    first.upsert([{"id": "example", "vector": [1., 0., 0.], "metadata": {"text": "example"}}])
    assert list_collections() == (["sample"], "sample")
    second = ChromaStore(settings, collection_name="sample")
    assert second.collection.count() == 1
