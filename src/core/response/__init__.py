"""
Response Module.

This package contains response building components:
- Response builder
- Citation generator
- Multimodal assembler
"""

from src.core.response.citation_generator import Citation, CitationGenerator
from importlib import import_module


def __getattr__(name: str):
    """Keep protocol-specific formatters out of the ordinary HTTP import path."""
    modules = {
        "ImageContent": "multimodal_assembler", "ImageReference": "multimodal_assembler",
        "MultimodalAssembler": "multimodal_assembler", "MCPToolResponse": "response_builder",
        "ResponseBuilder": "response_builder",
    }
    if name not in modules:
        raise AttributeError(name)
    value = getattr(import_module(f"{__name__}.{modules[name]}"), name)
    globals()[name] = value
    return value

__all__ = [
    "Citation",
    "CitationGenerator",
    "ImageContent",
    "ImageReference",
    "MCPToolResponse",
    "MultimodalAssembler",
    "ResponseBuilder",
]
