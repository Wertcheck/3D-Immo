"""Start: `uvicorn --factory immo_api.main:create`."""

from __future__ import annotations

from fastapi import FastAPI

from .app import create_app
from .config import from_env


def create() -> FastAPI:
    return create_app(from_env())
