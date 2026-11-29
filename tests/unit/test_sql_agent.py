"""The real Qwen-Agent loop with bounded SQL tools and deterministic native responses."""
from dataclasses import replace
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from src.chat import agent_service as module
from src.chat.agent_service import KnowledgeAgentService
from src.chat.chat_service import ChatServiceError
from src.chat.sql_service import DatabaseConfig
from src.core.settings import load_settings
from tests.unit.test_knowledge_agent import Client, evidence, final, tool


def db_tool(name, params, ident):
    return tool("", ident, name, json.dumps(params))


@pytest.fixture
def setup(monkeypatch):
    settings = load_settings()
    settings = replace(settings, llm=replace(settings.llm, provider="deepseek", model="unit-model", api_key="unit-key"))
    monkeypatch.setattr(module, "TraceCollector", Mock())
    db = Mock()
    db.config.return_value = DatabaseConfig(enabled=True, collection="shop", password="unit-password")
    db.schema.return_value = {"tables": [{"name": "orders", "columns": [{"name": "paid_amount"}]}], "total": 1, "described": ["orders"]}
    db.query.return_value = {"sql": "SELECT SUM(paid_amount) AS total FROM orders LIMIT 201", "tables": ["orders"],
        "columns": ["total"], "rows": [["123.40"]], "row_count": 1, "truncated": False,
        "queried_at": "2026-11-29T10:00:00+08:00", "elapsed_ms": 1, "status": "ok"}
    retrieval = Mock()
    retrieval.retrieve.return_value = evidence("metric")
    def make(outputs):
        client = Client(outputs)
        service = KnowledgeAgentService(settings_factory=lambda: settings, client_factory=lambda _: client,
            retriever_factory=lambda **_: retrieval, database_service=db)
        return service, client
    return make, db, retrieval


def test_schema_sql_and_knowledge_share_citations_and_query_cache(setup):
    make, db, _ = setup
    service, client = make([tool("支付销售额口径"),
        db_tool("describe_database", {"tables": ["orders"]}, "s1"),
        db_tool("query_database", {"sql": "SELECT SUM(paid_amount) AS total FROM orders"}, "q1"),
        db_tool("query_database", {"sql": "SELECT SUM(paid_amount) AS total FROM orders"}, "q2"),
        final("## 核心结果\n支付销售额为 123.40 元。[2]\n口径采用支付金额。[1]")])
    answer, sources = service.answer("生成销售分析报告", collection="shop", request_id="req", conversation_id="conv")
    assert "123.40" in answer and [s["index"] for s in sources] == [1, 2]
    assert sources[1]["kind"] == "sql" and sources[1]["rows"] == [["123.40"]]
    db.query.assert_called_once()
    assert db.query.call_args.args[2] == {"orders"}
    assert client.closed
    assert {t["function"]["name"] for t in client.calls[0]["tools"]} == {"search_knowledge", "describe_database", "query_database"}


def test_other_knowledge_collection_never_receives_sql_tools(setup):
    make, db, _ = setup
    service, client = make([tool("口径"), final()])
    service.answer("问题", collection="other")
    assert [t["function"]["name"] for t in client.calls[0]["tools"]] == ["search_knowledge"]
    db.query.assert_not_called()


def test_sql_can_recover_from_safe_query_error(setup):
    make, db, _ = setup
    result = db.query.return_value
    db.query.side_effect = [ChatServiceError("请修正字段", "SQL_QUERY_FAILED"), result]
    service, client = make([db_tool("describe_database", {"tables": ["orders"]}, "s"),
        db_tool("query_database", {"sql": "SELECT invalid FROM orders"}, "q1"),
        db_tool("query_database", {"sql": "SELECT SUM(paid_amount) FROM orders"}, "q2"), final("123.40 元。[1]")])
    assert service.answer("统计", collection="shop")[1][0]["kind"] == "sql"
    assert db.query.call_count == 2
    assert "SQL_QUERY_FAILED" in json.dumps(client.calls[2], ensure_ascii=False)


def test_database_failure_is_not_empty_evidence(setup):
    make, db, _ = setup
    db.query.side_effect = ChatServiceError("连接失败", "DATABASE_UNAVAILABLE")
    service, client = make([db_tool("query_database", {"sql": "SELECT * FROM orders"}, "q")])
    with pytest.raises(ChatServiceError) as error:
        service.answer("统计", collection="shop")
    assert error.value.code == "DATABASE_UNAVAILABLE" and client.closed


def test_truncated_result_cannot_be_cited_as_complete_report(setup):
    make, db, _ = setup
    db.query.return_value["truncated"] = True
    service, _ = make([db_tool("query_database", {"sql": "SELECT * FROM orders"}, "q"), final("完整报告。[1]")])
    with pytest.raises(ChatServiceError) as error:
        service.answer("报告", collection="shop")
    assert error.value.code == "SQL_RESULT_TRUNCATED"


def test_query_budget_stops_actual_execution(setup):
    make, db, _ = setup
    outputs = [db_tool("query_database", {"sql": f"SELECT order_id FROM orders LIMIT {n}"}, f"q{n}") for n in range(1, 6)]
    service, _ = make(outputs + [final("查询结果。[1]")])
    service.answer("分析", collection="shop")
    assert db.query.call_count == 4
