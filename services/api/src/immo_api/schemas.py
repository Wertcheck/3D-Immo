"""Gemeinsame Ein- und Ausgabeformen (camelCase nach aussen)."""

from __future__ import annotations

from typing import Annotated, Generic, TypeVar
from uuid import UUID

from fastapi import Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class Schema(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True, extra="forbid")


def _printable(value: str) -> str:
    if not value.strip() or not value.isprintable():
        raise ValueError("Name ist leer oder enthält Steuerzeichen")
    return value


Name = Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_printable)]


class NameIn(Schema):
    name: Name


Limit = Annotated[int, Query(ge=1, le=100)]

T = TypeVar("T")


class Page(Schema, Generic[T]):
    items: list[T]
    next_cursor: str | None = None


def page(rows: list[T], limit: int, key: str) -> Page[T]:
    """`rows` enthält bis zu limit+1 Einträge; der Cursor ist der letzte gelieferte Schlüssel."""
    more = len(rows) > limit
    rows = rows[:limit]
    cursor = str(getattr(rows[-1], key)) if more else None
    return Page[T](items=rows, next_cursor=cursor)


NIL = UUID(int=0)

#: Element-ID des Building Models
ElementId = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_.:-]+$")]
#: Für ausgelieferte Dateien
FILE_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": "default-src 'none'; sandbox"}
