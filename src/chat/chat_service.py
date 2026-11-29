"""Grounded answer generation over the configured RAG pipeline."""

from __future__ import annotations

from typing import Any

from src.core.settings import load_settings
from src.libs.llm import LLMFactory, Message
from src.core.query_engine.retrieval_service import RetrievalConfig, RetrievalService


class ChatServiceError(RuntimeError):
    """Safe, user-readable error from a knowledge-base chat request."""

    def __init__(self, message: str, code: str = "GENERATION_FAILED") -> None:
        super().__init__(message)
        self.code = code


class ChatService:
    """Retrieve evidence, then generate an answer using the active LLM."""

    SYSTEM_PROMPT = """你是一个严谨的中文知识库问答助手。
请只依据提供的知识库检索内容回答，不要补充检索内容之外的事实。
如果材料不足，请明确说“当前知识库中没有足够依据回答这个问题”。
陈述重要事实时使用 [1]、[2] 这样的编号引用，编号必须对应材料中的来源。
回答简洁、清楚，必要时用列表说明。"""

    def answer(
        self,
        question: str,
        history: list[dict[str, Any]] | None = None,
        collection: str | None = None,
        deep_thinking: bool = False,
        system_prompt: str | None = None,
        request_id: str | None = None,
        conversation_id: str | None = None,
    ) -> tuple[str, list[dict[str, Any]]]:
        """Return an answer and its structured source citations."""
        settings = load_settings()
        active_collection = collection or settings.vector_store.collection_name
        active_system_prompt = system_prompt.strip() if system_prompt and system_prompt.strip() else self.SYSTEM_PROMPT
        if deep_thinking:
            active_system_prompt += (
                "\n回答前请仔细核对检索证据之间的关系；不要输出隐含推理过程，只给有依据的结论。"
            )
        result_limit = settings.rerank.top_k if settings.rerank.enabled else settings.retrieval.fusion_top_k
        retrieval_service = RetrievalService(
            settings=settings,
            config=RetrievalConfig(
                default_top_k=result_limit,
                max_top_k=20,
                default_collection=active_collection,
                enable_rerank=settings.rerank.enabled,
            ),
        )

        prior_questions = [
            item["content"] for item in (history or [])
            if item.get("role") == "user" and item.get("content")
        ][-2:]
        retrieval_query = question
        if prior_questions:
            retrieval_query = (
                "此前的问题：" + "；".join(prior_questions) + "。当前问题：" + question
            )

        try:
            retrieval = retrieval_service.retrieve(
                query=retrieval_query, top_k=result_limit, collection=active_collection,
                source="web" if request_id else "chat", request_id=request_id,
                conversation_id=conversation_id,
            )
        except Exception as exc:
            raise ChatServiceError(
                "知识库检索暂时不可用，请检查后台服务后重试。", "RETRIEVAL_FAILED"
            ) from exc

        if retrieval.is_empty or not retrieval.citations:
            return "当前知识库中没有检索到相关资料，因此我无法基于现有文档可靠回答。", []

        citations = [citation.to_dict() for citation in retrieval.citations]
        messages = [Message(role="system", content=active_system_prompt)]
        for item in (history or [])[-8:]:
            if item.get("role") in {"user", "assistant"} and item.get("content"):
                messages.append(Message(role=item["role"], content=item["content"]))
        messages.append(
            Message(
                role="user",
                content=(
                    f"当前问题：{question}\n\n"
                    f"知识库检索材料（仅可引用这些材料）：\n{retrieval.content}"
                ),
            )
        )

        try:
            llm = LLMFactory.create(settings)
            response = llm.chat(
                messages,
                temperature=settings.llm.temperature,
                max_tokens=settings.llm.max_tokens,
            )
        except Exception as exc:
            raise ChatServiceError(
                "模型暂时无法生成回答，请检查当前 LLM 服务商、模型名称和 API Key。"
            ) from exc

        answer = response.content.strip()
        if not answer:
            raise ChatServiceError("模型返回了空回答，请稍后重试。", "EMPTY_ANSWER")
        return answer, citations

