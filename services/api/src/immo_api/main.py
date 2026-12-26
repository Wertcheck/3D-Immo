"""Start: `uvicorn --factory immo_api.main:create`."""

from __future__ import annotations

import logging
import os
import sys

from fastapi import FastAPI

from .app import create_app
from .config import from_env


def _without_query(record: logging.LogRecord) -> bool:
    """Zugriffslog ohne Query: dort stehen die Signaturen der Upload-Adressen."""
    if isinstance(record.args, tuple):
        record.args = tuple(a.partition("?")[0] if isinstance(a, str) else a for a in record.args)
    return True


def _refuse_open_proxy(arguments: list[str]) -> None:
    """Mit `*` könnte jeder seine Absenderadresse fälschen und Ratenlimits umgehen (README, Proxy)."""
    trusted = ",".join(os.environ.get(name, "") for name in ("FORWARDED_ALLOW_IPS", "UVICORN_FORWARDED_ALLOW_IPS"))
    for index, argument in enumerate(arguments):
        name, _, value = argument.partition("=")
        if name == "--forwarded-allow-ips":
            trusted += "," + (value or "".join(arguments[index + 1:index + 2]))
    if any(entry.strip() == "*" or entry.strip().endswith("/0") for entry in trusted.split(",")):
        raise RuntimeError("--forwarded-allow-ips: nur die konkreten Adressen des Proxys")


def create() -> FastAPI:
    _refuse_open_proxy(sys.argv)
    logging.getLogger("uvicorn.access").addFilter(_without_query)
    return create_app(from_env())
