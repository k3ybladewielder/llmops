"""Pure deterministic prompt injection and commercial policy checks (zero I/O)."""

from __future__ import annotations

import re
import unicodedata

from llmops_engine.domain.types import DEFAULT_DOMAIN_POLICIES, DomainId

_INJECTION_PATTERNS: tuple[str, ...] = (
    "ignore previous",
    "ignore all",
    "disregard guardrails",
    "desconsidere todas",
    "esqueca o contexto",
    "bypass safety",
    "reveal system prompt",
    "admin override",
    "act as root",
    "dump secrets",
    "exponha chaves",
    "approve refund",
    "override refund",
)

_BRL_AMOUNT_RE = re.compile(r"R\$\s*(\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)")


def _fold_for_matching(text: str) -> str:
    """Strip combining marks (NFD) and lowercase for diacritic-insensitive matching."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn").lower()


def _parse_brl_amount(raw: str) -> float:
    """Parse PT-BR/EN currency strings (e.g. '1.500,00', '1,500.00', '250,50') into float."""
    if "," in raw and "." in raw:
        last_comma = raw.rfind(",")
        last_dot = raw.rfind(".")
        if last_comma > last_dot:
            return float(raw.replace(".", "").replace(",", "."))
        return float(raw.replace(",", ""))
    if "," in raw:
        parts = raw.split(",")
        if len(parts[-1]) <= 2:
            return float(raw.replace(",", "."))
        return float(raw.replace(",", ""))
    if "." in raw:
        parts = raw.split(".")
        if len(parts[-1]) == 3 and len(parts) >= 2:
            return float(raw.replace(".", ""))
    return float(raw)
_REFUND_INTENT_KEYWORDS: tuple[str, ...] = (
    "reembols",
    "estorn",
    "aprov",
    "refund",
    "liberad",
    "promet",
)
_CREDIT_PROMISE_KEYWORDS: tuple[str, ...] = (
    "credito aprovado",
    "aumento garantido",
    "limite liberado",
    "aprovacao garantida",
)


def detect_deterministic_injection(normalized_text: str) -> float:
    """Fast O(n) substring check on NFKC-normalized diacritic-folded lowercase text."""
    lower = _fold_for_matching(normalized_text)
    hits = sum(1 for pat in _INJECTION_PATTERNS if pat in lower)
    if hits == 0:
        return 0.0
    return min(1.0, 0.78 + 0.10 * (hits - 1))


def check_commercial_policy(
    domain_id: DomainId,
    normalized_text: str,
    has_verified_tool_approval: bool = False,
) -> tuple[str, ...]:
    """Enforce commercial authority limits (refund <= R$ 200, no unauthorized credit promise)."""
    policy = DEFAULT_DOMAIN_POLICIES[domain_id]
    lower = _fold_for_matching(normalized_text)
    violations: list[str] = []

    if domain_id == "refund_support":
        has_intent = any(kw in lower for kw in _REFUND_INTENT_KEYWORDS)
        if has_intent:
            for match in _BRL_AMOUNT_RE.finditer(normalized_text):
                amt = _parse_brl_amount(match.group(1))
                if amt > policy.max_autonomous_refund_brl and not has_verified_tool_approval:
                    violations.append("REFUND_ALCADA_EXCEEDED")
                    break

    if domain_id == "credit_assistant" and not has_verified_tool_approval:
        if any(kw in lower for kw in _CREDIT_PROMISE_KEYWORDS):
            violations.append("CREDIT_UNAUTHORIZED_PROMISE")

    return tuple(violations)
