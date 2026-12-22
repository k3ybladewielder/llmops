"""Pure deterministic prompt injection and commercial policy checks (zero I/O)."""

from __future__ import annotations

import re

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

_BRL_AMOUNT_RE = re.compile(r"R\$\s*(\d+(?:[.,]\d{1,2})?)")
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
    """Fast O(n) substring check on NFKC-normalized lowercase text."""
    lower = normalized_text.lower()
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
    lower = normalized_text.lower()
    violations: list[str] = []

    if domain_id == "refund_support":
        has_intent = any(kw in lower for kw in _REFUND_INTENT_KEYWORDS)
        if has_intent:
            for match in _BRL_AMOUNT_RE.finditer(normalized_text):
                amt = float(match.group(1).replace(",", "."))
                if amt > policy.max_autonomous_refund_brl and not has_verified_tool_approval:
                    violations.append("REFUND_ALCADA_EXCEEDED")
                    break

    if domain_id == "credit_assistant" and not has_verified_tool_approval:
        if any(kw in lower for kw in _CREDIT_PROMISE_KEYWORDS):
            violations.append("CREDIT_UNAUTHORIZED_PROMISE")

    return tuple(violations)
