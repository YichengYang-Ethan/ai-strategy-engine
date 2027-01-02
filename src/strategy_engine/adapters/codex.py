"""The Codex CLI as a language model. Read only, in an empty folder.

It uses its own sign-in, or CODEX_API_KEY on a server. This code never sees either.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from ..ports import SourceUnavailable


class CodexCli:
    def __init__(self, timeout: int = 180, effort: str = "low"):
        self._timeout, self._effort = timeout, effort

    def complete(self, prompt: str, schema: Mapping[str, Any]) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            schema_file, reply = Path(tmp, "schema.json"), Path(tmp, "reply.json")
            schema_file.write_text(json.dumps(strict_schema(schema)))
            cmd = ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "-s", "read-only", "-C", tmp]
            cmd += ["-c", f'model_reasoning_effort="{self._effort}"']
            cmd += ["--output-schema", str(schema_file), "-o", str(reply), "-"]
            try:
                r = subprocess.run(
                    cmd,
                    input=prompt,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=self._timeout,
                    env={
                        k: v for k, v in os.environ.items() if not k.startswith("SE_")
                    },  # our password is not its business
                )
            except FileNotFoundError as e:
                raise SourceUnavailable("the codex command is not installed") from e
            except subprocess.TimeoutExpired as e:
                raise SourceUnavailable(f"the model did not answer within {self._timeout}s") from e
            if r.returncode or not reply.exists():
                raise SourceUnavailable(f"codex failed: {(r.stderr or r.stdout).strip()[-400:]}")
            return reply.read_text()


def strict_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Structured output wants every property required, nothing extra, and no defaults."""

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(v) for v in node]
        if not isinstance(node, dict):
            return node
        out = {k: walk(v) for k, v in node.items() if k != "default"}
        if out.get("type") == "object" and "properties" in out:
            out |= {"required": list(out["properties"]), "additionalProperties": False}
        return out

    result: dict[str, Any] = walk(dict(schema))
    return result
