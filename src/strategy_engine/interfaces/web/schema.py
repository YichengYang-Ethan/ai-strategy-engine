"""Prints the API description that the TypeScript types are generated from."""

from __future__ import annotations

import json
from pathlib import Path

from ..bootstrap import build_board, build_service
from ..config import Config
from .app import create_app


def schema() -> str:
    config = Config(Path())
    app = create_app(config, lambda: build_service(config), build_board(config), Path("no-page"))
    return json.dumps(app.openapi(), indent=1)


if __name__ == "__main__":
    print(schema())
