"""Encrypted provider credentials for isolated public-user worker processes."""
from cryptography.fernet import Fernet
import json
import os
from pathlib import Path

KEY_NAMES = {"OPENAI_API_KEY", "AZURE_OPENAI_API_KEY", "DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY"}


def _cipher(root: Path):
    directory = root / "data/secrets"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "provider.key"
    if not path.exists():
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "wb") as handle:
                handle.write(Fernet.generate_key())
    return Fernet(path.read_bytes())


def read_keys(root: Path):
    path = root / "data/secrets/providers.enc"
    if not path.exists():
        return {}
    value = json.loads(_cipher(root).decrypt(path.read_bytes()))
    return {key: val for key, val in value.items() if key in KEY_NAMES and isinstance(val, str)}


def save_key(root: Path, name: str, value: str):
    if name not in KEY_NAMES:
        raise ValueError("Unsupported provider")
    keys = read_keys(root)
    keys[name] = value
    path = root / "data/secrets/providers.enc"
    temporary = path.with_suffix(".tmp")
    fd = os.open(temporary, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(_cipher(root).encrypt(json.dumps(keys).encode()))
    os.replace(temporary, path)


def refresh_keys(root: Path):
    keys = read_keys(root)
    for name in KEY_NAMES:
        if name in keys:
            os.environ[name] = keys[name]
        else:
            os.environ.pop(name, None)
