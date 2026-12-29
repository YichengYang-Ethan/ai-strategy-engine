"""Prints the API description that the TypeScript types are generated from."""

from __future__ import annotations

import json
from pathlib import Path

from ..bootstrap import build_service
from ..config import Config
from .app import create_app


def schema() -> str:
    config = Config(Path())
    return json.dumps(create_app(config, lambda: build_service(config), Path("no-page")).openapi(), indent=1)


if __name__ == "__main__":
    print(schema())
