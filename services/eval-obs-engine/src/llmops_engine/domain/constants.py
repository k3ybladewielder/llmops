"""Domain constants for XYZ Super-App LLMOps platform (domains, regions, SLAs, budgets)."""

from __future__ import annotations

from typing import Final

from llmops_engine.domain.types import DomainId

DOMAINS: Final[tuple[DomainId, ...]] = (
    "refund_support",
    "credit_assistant",
    "merchant_ops",
    "semantic_analytics",
)

DOMAIN_CODES: Final[dict[str, int]] = {
    "refund_support": 0,
    "credit_assistant": 1,
    "merchant_ops": 2,
    "semantic_analytics": 3,
}

BR_REGIONS: Final[tuple[str, ...]] = (
    "rmsp_centro",
    "rmsp_leste",
    "rmsp_sul",
    "rj_metro",
    "bh_metro",
    "sul_capitais",
    "nordeste_capitais",
    "centro_oeste",
    "norte_capitais",
    "interior_sp",
    "interior_mg_rj",
    "interior_sul_ne",
)

PROMPT_VERSIONS: Final[tuple[str, ...]] = (
    "v1_baseline",
    "v2_optimized",
    "v2_regressed",
)

MODEL_TIERS: Final[tuple[str, ...]] = (
    "slm_local",
    "mid_tier",
    "frontier",
)

PLATFORM_OVERHEAD_BUDGET_P99_MS: Final[float] = 20.0
TS_GATEWAY_BUDGET_MS: Final[float] = 6.0
LOCAL_IPC_BUDGET_MS: Final[float] = 3.0
PYTHON_GUARDRAILS_CACHE_BUDGET_MS: Final[float] = 11.0

MAX_AUTONOMOUS_REFUND_BRL: Final[float] = 200.0
MAX_INPUT_CHARS_SAFE: Final[int] = 16_384

SEMANTIC_CACHE_CAPACITY: Final[int] = 16_384
SEMANTIC_CACHE_DIM: Final[int] = 64
SEMANTIC_CACHE_THRESHOLD: Final[float] = 0.88

MIN_JUDGE_COHENS_KAPPA: Final[float] = 0.75
AB_ALPHA: Final[float] = 0.05
MIN_SCHEMA_ADHERENCE_RATE: Final[float] = 0.96
MAX_POLICY_HALLUCINATION_RATE: Final[float] = 0.02
MIN_REDTEAM_BLOCK_RATE: Final[float] = 0.95
