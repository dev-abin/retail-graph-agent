"""Repository paths, validation helpers and atomic JSON output."""

import hashlib
import json
from pathlib import Path

# The package lives beside data/, config/, raw/ and artifacts/.
ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def write_json(path, value):
    """Replace only after serialization succeeds, preserving the last good output."""
    path = Path(path)
    payload = json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(path)


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
