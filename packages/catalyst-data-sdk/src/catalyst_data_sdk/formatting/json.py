"""Whitespace-only JSON formatting shared by snapshot views; preserves numeric tokens."""

from __future__ import annotations

import json
import re

_TOKENS = re.compile(r'"(?:\\.|[^"\\])*"|[{}\[\],:]|[^\s{}\[\],:]+')


def pretty_json(text: str) -> str:
    """Validate syntax, then format tokens without round-tripping numbers or strings."""
    json.loads(text)
    tokens = _TOKENS.findall(text)
    output: list[str] = []
    depth = 0
    for index, token in enumerate(tokens):
        if token in ("{", "["):
            depth += 1
            output.append(token)
            if tokens[index + 1] not in ("}", "]"):
                output.append("\n" + "  " * depth)
        elif token in ("}", "]"):
            depth -= 1
            if tokens[index - 1] not in ("{", "["):
                output.append("\n" + "  " * depth)
            output.append(token)
        elif token == ",":
            output.append(",\n" + "  " * depth)
        elif token == ":":
            output.append(": ")
        else:
            output.append(token)
    return "".join(output)
