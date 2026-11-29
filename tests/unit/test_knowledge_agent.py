"""Exercise the real Qwen-Agent loop with deterministic native model/tool doubles."""
from dataclasses import replace
import json
from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest

from src.chat import agent_service as module
from src.chat.agent_service import KnowledgeAgentService
from src.chat.chat_service import ChatServiceError
from src.core.query_engine.retrieval_service import RetrievedEvidence
from src.core.response.citation_generator import CitationGenerator
from src.core.settings import load_settings
from src.core.types import RetrievalResult


def tool(query, ident="call1", name="search_knowledge", arguments=None):
    return NS(content=None, tool_calls=[NS(id=ident, function=NS(name=name,
        arguments=arguments if arguments is not None else json.dumps({"query": query}, ensure_ascii=False)))])


def final(content="这是依据。[1]", kind="answer"):
    return NS(content=json.dumps({"kind": kind, "content": content}, ensure_ascii=False), tool_calls=[])


def evidence(*ids):
    results = [RetrievalResult(ident, .9, f"{ident} 的资料正文", {"source_path": "C:/private/manual.pdf", "page": 2}) for ident in ids]
    return RetrievedEvidence(results, CitationGenerator().generate(results), "")


class Client:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []
        self.chat = NS(completions=NS(create=self.create))
        self.closed = False

    def create(self, **kwargs):
        self.calls.append(kwargs)
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return NS(choices=[NS(message=output)])

    def close(self):
        self.closed = True


@pytest.fixture
def config(monkeypatch):
    settings = load_settings()
    settings = replace(settings, llm=replace(settings.llm, provider="deepseek", model="unit-model", api_key="unit-key"))
    monkeypatch.setattr(module, "load_settings", lambda: settings)
    collector = Mock()
    monkeypatch.setattr(module, "TraceCollector", lambda: collector)
    return settings, collector


def service(outputs, outcomes):
    client = Client(outputs)
    retrieval = Mock()
    retrieval.retrieve.side_effect = outcomes
    factory = Mock(return_value=retrieval)
    agent = KnowledgeAgentService(client_factory=lambda settings: client, retriever_factory=factory)
    return agent, client, retrieval, factory


def test_single_search_native_tool_protocol_and_sources(config):
    agent, client, retrieval, _ = service([tool("产品说明"), final()], [evidence("c1")])
    answer, sources = agent.answer("问题", collection="manuals", request_id="req", conversation_id="conv")
    assert answer == "这是依据。[1]"
    assert sources[0]["file_name"] == "manual.pdf" and sources[0]["page"] == 2
    assert "C:/private" not in json.dumps(client.calls, ensure_ascii=False)
    assert client.calls[0]["tools"][0]["function"]["name"] == "search_knowledge"
    from jsonschema import Draft202012Validator
    schema = client.calls[0]["tools"][0]["function"]["parameters"]
    assert isinstance(schema, dict)
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate({"query": "产品说明"})
    assert len(client.calls[0]["tools"]) == 1
    returned = client.calls[1]["messages"][-1]
    assert returned["role"] == "tool" and returned["tool_call_id"] == "call1"
    assert "id" not in returned
    assert client.calls[0]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert client.closed
    kwargs = retrieval.retrieve.call_args.kwargs
    assert kwargs["collection"] == "manuals" and kwargs["source"] == "web"
    assert kwargs["request_id"] == "req" and kwargs["conversation_id"] == "conv" and kwargs["agent_step"] == 1
    trace = config[1].collect.call_args.args[0]
    assert trace.metadata["retrieval_calls"] == 1 and trace.metadata["model_calls"] == 2


def test_two_queries_share_one_deduplicated_citation_numbering(config):
    agent, client, retrieval, _ = service([tool("产品甲"), tool("产品乙", "call2"), final("甲乙对比。[1][2][3]")],
        [evidence("c1", "c2"), evidence("c2", "c3")])
    _, sources = agent.answer("比较两个产品", collection="manuals")
    assert [s["chunk_id"] for s in sources] == ["c1", "c2", "c3"]
    assert [s["index"] for s in sources] == [1, 2, 3]
    second = json.loads(client.calls[2]["messages"][-1]["content"])
    assert [s["index"] for s in second["evidence"]] == [2, 3]
    assert retrieval.retrieve.call_count == 2


def test_duplicate_query_reuses_results(config):
    agent, _, retrieval, _ = service([tool("  Product   A "), tool("product a", "call2"), final()], [evidence("c1")])
    agent.answer("问题", collection="manuals")
    assert retrieval.retrieve.call_count == 1
    assert any(s["stage"] == "agent_search_cache" for s in config[1].collect.call_args.args[0].stages)


def test_uses_only_five_valid_history_messages_and_the_bound_collection(config):
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": str(i)} for i in range(10)]
    history += [{"role": "tool", "content": "不可带入"}]
    agent, client, retrieval, _ = service([tool("产品的限制"), final()], [evidence("c1")])
    agent.answer("它有什么限制？", history=history, collection="other", system_prompt="用户保存的规则")
    wire = client.calls[0]["messages"]
    assert [m["content"] for m in wire[1:-1]] == ["5", "6", "7", "8", "9"]
    assert "用户保存的规则" in wire[0]["content"]
    assert retrieval.retrieve.call_args.kwargs["collection"] == "other"


def test_clarification_does_not_create_sources(config):
    agent, _, retrieval, _ = service([final("你想了解哪个产品？", "clarify")], [])
    assert agent.answer("说说它") == ("你想了解哪个产品？", [])
    retrieval.retrieve.assert_not_called()


def test_empty_search_can_change_query_then_report_insufficient(config):
    agent, _, retrieval, _ = service([tool("不明确的问题"), tool("换个检索词", "call2"), final("依据不足", "insufficient")],
        [evidence(), evidence()])
    assert agent.answer("问题") == (module.INSUFFICIENT, [])
    assert retrieval.retrieve.call_count == 2


def test_retrieval_failure_aborts_instead_of_entering_the_model_as_text(config):
    agent, client, _, _ = service([tool("检索")], [RuntimeError("sk-private-secret C:/internal/stack")])
    with pytest.raises(ChatServiceError) as error:
        agent.answer("问题")
    assert error.value.code == "RETRIEVAL_FAILED"
    assert "private" not in str(error.value) and "internal" not in str(error.value)
    assert len(client.calls) == 1 and client.closed


@pytest.mark.parametrize("arguments", ['{"query": ""}', 'not json', '{"query":"问题","collection":"forbidden"}', '{"query":12}'])
def test_invalid_tool_arguments_are_rejected(config, arguments):
    agent, _, retrieval, _ = service([tool("", arguments=arguments)], [])
    with pytest.raises(ChatServiceError) as error:
        agent.answer("问题")
    assert error.value.code == "TOOL_CALL_INVALID"
    retrieval.retrieve.assert_not_called()


def test_unregistered_tool_is_never_executed(config):
    agent, _, retrieval, _ = service([tool("", name="run_shell")], [])
    with pytest.raises(ChatServiceError) as error:
        agent.answer("问题")
    assert error.value.code == "TOOL_CALL_INVALID"
    retrieval.retrieve.assert_not_called()


def test_missing_native_call_id_is_rejected_before_execution(config):
    agent, _, retrieval, _ = service([tool("问题", ident=None)], [])
    with pytest.raises(ChatServiceError) as error:
        agent.answer("问题")
    assert error.value.code == "TOOL_CALL_INVALID"
    retrieval.retrieve.assert_not_called()


def test_three_searches_force_a_final_response(config):
    agent, client, retrieval, _ = service([tool("一"), tool("二", "call2"), tool("三", "call3"), final()],
        [evidence("c1"), evidence("c1"), evidence("c1")])
    agent.answer("问题")
    assert retrieval.retrieve.call_count == 3 and len(client.calls) == 4
    assert "tools" not in client.calls[-1]


def test_five_model_calls_force_completion_and_cannot_loop_forever(config):
    outputs = [tool("相同查询", f"call{i}") for i in range(5)]
    agent, client, retrieval, _ = service(outputs, [evidence("c1")])
    with pytest.raises(ChatServiceError) as error:
        agent.answer("问题")
    assert error.value.code == "AGENT_LIMIT_REACHED"
    assert len(client.calls) == 5 and retrieval.retrieve.call_count == 1
    assert "tools" not in client.calls[-1]


@pytest.mark.parametrize("output,code", [(final(), "UNGROUNDED_ANSWER"),
    (NS(content="", tool_calls=[]), "EMPTY_ANSWER"), (NS(content="普通字符串", tool_calls=[]), "AGENT_PROTOCOL_ERROR"),
    (RuntimeError("sk-private-key"), "AGENT_MODEL_FAILED")])
def test_invalid_answers_and_model_faults_are_distinct(config, output, code):
    agent, _, _, _ = service([output], [])
    with pytest.raises(ChatServiceError) as error:
        agent.answer("问题")
    assert error.value.code == code and "private" not in str(error.value)


def test_invented_citation_rejected(config):
    agent, _, _, _ = service([tool("查询"), final("编造引用。[2]")], [evidence("c1")])
    with pytest.raises(ChatServiceError) as error:
        agent.answer("问题")
    assert error.value.code == "INVALID_CITATIONS"


def test_numeric_code_is_not_misinterpreted_as_a_reference(config):
    agent, _, _, _ = service([tool("查询"), final("代码使用 `items[0]`，参考资料如下。[1]\n```python\nitems[99]\n```")], [evidence("c1")])
    assert agent.answer("问题")[1][0]['index'] == 1


def test_qwen_native_settings_and_client_no_retries(config, monkeypatch):
    settings, _ = config
    settings = replace(settings, llm=replace(settings.llm, provider="qwen", base_url="https://unit.example/v1"))
    factory = Mock(return_value=NS())
    monkeypatch.setattr("openai.OpenAI", factory)
    module.make_client(settings)
    kwargs = factory.call_args.kwargs
    assert kwargs["timeout"] == 60 and kwargs["max_retries"] == 0
    assert kwargs["base_url"] == "https://unit.example/v1"
    monkeypatch.setattr(module, "load_settings", lambda: settings)
    agent, client, _, _ = service([final("请指定主题？", "clarify")], [])
    agent.answer("问题")
    assert client.calls[0]["extra_body"] == {"enable_thinking": False}


def test_missing_qwen_key_never_uses_another_providers_credentials(config, monkeypatch):
    settings, _ = config
    settings = replace(settings, llm=replace(settings.llm, provider="qwen", api_key=None))
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated-provider-key")
    factory = Mock()
    monkeypatch.setattr("openai.OpenAI", factory)
    with pytest.raises(ChatServiceError) as error:
        module.make_client(settings)
    assert error.value.code == "MODEL_CONFIG_MISSING"
    factory.assert_not_called()
    from src.libs.llm.qwen_llm import QwenLLM
    with pytest.raises(ValueError):
        QwenLLM(settings)


def test_qwen_provider_can_be_created_by_the_existing_rag_factory(config, monkeypatch):
    from src.libs.llm import LLMFactory
    settings, _ = config
    settings = replace(settings, llm=replace(settings.llm, provider="qwen", api_key=None, base_url=None))
    monkeypatch.setenv("DASHSCOPE_API_KEY", "unit-qwen-key")
    model = LLMFactory.create(settings)
    assert model.api_key == "unit-qwen-key"
    assert model.base_url == "https://dashscope.aliyuncs.com/compatible-mode/v1"
