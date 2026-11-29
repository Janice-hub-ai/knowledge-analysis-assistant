"""SQLite persistence for local chat conversations."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from src.core.settings import REPO_ROOT


class HistoryError(RuntimeError):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code, self.status = code, status


class ChatHistoryStore:
    """Store conversations and messages in a local SQLite database."""

    def __init__(self, database_path: str | Path | None = None) -> None:
        self.path = Path(database_path) if database_path else REPO_ROOT / "data/db/chat_history.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    sources_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_conversation
                    ON messages(conversation_id, id);
                CREATE TABLE IF NOT EXISTS message_feedback (
                    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
                    value TEXT NOT NULL CHECK(value IN ('like', 'dislike'))
                );
                CREATE TABLE IF NOT EXISTS favorite_messages (
                    message_id INTEGER PRIMARY KEY REFERENCES messages(id) ON DELETE CASCADE,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            # Additive migration: existing IDs, source JSON and foreign keys stay intact.
            connection.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(conversations)")}
            if "collection" not in columns:
                connection.execute("ALTER TABLE conversations ADD COLUMN collection TEXT")
            connection.execute("""
                CREATE TABLE IF NOT EXISTS chat_requests (
                    request_id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    question TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('pending','completed','failed')),
                    user_message_id INTEGER REFERENCES messages(id) ON DELETE CASCADE,
                    assistant_message_id INTEGER REFERENCES messages(id) ON DELETE CASCADE,
                    elapsed_ms INTEGER,
                    created_at TEXT NOT NULL
                )
            """)
            connection.execute("""CREATE UNIQUE INDEX IF NOT EXISTS idx_pending_conversation
                                  ON chat_requests(conversation_id) WHERE status = 'pending'""")

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    def create_conversation(self, title: str, collection: str | None = None) -> str:
        conversation_id = uuid4().hex
        now = self._now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO conversations(id, title, created_at, updated_at, collection) VALUES (?, ?, ?, ?, ?)",
                (conversation_id, " ".join(title.split())[:30] or "新对话", now, now, collection),
            )
        return conversation_id

    def list_conversations(self, limit: int = 100) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT id, title, created_at, updated_at, collection FROM conversations "
                "ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def get_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT m.id, m.role, m.content, m.sources_json, m.created_at, "
                "(SELECT value FROM message_feedback f WHERE f.message_id = m.id) AS feedback, "
                "EXISTS(SELECT 1 FROM favorite_messages f WHERE f.message_id = m.id) AS is_favorite "
                "FROM messages m "
                "WHERE conversation_id = ? ORDER BY m.id",
                (conversation_id,),
            ).fetchall()
        return [
            {
                "role": row["role"],
                "id": row["id"],
                "content": row["content"],
                "sources": json.loads(row["sources_json"]),
                "created_at": row["created_at"],
                "feedback": row["feedback"],
                "is_favorite": bool(row["is_favorite"]),
            }
            for row in rows
        ]

    def export_message(self, message_id: int) -> dict:
        """Read a saved assistant answer and its evidence in one database snapshot."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT m.id, m.role, m.content, m.sources_json, m.created_at, c.title "
                "FROM messages m JOIN conversations c ON c.id=m.conversation_id WHERE m.id=?",
                (message_id,),
            ).fetchone()
        if row is None:
            raise HistoryError("NOT_FOUND", "这条回答不存在或已被删除。", 404)
        if row["role"] != "assistant":
            raise HistoryError("INVALID_MESSAGE", "只能导出已生成的助手回答。", 422)
        return {"id": row["id"], "title": row["title"], "content": row["content"],
                "sources": json.loads(row["sources_json"]), "created_at": row["created_at"]}

    def add_message(
        self,
        conversation_id: str,
        role: str,
        content: str,
        sources: list[dict[str, Any]] | None = None,
    ) -> None:
        if role not in {"user", "assistant"}:
            raise ValueError("role must be 'user' or 'assistant'")
        now = self._now()
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO messages(conversation_id, role, content, sources_json, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (conversation_id, role, content, json.dumps(sources or [], ensure_ascii=False), now),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )

    def delete_conversation(self, conversation_id: str) -> None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._assert_idle(connection, conversation_id)
            connection.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))

    def set_feedback(self, message_id: int, value: str | None) -> None:
        if value not in {"like", "dislike", None}:
            raise ValueError("feedback must be 'like' or 'dislike'")
        with self._connect() as connection:
            self._assert_assistant(connection, message_id)
            if value is None:
                connection.execute("DELETE FROM message_feedback WHERE message_id = ?", (message_id,))
                return
            connection.execute(
                "INSERT INTO message_feedback(message_id, value) VALUES (?, ?) "
                "ON CONFLICT(message_id) DO UPDATE SET value = excluded.value",
                (message_id, value),
            )

    def toggle_favorite(self, message_id: int) -> None:
        with self._connect() as connection:
            current = connection.execute(
                "SELECT 1 FROM favorite_messages WHERE message_id = ?", (message_id,)
            ).fetchone()
            if current:
                connection.execute("DELETE FROM favorite_messages WHERE message_id = ?", (message_id,))
            else:
                connection.execute(
                    "INSERT INTO favorite_messages(message_id, created_at) VALUES (?, ?)",
                    (message_id, self._now()),
                )

    def list_favorites(self) -> list[dict[str, Any]]:
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT m.id, m.conversation_id, m.content, m.sources_json, c.title, f.created_at, "
                "(SELECT p.content FROM messages p WHERE p.conversation_id = m.conversation_id "
                "AND p.id < m.id AND p.role = 'user' ORDER BY p.id DESC LIMIT 1) AS question "
                "FROM favorite_messages f JOIN messages m ON m.id = f.message_id "
                "JOIN conversations c ON c.id = m.conversation_id "
                "ORDER BY f.created_at DESC"
            ).fetchall()
        return [
            {
                "id": row["id"],
                "conversation_id": row["conversation_id"],
                "content": row["content"],
                "sources": json.loads(row["sources_json"]),
                "title": row["title"],
                "question": row["question"] or "",
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def get_setting(self, key: str, default: str = "") -> str:
        with self._connect() as connection:
            row = connection.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO app_settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, value),
            )

    @staticmethod
    def _assert_assistant(connection, message_id: int) -> None:
        row = connection.execute("SELECT role FROM messages WHERE id = ?", (message_id,)).fetchone()
        if row is None:
            raise HistoryError("NOT_FOUND", "这条回答不存在。", 404)
        if row["role"] != "assistant":
            raise HistoryError("INVALID_MESSAGE", "只能对助手回答进行此操作。", 422)

    @staticmethod
    def _assert_idle(connection, conversation_id: str) -> None:
        if connection.execute("SELECT 1 FROM chat_requests WHERE conversation_id = ? AND status = 'pending'",
                              (conversation_id,)).fetchone():
            raise HistoryError("CONVERSATION_BUSY", "这段对话正在生成回答，请稍后再试。")

    def get_conversation(self, conversation_id: str) -> dict[str, Any]:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if row is None:
            raise HistoryError("NOT_FOUND", "这段对话不存在或已被删除。", 404)
        return dict(row)

    def conversation_page(self, q: str = "", page: int = 1, limit: int = 20) -> dict[str, Any]:
        with self._connect() as connection:
            # instr performs a literal substring search, including percent/underscore characters.
            params = (q,)
            total = connection.execute("SELECT COUNT(*) FROM conversations WHERE instr(lower(title), lower(?)) > 0",
                                       params).fetchone()[0]
            rows = connection.execute(
                "SELECT * FROM conversations WHERE instr(lower(title), lower(?)) > 0 "
                "ORDER BY updated_at DESC, rowid DESC LIMIT ? OFFSET ?",
                (*params, limit, (page - 1) * limit),
            ).fetchall()
        return {"items": [dict(row) for row in rows], "total": total, "page": page, "limit": limit}

    def update_conversation(self, conversation_id: str, *, title: str | None = None,
                            collection: str | None = None) -> dict[str, Any]:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._assert_idle(connection, conversation_id)
            row = connection.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            if row is None:
                raise HistoryError("NOT_FOUND", "这段对话不存在。", 404)
            if collection is not None and row["collection"] is not None and collection != row["collection"]:
                raise HistoryError("COLLECTION_FIXED", "更换知识库请新建对话。")
            if title is not None:
                connection.execute("UPDATE conversations SET title = ? WHERE id = ?", (title.strip()[:80], conversation_id))
            if collection is not None:
                connection.execute("UPDATE conversations SET collection = ? WHERE id = ?", (collection, conversation_id))
        return self.get_conversation(conversation_id)

    def set_favorite(self, message_id: int, value: bool) -> None:
        with self._connect() as connection:
            self._assert_assistant(connection, message_id)
            if value:
                connection.execute("INSERT OR IGNORE INTO favorite_messages VALUES (?, ?)", (message_id, self._now()))
            else:
                connection.execute("DELETE FROM favorite_messages WHERE message_id = ?", (message_id,))

    def favorite_page(self, page: int = 1, limit: int = 20) -> dict[str, Any]:
        # Existing helper is also used by the Streamlit application.
        items = self.list_favorites()
        return {"items": items[(page - 1) * limit:page * limit], "total": len(items), "page": page, "limit": limit}

    def recover_interrupted_requests(self) -> None:
        """Called once on startup. The local web server runs exactly one worker."""
        with self._connect() as connection:
            connection.execute("UPDATE chat_requests SET status = 'failed' WHERE status = 'pending'")

    def reserve_request(self, conversation_id: str, request_id: str, question: str) -> dict | None:
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute("SELECT * FROM chat_requests WHERE request_id = ?", (request_id,)).fetchone()
            if row:
                if row["conversation_id"] != conversation_id or row["question"] != question:
                    raise HistoryError("REQUEST_ID_CONFLICT", "请求标识已用于其他问题，请重新发送。")
                if row["status"] == "completed":
                    return dict(row)
                if row["status"] == "pending":
                    raise HistoryError("REQUEST_IN_PROGRESS", "这个问题仍在处理中，请稍后重试。")
            self._assert_idle(connection, conversation_id)
            conversation = connection.execute("SELECT collection FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
            if conversation is None:
                raise HistoryError("NOT_FOUND", "这段对话不存在。", 404)
            if not conversation["collection"]:
                raise HistoryError("COLLECTION_REQUIRED", "请先为这段旧对话选择知识库。", 422)
            connection.execute(
                "INSERT INTO chat_requests(request_id,conversation_id,question,status,created_at) VALUES (?,?,?,'pending',?) "
                "ON CONFLICT(request_id) DO UPDATE SET status = 'pending', created_at = excluded.created_at",
                (request_id, conversation_id, question, self._now()),
            )
        return None

    def fail_request(self, request_id: str) -> None:
        with self._connect() as connection:
            connection.execute("UPDATE chat_requests SET status = 'failed' WHERE request_id = ? AND status = 'pending'", (request_id,))

    def complete_request(self, conversation_id: str, request_id: str, question: str,
                         answer: str, sources: list[dict], elapsed_ms: int) -> dict:
        now = self._now()
        with self._connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            user = connection.execute(
                "INSERT INTO messages(conversation_id,role,content,sources_json,created_at) VALUES (?,'user',?,'[]',?)",
                (conversation_id, question, now),
            ).lastrowid
            assistant = connection.execute(
                "INSERT INTO messages(conversation_id,role,content,sources_json,created_at) VALUES (?,'assistant',?,?,?)",
                (conversation_id, answer, json.dumps(sources, ensure_ascii=False), now),
            ).lastrowid
            count = connection.execute("SELECT COUNT(*) FROM messages WHERE conversation_id = ?", (conversation_id,)).fetchone()[0]
            if count == 2:
                connection.execute("UPDATE conversations SET title = ? WHERE id = ?", (" ".join(question.split())[:30], conversation_id))
            connection.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
            connection.execute("UPDATE chat_requests SET status = 'completed', user_message_id = ?, assistant_message_id = ?, elapsed_ms = ? WHERE request_id = ?",
                               (user, assistant, elapsed_ms, request_id))
            row = connection.execute("SELECT * FROM chat_requests WHERE request_id = ?", (request_id,)).fetchone()
        return dict(row)

    def request_response(self, row: dict) -> dict:
        messages = {m["id"]: m for m in self.get_messages(row["conversation_id"])}
        return {"conversation_id": row["conversation_id"], "request_id": row["request_id"],
                "elapsed_ms": row["elapsed_ms"], "user_message": messages[row["user_message_id"]],
                "assistant_message": messages[row["assistant_message_id"]]}

