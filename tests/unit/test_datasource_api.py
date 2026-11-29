"""HTTP secret redaction and real SQLite persistence of SQL evidence and settings."""
from unittest.mock import Mock

from fastapi.testclient import TestClient

from src.chat.chat_service import ChatServiceError
from src.web.app import create_app


def test_datasource_config_validation_and_secret_storage(tmp_path):
    app = create_app(tmp_path / "chat.db", lambda: (["shop"], "shop"))
    with TestClient(app) as client:
        db = app.state.datasource
        db.inspect = Mock(return_value=[{"name": "orders", "comment": ""}])
        # Route verifies an existing knowledge collection using the manager's shared catalog.
        app.state.management.catalog = lambda: (["shop"], "shop")
        assert not client.get("/api/v1/datasource").json()["password_configured"]
        body = {"enabled": True, "collection": "shop", "password": "unit-only-secret"}
        result = client.post("/api/v1/datasource/test", json=body)
        assert result.status_code == 200 and result.json()["success"]
        result = client.put("/api/v1/datasource", json=body)
        assert result.status_code == 200 and result.json()["enabled"]
        assert "unit-only-secret" not in result.text and "password_encrypted" not in result.text
        assert "unit-only-secret" not in app.state.store.get_setting("mysql_source")
        assert client.put("/api/v1/datasource", json={**body, "username": "root"}).status_code == 422
        assert client.put("/api/v1/datasource", json={**body, "collection": "unknown"}).status_code == 422
        result = client.put("/api/v1/datasource", json={**body, "password": None})
        assert result.status_code == 200
        assert client.post("/api/v1/datasource/disable").json()["enabled"] is False
    with TestClient(create_app(tmp_path / "chat.db")) as client:
        saved = client.get("/api/v1/datasource").json()
        assert saved["password_configured"] and not saved["enabled"]


def test_sql_evidence_survives_replay_history_and_favorites(tmp_path):
    source = {"index": 1, "chunk_id": "sql:one", "kind": "sql", "file_name": "SQL 查询 1",
        "page": None, "text_snippet": "完整结果", "sql": "SELECT COUNT(*) AS n FROM orders LIMIT 201",
        "columns": ["n"], "rows": [[10000]], "row_count": 1, "truncated": False,
        "queried_at": "2026-11-29T12:00:00+08:00", "elapsed_ms": 1, "status": "ok", "tables": ["orders"],
        "password": "must-not-leak", "internal_path": "C:/private"}
    agent = Mock()
    agent.answer.return_value = ("订单数为 10000。[1]", [source])
    with TestClient(create_app(tmp_path / "chat.db", lambda: (["shop"], "shop"), agent_service=agent)) as client:
        chat = client.post("/api/v1/conversations", json={"collection": "shop"}).json()["id"]
        url = f"/api/v1/conversations/{chat}/messages"
        body = {"question": "统计订单", "request_id": "sql-one"}
        first = client.post(url, json=body)
        assert first.status_code == 200
        answer = first.json()["assistant_message"]
        assert answer["sources"][0]["rows"] == [[10000]]
        assert "must-not-leak" not in first.text and "C:/private" not in first.text
        assert client.post(url, json=body).json() == first.json() and agent.answer.call_count == 1
        detail = client.get(f"/api/v1/conversations/{chat}").json()
        assert detail["messages"][1]["sources"] == answer["sources"]
        client.put(f"/api/v1/messages/{answer['id']}/favorite", json={"is_favorite": True})
        assert client.get("/api/v1/favorites").json()["items"][0]["sources"] == answer["sources"]
        agent.answer.side_effect = ChatServiceError("数据库故障", "DATABASE_UNAVAILABLE")
        assert client.post(url, json={**body, "request_id": "sql-fail"}).status_code == 503
        assert len(client.get(f"/api/v1/conversations/{chat}").json()["messages"]) == 2
