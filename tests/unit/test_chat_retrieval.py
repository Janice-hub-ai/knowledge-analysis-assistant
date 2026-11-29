"""Shared retrieval and answer failure/empty-result contracts."""

import asyncio
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.chat.chat_service import ChatService, ChatServiceError
from src.core.query_engine.retrieval_service import RetrievalConfig, RetrievalService, RetrievedEvidence
from src.core.response.citation_generator import CitationGenerator
from src.core.response.response_builder import ResponseBuilder
from src.core.types import RetrievalResult
from src.mcp_server.tools.query_knowledge_hub import QueryKnowledgeHubTool


@pytest.fixture
def trace(monkeypatch):
    collector = Mock()
    monkeypatch.setattr("src.core.query_engine.retrieval_service.TraceCollector", lambda: collector)
    return collector


def test_mcp_and_web_use_same_search_results(trace):
    results = [RetrievalResult(chunk_id="c1", score=.9, text="事实依据", metadata={"source_path": "manual.pdf", "page": 2})]
    search = Mock()
    search.search.return_value = results
    config = RetrievalConfig(enable_rerank=False)
    evidence = RetrievalService(config=config, hybrid_search=search).retrieve("问题", source="web", request_id="id", conversation_id="conv")
    mcp = QueryKnowledgeHubTool(config=config, hybrid_search=search, response_builder=ResponseBuilder(enable_multimodal=False))
    response = asyncio.run(mcp.execute("问题"))
    assert [c.to_dict() for c in response.citations] == [c.to_dict() for c in evidence.citations]
    assert "事实依据" in evidence.content and "事实依据" in response.content
    assert trace.collect.call_args_list[0].args[0].metadata["source"] == "web"
    assert trace.collect.call_args_list[0].args[0].metadata["request_id"] == "id"
    assert trace.collect.call_args_list[1].args[0].metadata["source"] == "mcp"


def test_failed_search_is_not_empty_success(trace):
    search = Mock()
    search.search.side_effect = RuntimeError("both stores failed")
    config = RetrievalConfig(enable_rerank=False)
    with pytest.raises(RuntimeError):
        RetrievalService(config=config, hybrid_search=search).retrieve("问题")
    response = asyncio.run(QueryKnowledgeHubTool(config=config, hybrid_search=search).execute("问题"))
    assert response.is_empty and response.metadata["error"]


def test_rerank_failure_falls_back_to_original_order(trace):
    results = [RetrievalResult(chunk_id=str(i), score=.8, text="依据", metadata={}) for i in range(3)]
    search, rerank = Mock(), Mock()
    search.search.return_value = results
    rerank.rerank.side_effect = RuntimeError("rerank unavailable")
    evidence = RetrievalService(hybrid_search=search, reranker=rerank).retrieve("问题", top_k=2)
    assert evidence.results == results[:2]


def configure_chat(monkeypatch, evidence):
    settings = SimpleNamespace(vector_store=SimpleNamespace(collection_name="default"),
        rerank=SimpleNamespace(enabled=False), retrieval=SimpleNamespace(fusion_top_k=5),
        llm=SimpleNamespace(temperature=.2, max_tokens=1024))
    monkeypatch.setattr("src.chat.chat_service.load_settings", lambda: settings)
    retriever = Mock()
    retriever.retrieve.return_value = evidence
    monkeypatch.setattr("src.chat.chat_service.RetrievalService", lambda **kwargs: retriever)
    factory = Mock()
    monkeypatch.setattr("src.chat.chat_service.LLMFactory", factory)
    return retriever, factory


def test_empty_search_skips_model(monkeypatch):
    _, factory = configure_chat(monkeypatch, RetrievedEvidence([], [], ""))
    answer, sources = ChatService().answer("不存在的知识")
    assert "没有检索到" in answer and sources == []
    factory.create.assert_not_called()


def test_chat_history_limits_and_empty_model(monkeypatch):
    results = [RetrievalResult(chunk_id="c", score=.8, text="依据", metadata={"source_path": "a.pdf"})]
    retriever, factory = configure_chat(monkeypatch, RetrievedEvidence(results, CitationGenerator().generate(results), "依据"))
    factory.create.return_value.chat.return_value = SimpleNamespace(content=" ")
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": str(i)} for i in range(12)]
    with pytest.raises(ChatServiceError) as error:
        ChatService().answer("当前问题", history=history)
    assert error.value.code == "EMPTY_ANSWER"
    assert retriever.retrieve.call_args.kwargs["query"] == "此前的问题：8；10。当前问题：当前问题"
    messages = factory.create.return_value.chat.call_args.args[0]
    assert len(messages) == 10  # system + 8 history messages + grounded question


def test_chat_retrieval_failure_has_distinct_code(monkeypatch):
    retriever, factory = configure_chat(monkeypatch, None)
    retriever.retrieve.side_effect = RuntimeError("private internals")
    with pytest.raises(ChatServiceError) as error:
        ChatService().answer("问题")
    assert error.value.code == "RETRIEVAL_FAILED"
    assert "private" not in str(error.value)
    factory.create.assert_not_called()
