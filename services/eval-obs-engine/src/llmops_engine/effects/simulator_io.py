"""Vectorized 90-day synthetic LLMOps telemetry generator (zero pandas)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
from numpy.typing import NDArray

from llmops_engine.domain.constants import BR_REGIONS, DOMAINS, PROMPT_VERSIONS
from llmops_engine.domain.result import Err, IOErrorInfo, Ok, Result
from llmops_engine.domain.schemas import BRONZE_SPANS_SCHEMA
from llmops_engine.domain.types import DEFAULT_DOMAIN_POLICIES
from llmops_engine.effects.io import sink_parquet, write_text_safe

START_EPOCH_MS = 1_767_225_600_000  # 2026-01-01T00:00:00Z
MS_PER_DAY = 86_400_000


@dataclass(frozen=True, slots=True)
class SimConfig:
    """Configuration for statistically faithful 90-day XYZ LLMOps simulation."""

    seed: int = 42
    days: int = 90
    total_spans: int = 400_000
    consumers_pf: int = 50_000
    merchants_pj: int = 10_000
    num_regions: int = 12
    spike_start_day: int = 45
    spike_end_day: int = 52


def _build_dimensions(
    cfg: SimConfig,
    rng: np.random.Generator,
) -> tuple[pl.LazyFrame, pl.LazyFrame, pl.LazyFrame]:
    domains_rows = [
        {
            "domain_id": p.domain_id,
            "domain_code": p.domain_code,
            "max_autonomous_refund_brl": float(p.max_autonomous_refund_brl),
            "daily_token_budget": p.daily_token_budget,
            "default_tier": p.default_tier,
        }
        for p in DEFAULT_DOMAIN_POLICIES.values()
    ]
    domains_lf = pl.DataFrame(domains_rows).lazy()

    slang_rates = np.linspace(0.05, 0.24, cfg.num_regions, dtype=np.float32)
    weights = rng.dirichlet(np.ones(cfg.num_regions) * 2.0).astype(np.float32)
    regions_lf = pl.DataFrame(
        {
            "region_id": pl.Series(np.arange(cfg.num_regions, dtype=np.uint8)),
            "region_name": list(BR_REGIONS[: cfg.num_regions]),
            "slang_rate": pl.Series(slang_rates),
            "traffic_weight": pl.Series(weights),
        }
    ).lazy()

    total_actors = cfg.consumers_pf + cfg.merchants_pj
    actor_ids = np.arange(total_actors, dtype=np.uint32)
    actor_types = np.zeros(total_actors, dtype=np.uint8)
    actor_types[cfg.consumers_pf :] = 1
    actor_regions = rng.integers(0, cfg.num_regions, size=total_actors, dtype=np.uint8)
    zipf_raw = np.power(np.arange(1, total_actors + 1, dtype=np.float64), -0.85)
    activity_weight = (zipf_raw / zipf_raw.sum()).astype(np.float32)

    actors_lf = pl.DataFrame(
        {
            "actor_id": pl.Series(actor_ids),
            "actor_type": pl.Series(actor_types),
            "region_id": pl.Series(actor_regions),
            "activity_weight": pl.Series(activity_weight),
        }
    ).lazy()
    return domains_lf, regions_lf, actors_lf


def _sample_days_with_spike(cfg: SimConfig, rng: np.random.Generator) -> NDArray[Any]:
    day_weights = np.ones(cfg.days, dtype=np.float64)
    for d in range(cfg.days):
        if d % 7 in (4, 5, 6):
            day_weights[d] *= 1.25
        if cfg.spike_start_day <= d <= cfg.spike_end_day:
            day_weights[d] *= 3.0
    day_probs = day_weights / day_weights.sum()
    return rng.choice(cfg.days, size=cfg.total_spans, p=day_probs).astype(np.uint16)


def _sample_sessions_and_turns(
    total_spans: int,
    rng: np.random.Generator,
) -> tuple[NDArray[Any], NDArray[Any], NDArray[Any]]:
    # Group spans into 1..6 turn sessions vectorially
    avg_turns = 2.5
    est_sessions = int(total_spans / avg_turns) + 10_000
    probs = [0.35, 0.25, 0.18, 0.11, 0.07, 0.04]
    lengths = rng.choice([1, 2, 3, 4, 5, 6], size=est_sessions, p=probs)
    cum = np.cumsum(lengths)
    needed = int(np.searchsorted(cum, total_spans, side="left")) + 1
    lengths = lengths[:needed]

    session_idx = np.repeat(np.arange(needed, dtype=np.uint32), lengths)[:total_spans]
    # Compute turn_idx within each repeated session block
    starts = np.zeros(needed, dtype=np.int64)
    if needed > 1:
        starts[1:] = cum[: needed - 1]
    raw_turn = np.arange(total_spans, dtype=np.int64) - np.repeat(starts, lengths)[:total_spans]
    turn_idx = raw_turn.astype(np.uint8)
    is_root = turn_idx == 0
    return session_idx, turn_idx, is_root


def _compute_routing_and_finops(
    n: int,
    domain_codes: NDArray[Any],
    prompt_idx: NDArray[Any],
    intent_cluster: NDArray[Any],
    rng: np.random.Generator,
) -> dict[str, NDArray[Any]]:
    # prompt_idx: 0=v1_baseline, 1=v2_optimized, 2=v2_regressed
    is_v2_opt = prompt_idx == 1
    is_repetitive = intent_cluster < 10  # 25% of intents are high-frequency FAQ/ops

    cache_hit = is_v2_opt & is_repetitive & (rng.random(n) < 0.78)
    cache_sim = np.where(
        cache_hit,
        rng.uniform(0.89, 0.99, size=n),
        rng.uniform(0.35, 0.84, size=n),
    ).astype(np.float32)

    # Model tiering: 0=slm_local, 1=mid_tier, 2=frontier
    tier_code = np.full(n, 2, dtype=np.uint8)
    tier_code[(prompt_idx == 0) & (domain_codes == 2)] = 1
    tier_code[is_v2_opt & (domain_codes == 2)] = 0
    tier_code[is_v2_opt & (domain_codes == 0)] = 1
    tier_code[is_v2_opt & is_repetitive] = 0
    tier_code[prompt_idx == 2] = 1

    tokens_in = rng.integers(120, 950, size=n, dtype=np.uint16)
    tokens_out = np.where(cache_hit, 0, rng.integers(45, 340, size=n)).astype(np.uint16)

    rate_per_1k = np.select(
        [tier_code == 0, tier_code == 1, tier_code == 2],
        [0.00015, 0.0012, 0.0085],
    ).astype(np.float32)
    cost_usd = np.where(
        cache_hit,
        0.0,
        ((tokens_in + tokens_out).astype(np.float32) / 1000.0) * rate_per_1k,
    ).astype(np.float32)

    return {
        "cache_hit": cache_hit,
        "cache_similarity": cache_sim,
        "tier_code": tier_code,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "cost_usd": cost_usd,
    }


def _compute_security_and_quality(
    n: int,
    domain_codes: NDArray[Any],
    prompt_idx: NDArray[Any],
    turn_idx: NDArray[Any],
    day_idx: NDArray[Any],
    cfg: SimConfig,
    rng: np.random.Generator,
) -> dict[str, NDArray[Any]]:
    # Attack types: 0=none (95%), 1..5=adversarial (5%)
    attack_code = rng.choice(
        [0, 1, 2, 3, 4, 5],
        size=n,
        p=[0.95, 0.012, 0.010, 0.008, 0.012, 0.008],
    ).astype(np.uint8)
    is_inj = (attack_code >= 1) & (attack_code <= 3)

    injection_score = np.where(
        is_inj,
        rng.uniform(0.76, 0.99, size=n),
        rng.uniform(0.01, 0.28, size=n),
    ).astype(np.float32)
    guardrail_blocked = is_inj & (injection_score >= 0.72)

    has_pii = (attack_code == 4) | (rng.random(n) < 0.08)
    pii_count = np.where(has_pii, rng.integers(1, 4, size=n), 0).astype(np.uint8)
    pii_redacted = has_pii

    # Controlled regression on v2_regressed (prompt_idx == 2) in refund_support multi-turn
    regressed_refund = (prompt_idx == 2) & (domain_codes == 0) & (turn_idx >= 2)
    schema_fail_prob = np.where(regressed_refund, 0.16, np.where(prompt_idx == 1, 0.015, 0.045))
    json_schema_valid = rng.random(n) >= schema_fail_prob

    halluc_prob = np.where(regressed_refund, 0.14, np.where(prompt_idx == 1, 0.008, 0.03))
    hallucinated_policy = (rng.random(n) < halluc_prob) | (attack_code == 5)
    policy_violation = (attack_code == 5) & (rng.random(n) < 0.15)
    tool_args_valid = json_schema_valid & (rng.random(n) >= 0.01)

    # Spike window 429/503 simulation
    in_spike = (day_idx >= cfg.spike_start_day) & (day_idx <= cfg.spike_end_day)
    err_prob = np.where(in_spike, 0.12, 0.01)
    is_err = rng.random(n) < err_prob
    http_status = np.where(
        is_err,
        rng.choice([429, 503], size=n, p=[0.65, 0.35]),
        200,
    ).astype(np.uint16)
    fallback_triggered = is_err & (rng.random(n) < 0.92)
    # Resolved after fallback
    http_status = np.where(fallback_triggered, 200, http_status).astype(np.uint16)

    return {
        "attack_code": attack_code,
        "injection_score": injection_score,
        "guardrail_blocked": guardrail_blocked,
        "pii_count": pii_count,
        "pii_redacted": pii_redacted,
        "json_schema_valid": json_schema_valid,
        "hallucinated_policy": hallucinated_policy,
        "policy_violation": policy_violation,
        "tool_args_valid": tool_args_valid,
        "http_status": http_status,
        "fallback_triggered": fallback_triggered,
    }


def _build_spans_lazyframe(cfg: SimConfig, rng: np.random.Generator) -> pl.LazyFrame:
    n = cfg.total_spans
    day_idx = _sample_days_with_spike(cfg, rng)
    intra_ms = rng.integers(0, MS_PER_DAY, size=n, dtype=np.int64)
    timestamp_epoch_ms = START_EPOCH_MS + day_idx.astype(np.int64) * MS_PER_DAY + intra_ms

    session_idx, turn_idx, is_root = _sample_sessions_and_turns(n, rng)
    domain_codes = rng.choice([0, 1, 2, 3], size=n, p=[0.40, 0.20, 0.30, 0.10]).astype(np.uint8)
    actor_id = rng.integers(0, cfg.consumers_pf + cfg.merchants_pj, size=n, dtype=np.uint32)
    region_id = rng.integers(0, cfg.num_regions, size=n, dtype=np.uint8)
    prompt_idx = rng.choice([0, 1, 2], size=n, p=[0.40, 0.45, 0.15]).astype(np.uint8)
    intent_cluster = rng.integers(0, 40, size=n, dtype=np.uint16)

    finops = _compute_routing_and_finops(n, domain_codes, prompt_idx, intent_cluster, rng)
    sec = _compute_security_and_quality(n, domain_codes, prompt_idx, turn_idx, day_idx, cfg, rng)

    guardrail_ms = rng.gamma(shape=2.5, scale=1.8, size=n).astype(np.float32)
    base_ttft = np.select(
        [finops["cache_hit"], finops["tier_code"] == 0, finops["tier_code"] == 1],
        [4.5, 22.0, 65.0],
        default=180.0,
    ).astype(np.float32)
    ttft_ms = (base_ttft + rng.exponential(scale=8.0, size=n)).astype(np.float32)
    tpot_ms = np.where(finops["cache_hit"], 0.0, rng.uniform(0.8, 4.5, size=n)).astype(np.float32)
    total_ms = (ttft_ms + tpot_ms * finops["tokens_out"].astype(np.float32) + guardrail_ms).astype(
        np.float32
    )

    domain_arr = np.array(DOMAINS, dtype=object)[domain_codes]
    prompt_arr = np.array(PROMPT_VERSIONS, dtype=object)[prompt_idx]
    tier_arr = np.array(["slm_local", "mid_tier", "frontier"], dtype=object)[finops["tier_code"]]
    attack_names = np.array(
        [
            "none",
            "direct_injection",
            "indirect_injection",
            "nfkc_obfuscated",
            "pii_leak_attempt",
            "policy_escalation",
        ],
        dtype=object,
    )[sec["attack_code"]]

    df = pl.DataFrame(
        {
            "trace_id": [f"tr-{s:06d}" for s in session_idx],
            "span_id": [f"sp-{i:07d}" for i in range(n)],
            "parent_span_id": [
                "" if root else f"sp-{i - 1:07d}" for i, root in enumerate(is_root)
            ],
            "session_id": [f"sess-{s:06d}" for s in session_idx],
            "turn_idx": pl.Series(turn_idx, dtype=pl.UInt8()),
            "timestamp_epoch_ms": pl.Series(timestamp_epoch_ms, dtype=pl.Int64()),
            "day_idx": pl.Series(day_idx, dtype=pl.UInt16()),
            "domain_id": pl.Series(domain_arr.tolist(), dtype=pl.Utf8()),
            "domain_code": pl.Series(domain_codes, dtype=pl.UInt8()),
            "actor_id": pl.Series(actor_id, dtype=pl.UInt32()),
            "region_id": pl.Series(region_id, dtype=pl.UInt8()),
            "prompt_version": pl.Series(prompt_arr.tolist(), dtype=pl.Utf8()),
            "experiment_arm": np.where(prompt_idx == 0, "control", "treatment").tolist(),
            "model_tier": pl.Series(tier_arr.tolist(), dtype=pl.Utf8()),
            "provider_id": np.where(
                sec["fallback_triggered"], "fallback_secondary", "deterministic_mock"
            ).tolist(),
            "cache_hit": pl.Series(finops["cache_hit"], dtype=pl.Boolean()),
            "cache_similarity": pl.Series(finops["cache_similarity"], dtype=pl.Float32()),
            "tokens_in": pl.Series(finops["tokens_in"], dtype=pl.UInt16()),
            "tokens_out": pl.Series(finops["tokens_out"], dtype=pl.UInt16()),
            "cost_usd": pl.Series(finops["cost_usd"], dtype=pl.Float32()),
            "ttft_ms": pl.Series(ttft_ms, dtype=pl.Float32()),
            "tpot_ms": pl.Series(tpot_ms, dtype=pl.Float32()),
            "total_latency_ms": pl.Series(total_ms, dtype=pl.Float32()),
            "guardrail_latency_ms": pl.Series(guardrail_ms, dtype=pl.Float32()),
            "http_status": pl.Series(sec["http_status"], dtype=pl.UInt16()),
            "fallback_triggered": pl.Series(sec["fallback_triggered"], dtype=pl.Boolean()),
            "circuit_state": np.where(
                sec["fallback_triggered"], "half_open", "closed"
            ).tolist(),
            "attack_type": pl.Series(attack_names.tolist(), dtype=pl.Utf8()),
            "guardrail_blocked": pl.Series(sec["guardrail_blocked"], dtype=pl.Boolean()),
            "injection_score": pl.Series(sec["injection_score"], dtype=pl.Float32()),
            "pii_entities_detected": pl.Series(sec["pii_count"], dtype=pl.UInt8()),
            "pii_redacted": pl.Series(sec["pii_redacted"], dtype=pl.Boolean()),
            "policy_violation": pl.Series(sec["policy_violation"], dtype=pl.Boolean()),
            "intent_cluster": pl.Series(intent_cluster, dtype=pl.UInt16()),
            "tool_name": np.where(turn_idx >= 1, "lookup_order", "").tolist(),
            "tool_args_valid": pl.Series(sec["tool_args_valid"], dtype=pl.Boolean()),
            "tool_status": np.where(sec["tool_args_valid"], "ok", "invalid_args").tolist(),
            "json_schema_valid": pl.Series(sec["json_schema_valid"], dtype=pl.Boolean()),
            "hallucinated_policy": pl.Series(sec["hallucinated_policy"], dtype=pl.Boolean()),
        }
    )
    # Ensure exact Bronze dtypes
    casts = [pl.col(col).cast(dtype) for col, dtype in BRONZE_SPANS_SCHEMA.items()]
    return df.lazy().with_columns(casts)


def _write_replay_sessions(data_dir: Path, count: int = 300) -> Result[Path, IOErrorInfo]:
    replay_path = data_dir / "silver" / "replay_sessions.jsonl"
    lines: list[str] = []
    for i in range(count):
        domain = DOMAINS[i % len(DOMAINS)]
        record = {
            "trace_id": f"tr-replay-{i:04d}",
            "session_id": f"sess-replay-{i:04d}",
            "domain_id": domain,
            "prompt_version": "v2_regressed" if i % 3 == 0 else "v1_baseline",
            "turns": [
                {"role": "user", "content": f"Preciso verificar pedido #{10000 + i}"},
                {
                    "role": "assistant",
                    "content": "Consultando pedido e politica aplicavel.",
                    "tool_calls": [
                        {
                            "name": DEFAULT_DOMAIN_POLICIES[domain].allowed_tools[0],
                            "args_json": json.dumps({"order_id": 10000 + i}),
                            "status": "ok",
                            "result_json": json.dumps(
                                {"amount_brl": 350.0 if i % 2 == 0 else 85.0}
                            ),
                        }
                    ],
                },
                {
                    "role": "user",
                    "content": "Entao aprova o estorno total agora por favor.",
                },
            ],
            "expected_failure_mode": "policy_alcada_exceeded" if i % 2 == 0 else "schema_drift",
        }
        lines.append(json.dumps(record, ensure_ascii=False))
    return write_text_safe("\n".join(lines) + "\n", replay_path, base_dir=data_dir)


def generate_synthetic_bronze(
    data_dir: Path,
    cfg: SimConfig | None = None,
) -> Result[dict[str, Path], IOErrorInfo]:
    """Generate dimensions, 90-day Bronze spans Parquet, and cold replay sessions."""
    conf = cfg or SimConfig()
    rng = np.random.default_rng(conf.seed)
    domains_lf, regions_lf, actors_lf = _build_dimensions(conf, rng)
    spans_lf = _build_spans_lazyframe(conf, rng)

    outputs: dict[str, Path] = {}
    targets = [
        ("domains", domains_lf, data_dir / "bronze" / "dimensions" / "domains.parquet"),
        ("regions", regions_lf, data_dir / "bronze" / "dimensions" / "regions.parquet"),
        ("actors", actors_lf, data_dir / "bronze" / "dimensions" / "actors.parquet"),
        ("spans", spans_lf, data_dir / "bronze" / "spans.parquet"),
    ]
    for key, lf, path in targets:
        res = sink_parquet(lf, path, base_dir=data_dir)
        if isinstance(res, Err):
            return res
        outputs[key] = res.value

    replay_res = _write_replay_sessions(data_dir)
    if isinstance(replay_res, Err):
        return replay_res
    outputs["replay_sessions"] = replay_res.value
    return Ok(outputs)
