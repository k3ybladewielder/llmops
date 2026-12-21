"""Explicit Result[T, E] and typed domain errors for Theorem-Oriented Programming."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")
E = TypeVar("E")


@dataclass(frozen=True, slots=True)
class Ok(Generic[T]):
    """Successful computation result."""

    value: T


@dataclass(frozen=True, slots=True)
class Err(Generic[E]):
    """Failed computation result with explicit typed error."""

    error: E


Result = Ok[T] | Err[E]


@dataclass(frozen=True, slots=True)
class SchemaValidationError:
    """Raised when a DataFrame/LazyFrame violates its explicit schema contract."""

    layer: str
    missing_columns: tuple[str, ...]
    type_mismatches: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class IOErrorInfo:
    """Explicit I/O boundary failure."""

    path: str
    reason: str


@dataclass(frozen=True, slots=True)
class PolicyConfigError:
    """Raised when a domain policy or threshold configuration is invalid."""

    field: str
    reason: str
