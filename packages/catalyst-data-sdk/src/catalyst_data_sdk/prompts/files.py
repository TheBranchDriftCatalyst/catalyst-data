"""Local manifest-backed provider; paths stay within its root."""

import json
from pathlib import Path

from catalyst_data_sdk.prompts.contracts import PromptTemplate
from catalyst_data_sdk.prompts.registry import PromptRegistry


class FilePromptProvider(PromptRegistry):
    def __init__(self, root: Path):
        root = root.resolve()
        manifest = root / "registry.json"
        if manifest.stat().st_size > 1024 * 1024:
            raise ValueError("Prompt manifest exceeds bound")
        entries = json.loads(manifest.read_text())
        if not isinstance(entries, list) or len(entries) > 200:
            raise ValueError("Invalid prompt manifest")
        templates = []
        for entry in entries:
            item = dict(entry)
            relative = Path(item.pop("path"))
            path = (root / relative).resolve()
            if (
                relative.is_absolute()
                or ".." in relative.parts
                or not path.is_relative_to(root)
                or not path.name.endswith(".prompt.md")
            ):
                raise ValueError("Prompt path escapes registry or has wrong extension")
            if path.stat().st_size > 65536:
                raise ValueError("Prompt exceeds bound")
            item["body"] = path.read_bytes().decode("utf-8")
            templates.append(PromptTemplate.model_validate_json(json.dumps(item)))
        super().__init__(tuple(templates))
