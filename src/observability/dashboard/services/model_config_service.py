"""Local model/provider configuration used by the dashboard editor."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import yaml

from src.core.settings import DEFAULT_SETTINGS_PATH, REPO_ROOT, load_settings


PROVIDER_ENV_KEYS = {
    "openai": "OPENAI_API_KEY",
    "azure": "AZURE_OPENAI_API_KEY",
    "deepseek": "DEEPSEEK_API_KEY",
    "qwen": "DASHSCOPE_API_KEY",
}


def get_provider_options(component: str) -> list[str]:
    """Return providers that are registered and constructible by the backend."""
    if component == "llm":
        from src.libs.llm import LLMFactory

        providers = LLMFactory.list_providers()
        return [name for name in providers if name in {"openai", "qwen", "deepseek"}] if os.environ.get("RAG_PUBLIC_WORKER") == "1" else providers
    if component == "embedding":
        from src.libs.embedding import EmbeddingFactory

        providers = EmbeddingFactory.list_providers()
        return [name for name in providers if name in {"openai", "qwen"}] if os.environ.get("RAG_PUBLIC_WORKER") == "1" else providers
    if component == "vector_store":
        from src.libs.vector_store import VectorStoreFactory

        return VectorStoreFactory.list_providers()
    raise ValueError(f"Unsupported configurable component: {component}")


def api_key_env_name(provider: str) -> str | None:
    return PROVIDER_ENV_KEYS.get(provider.lower())


def api_key_is_configured(provider: str) -> bool:
    """Report only whether a provider key exists; never return the secret."""
    env_name = api_key_env_name(provider)
    if not env_name:
        return False
    if os.environ.get("RAG_PUBLIC_WORKER") == "1":
        from src.core.user_secrets import read_keys
        return bool(read_keys(REPO_ROOT).get(env_name))
    if os.environ.get(env_name):
        return True

    env_path = REPO_ROOT / ".env.local"
    if not env_path.is_file():
        return False
    prefix = f"{env_name}="
    return any(
        line.strip().startswith(prefix) and bool(line.partition("=")[2].strip())
        for line in env_path.read_text(encoding="utf-8").splitlines()
    )


def save_provider_api_key(provider: str, api_key: str) -> bool:
    """Store a provider key in the ignored local env file and process env."""
    env_name = api_key_env_name(provider)
    value = api_key.strip()
    if not value:
        return False
    if not env_name:
        raise ValueError("此服务商不需要 API Key。")
    if "\n" in value or "\r" in value:
        raise ValueError("API Key 不能包含换行符。")
    if os.environ.get("RAG_PUBLIC_WORKER") == "1":
        from src.core.user_secrets import save_key
        save_key(REPO_ROOT, env_name, value)
        os.environ[env_name] = value
        return True

    env_path = REPO_ROOT / ".env.local"
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    replacement = f"{env_name}={value}"
    found = False
    updated: list[str] = []
    for line in lines:
        candidate = line.strip()
        if candidate.startswith(f"{env_name}="):
            if not found:
                updated.append(replacement)
                found = True
            continue
        updated.append(line)
    if not found:
        updated.append(replacement)

    env_path.parent.mkdir(parents=True, exist_ok=True)
    temporary = env_path.with_name(f"{env_path.name}.tmp")
    temporary.write_text("\n".join(updated).rstrip() + "\n", encoding="utf-8")
    os.replace(temporary, env_path)
    os.environ[env_name] = value
    return True


def save_component_settings(component: str, values: dict[str, Any]) -> None:
    """Persist supported provider settings while preserving YAML comments."""
    allowed_fields = {
        "llm": {
            "provider", "model", "base_url", "api_version", "azure_endpoint",
            "deployment_name", "temperature", "max_tokens",
        },
        "embedding": {
            "provider", "model", "base_url", "dimensions", "api_version",
            "azure_endpoint", "deployment_name",
        },
        "vector_store": {"provider", "persist_directory", "collection_name"},
    }
    if component not in allowed_fields:
        raise ValueError(f"Unsupported configurable component: {component}")
    if not values or any(key not in allowed_fields[component] for key in values):
        raise ValueError("配置字段无效。")

    path = DEFAULT_SETTINGS_PATH
    original = path.read_text(encoding="utf-8")
    sections = {component: values}

    # The LLM-based reranker uses the active main LLM instance. Keep its
    # displayed model in sync when the user switches the main model.
    if component == "llm" and "model" in values:
        data = yaml.safe_load(original) or {}
        rerank = data.get("rerank", {})
        if rerank.get("enabled") and rerank.get("provider") == "llm":
            sections["rerank"] = {"model": values["model"]}

    updated = _patch_yaml_sections(original, sections)
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(updated, encoding="utf-8")
    try:
        load_settings(temporary)
        os.replace(temporary, path)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise


def _yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def _patch_yaml_sections(text: str, sections: dict[str, dict[str, Any]]) -> str:
    lines = text.splitlines()
    for section, updates in sections.items():
        section_match = next(
            (i for i, line in enumerate(lines) if re.match(rf"^{re.escape(section)}\s*:", line)),
            None,
        )
        if section_match is None:
            raise ValueError(f"settings.yaml 中缺少 {section} 配置段。")

        section_end = len(lines)
        for i in range(section_match + 1, len(lines)):
            if (
                re.match(r"^[A-Za-z_][A-Za-z0-9_-]*\s*:", lines[i])
                or re.match(r"^#\s*={3,}", lines[i])
            ):
                section_end = i
                break

        for key, value in updates.items():
            key_pattern = re.compile(rf"^(\s+){re.escape(key)}\s*:")
            existing_index = next(
                (i for i in range(section_match + 1, section_end) if key_pattern.match(lines[i])),
                None,
            )
            if existing_index is None:
                lines.insert(section_end, f"  {key}: {_yaml_scalar(value)}")
                section_end += 1
                continue

            old_line = lines[existing_index]
            match = key_pattern.match(old_line)
            assert match is not None
            comment_match = re.search(r"\s+#.*$", old_line)
            comment = comment_match.group(0) if comment_match else ""
            lines[existing_index] = f"{match.group(1)}{key}: {_yaml_scalar(value)}{comment}"

    return "\n".join(lines) + "\n"
