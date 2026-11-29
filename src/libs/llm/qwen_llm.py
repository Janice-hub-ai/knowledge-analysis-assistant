"""Qwen text chat over Model Studio's OpenAI-compatible API."""
import os

from src.libs.llm.openai_llm import OpenAILLM


class QwenLLM(OpenAILLM):
    def __init__(self, settings, api_key=None, base_url=None, **kwargs):
        key = api_key or settings.llm.api_key or os.environ.get("DASHSCOPE_API_KEY")
        if not key:
            raise ValueError("Qwen requires a configured DASHSCOPE_API_KEY")
        super().__init__(settings, api_key=key,
            base_url=base_url or settings.llm.base_url or "https://dashscope.aliyuncs.com/compatible-mode/v1", **kwargs)
