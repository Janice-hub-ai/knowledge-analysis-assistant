"""Qwen Vision provider using Alibaba Cloud Model Studio's OpenAI API."""

from __future__ import annotations

import os
from typing import Any, Optional

from src.libs.llm.openai_vision_llm import OpenAIVisionLLM


class QwenVisionLLM(OpenAIVisionLLM):
    """DashScope Qwen-VL through its OpenAI-compatible endpoint."""

    DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"

    def __init__(
        self,
        settings: Any,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        **kwargs: Any,
    ) -> None:
        vision_settings = getattr(settings, "vision_llm", None)
        resolved_key = (
            api_key
            or os.environ.get("DASHSCOPE_API_KEY")
            or (getattr(vision_settings, "api_key", None) if vision_settings else None)
        )
        resolved_base = (
            base_url
            or (getattr(vision_settings, "base_url", None) if vision_settings else None)
            or self.DEFAULT_BASE_URL
        )
        super().__init__(
            settings,
            api_key=resolved_key,
            base_url=resolved_base,
            **kwargs,
        )

