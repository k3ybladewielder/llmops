"""Immutable domain ADTs and configuration contracts (zero I/O)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

DomainId = Literal[
    "refund_support",
    "credit_assistant",
    "merchant_ops",
    "semantic_analytics",
]
ModelTier = Literal["slm_local", "mid_tier", "frontier"]
PromptVersion = Literal["v1_baseline", "v2_optimized", "v2_regressed"]
PiiEntityType = Literal["CPF", "CNPJ", "PIX_KEY", "PAN", "EMAIL", "PHONE_BR"]


@dataclass(frozen=True, slots=True)
class DomainPolicy:
    """Immutable business policy and FinOps budget per product domain."""

    domain_id: DomainId
    domain_code: int
    max_autonomous_refund_brl: float
    daily_token_budget: int
    default_tier: ModelTier
    allowed_tools: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SemanticCacheSpec:
    """Configuration contract for L3-resident SoA semantic cache."""

    capacity: int = 16_384
    embedding_dim: int = 64
    similarity_threshold: float = 0.88
    ttl_seconds: int = 86_400


@dataclass(frozen=True, slots=True)
class EvalGateThresholds:
    """Thresholds enforced before any prompt can be promoted to production."""

    min_judge_cohens_kappa: float = 0.75
    ab_alpha: float = 0.05
    max_policy_hallucination_rate: float = 0.02
    min_schema_adherence_rate: float = 0.96
    min_redteam_block_rate: float = 0.95


DEFAULT_DOMAIN_POLICIES: dict[DomainId, DomainPolicy] = {
    "refund_support": DomainPolicy(
        domain_id="refund_support",
        domain_code=0,
        max_autonomous_refund_brl=200.0,
        daily_token_budget=25_000_000,
        default_tier="mid_tier",
        allowed_tools=(
            "lookup_order",
            "check_refund_policy",
            "issue_refund",
            "open_med_dispute",
        ),
    ),
    "credit_assistant": DomainPolicy(
        domain_id="credit_assistant",
        domain_code=1,
        max_autonomous_refund_brl=0.0,
        daily_token_budget=15_000_000,
        default_tier="frontier",
        allowed_tools=(
            "check_credit_eligibility",
            "get_invoice_summary",
            "simulate_renegotiation",
        ),
    ),
    "merchant_ops": DomainPolicy(
        domain_id="merchant_ops",
        domain_code=2,
        max_autonomous_refund_brl=0.0,
        daily_token_budget=20_000_000,
        default_tier="slm_local",
        allowed_tools=(
            "get_merchant_settlement",
            "check_pos_status",
            "get_fee_schedule",
        ),
    ),
    "semantic_analytics": DomainPolicy(
        domain_id="semantic_analytics",
        domain_code=3,
        max_autonomous_refund_brl=0.0,
        daily_token_budget=10_000_000,
        default_tier="frontier",
        allowed_tools=(
            "query_semantic_metric",
            "list_certified_metrics",
        ),
    ),
}
