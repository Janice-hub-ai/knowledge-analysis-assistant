"""Qwen text embedding provider using Alibaba Cloud Model Studio's OpenAI API."""

from __future__ import annotations

import os
from typing import Any, Optional

from src.libs.embedding.openai_embedding import OpenAIEmbedding


class QwenEmbedding(OpenAIEmbedding):
    """DashScope text embeddings through its OpenAI-compatible endpoint."""

    DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"

    def __init__(
        self,
        settings: Any,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        resolved_key = (
            api_key
            or os.environ.get("DASHSCOPE_API_KEY")
            or getattr(settings.embedding, "api_key", None)
        )
        resolved_base = (
            base_url
            or getattr(settings.embedding, "base_url", None)
            or self.DEFAULT_BASE_URL
        )
        super().__init__(settings, api_key=resolved_key, base_url=resolved_base, **kwargs)

