"""Safe display classification; original snapshot bytes are never rewritten.

Moved out of the viewer. Content classification is a capture primitive, not a
rendering detail: hosts call ``response_format`` to pick a Content-Type when
serving raw bytes, and the benchmarking harness needs the same dispatch to
decide how to compare a response.
"""

from __future__ import annotations

import json
from html.parser import HTMLParser
from typing import Any
from xml.etree import ElementTree as ET


def response_format(content: bytes, metadata: dict[str, Any]) -> str:
    declared = str(metadata.get("envelope", {}).get("media_type", metadata.get("media_type", ""))).split(";")[0].lower()
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    return declared or "application/octet-stream"


def readable_response(content: bytes, metadata: dict[str, Any]) -> tuple[str, bool]:
    """Return a safe text preview and whether the original is binary."""
    if response_format(content, metadata) == "application/pdf":
        return (
            "PDF document. Open the original PDF to review its pages. Binary PDF streams are not readable text.",
            True,
        )
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return (
            "Binary or non-UTF-8 document. Download the original bytes; no lossy text preview is shown.",
            True,
        )
    if any(ord(c) < 32 and c not in "\n\r\t" for c in text):
        return "Binary document. Download the original bytes to inspect it.", True
    return text, False


class _DocumentText(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "noscript"):
            self.hidden += 1
        if not self.hidden and tag in ("p", "div", "br", "li", "h1", "h2", "h3", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "noscript"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(data)


def formatted_response(content: bytes, metadata: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """Derived display only. Raw bytes and their digest remain authoritative."""
    text, binary = readable_response(content, metadata)
    mime = response_format(content, metadata)
    stats = {"Format": mime, "Original size": f"{len(content):,} bytes"}
    if binary:
        stats["Preview"] = "Binary document"
        return text, stats
    if mime == "application/octet-stream":
        stats["Preview format"] = "UTF-8 text (inferred; media type not supplied)"
    stats["Characters"] = f"{len(text):,}"
    stats["Lines"] = f"{len(text.splitlines()):,}"
    try:
        value = json.loads(text)
    except (ValueError, RecursionError):
        value = None
    else:
        stats["Shape"] = (
            ("Object · " + str(len(value)) + " fields")
            if isinstance(value, dict)
            else ("Array · " + str(len(value)) + " items")
            if isinstance(value, list)
            else type(value).__name__
        )
        from catalyst_data_sdk.formatting.json import pretty_json

        return pretty_json(text), stats
    if "html" in mime:
        parser = _DocumentText()
        parser.feed(text)
        lines = [" ".join(line.split()) for line in "".join(parser.parts).splitlines()]
        text = "\n".join(line for line in lines if line)
        stats["Preview"] = "Extracted text · scripts and styles omitted"
        stats["Readable characters"] = f"{len(text):,}"
    elif "xml" in mime:
        try:
            if "<!ENTITY" in text.upper() or "<!DOCTYPE" in text.upper():
                raise ValueError("DTD is not previewed")
            root = ET.fromstring(text)
            stats["Shape"] = f"{root.tag} · {sum(1 for _ in root.iter()):,} elements"
            ET.indent(root)
            text = ET.tostring(root, encoding="unicode")
            stats["Preview"] = "Formatted XML"
        except (ValueError, ET.ParseError):
            stats["Preview"] = "Unparsed XML · invalid or unsupported DTD"
    else:
        stats["Preview"] = "Plain text"
    return text, stats
