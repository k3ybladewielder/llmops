"""Pure, linear-time Brazilian PII/LGPD detector and redactor with mathematical validation."""

from __future__ import annotations

import re
import unicodedata

from llmops_engine.domain.constants import MAX_INPUT_CHARS_SAFE
from llmops_engine.domain.pii_synthetic import is_valid_cnpj, is_valid_cpf, is_valid_luhn
from llmops_engine.domain.types import PiiEntityType

_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff\u2060]")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_UUID_PIX_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_PHONE_BR_RE = re.compile(
    r"(?:\+55\s?(?:\(?\d{2}\)?\s?)|\(\d{2}\)\s?|\b\d{2}[-\s])9\d{4}[-\s]?\d{4}\b"
)
_DIGIT_TOKEN_RE = re.compile(r"\b\d[\d./\-\s]{9,22}\d\b")


def normalize_safe_text(raw: str, max_chars: int = MAX_INPUT_CHARS_SAFE) -> str:
    """Length-capped Unicode NFKC normalization + Format (Cf) strip (anti-ReDoS)."""
    capped = raw[:max_chars]
    normalized = unicodedata.normalize("NFKC", capped)
    return "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf")


def _classify_numeric_pii(digits: str) -> PiiEntityType | None:
    if len(digits) == 11 and is_valid_cpf(digits):
        return "CPF"
    if len(digits) == 14 and is_valid_cnpj(digits):
        return "CNPJ"
    if 13 <= len(digits) <= 19 and is_valid_luhn(digits):
        return "PAN"
    return None


def redact_pii_br(text: str) -> tuple[str, tuple[PiiEntityType, ...], int]:
    """Redact validated Brazilian PII (CPF, CNPJ, PAN, Pix UUID, Email, Phone) without FPs."""
    found: list[PiiEntityType] = []
    count = 0

    def _sub_fixed(pattern: re.Pattern[str], tag: PiiEntityType, src: str) -> str:
        nonlocal count
        def _repl(_m: re.Match[str]) -> str:
            nonlocal count
            found.append(tag)
            count += 1
            return f"[REDACTED_{tag}]"
        return pattern.sub(_repl, src)

    out = _sub_fixed(_EMAIL_RE, "EMAIL", text)
    out = _sub_fixed(_UUID_PIX_RE, "PIX_KEY", out)
    out = _sub_fixed(_PHONE_BR_RE, "PHONE_BR", out)

    def _num_repl(match: re.Match[str]) -> str:
        nonlocal count
        token = match.group(0)
        digits = "".join(ch for ch in token if ch.isdigit())
        kind = _classify_numeric_pii(digits)
        if kind is None:
            return token
        found.append(kind)
        count += 1
        return f"[REDACTED_{kind}]"

    out = _DIGIT_TOKEN_RE.sub(_num_repl, out)
    unique_types = tuple(dict.fromkeys(found))
    return out, unique_types, count
