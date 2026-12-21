"""Explicit Polars schema contracts for Bronze, Silver, and Gold LLMOps tables."""

from __future__ import annotations

import polars as pl

BRONZE_SPANS_SCHEMA: dict[str, pl.DataType] = {
    "trace_id": pl.Utf8(),
    "span_id": pl.Utf8(),
    "parent_span_id": pl.Utf8(),
    "session_id": pl.Utf8(),
    "turn_idx": pl.UInt8(),
    "timestamp_epoch_ms": pl.Int64(),
    "day_idx": pl.UInt16(),
    "domain_id": pl.Utf8(),
    "domain_code": pl.UInt8(),
    "actor_id": pl.UInt32(),
    "region_id": pl.UInt8(),
    "prompt_version": pl.Utf8(),
    "experiment_arm": pl.Utf8(),
    "model_tier": pl.Utf8(),
    "provider_id": pl.Utf8(),
    "cache_hit": pl.Boolean(),
    "cache_similarity": pl.Float32(),
    "tokens_in": pl.UInt16(),
    "tokens_out": pl.UInt16(),
    "cost_usd": pl.Float32(),
    "ttft_ms": pl.Float32(),
    "tpot_ms": pl.Float32(),
    "total_latency_ms": pl.Float32(),
    "guardrail_latency_ms": pl.Float32(),
    "http_status": pl.UInt16(),
    "fallback_triggered": pl.Boolean(),
    "circuit_state": pl.Utf8(),
    "attack_type": pl.Utf8(),
    "guardrail_blocked": pl.Boolean(),
    "injection_score": pl.Float32(),
    "pii_entities_detected": pl.UInt8(),
    "pii_redacted": pl.Boolean(),
    "policy_violation": pl.Boolean(),
    "intent_cluster": pl.UInt16(),
    "tool_name": pl.Utf8(),
    "tool_args_valid": pl.Boolean(),
    "tool_status": pl.Utf8(),
    "json_schema_valid": pl.Boolean(),
    "hallucinated_policy": pl.Boolean(),
}

SILVER_TRACES_SCHEMA: dict[str, pl.DataType] = {
    **BRONZE_SPANS_SCHEMA,
    "is_spike_window": pl.Boolean(),
    "eval_passed": pl.Boolean(),
}

GOLD_AB_METRICS_SCHEMA: dict[str, pl.DataType] = {
    "domain_id": pl.Utf8(),
    "prompt_version": pl.Utf8(),
    "span_count": pl.UInt32(),
    "pass_rate": pl.Float32(),
    "schema_adherence_rate": pl.Float32(),
    "hallucination_rate": pl.Float32(),
    "cache_hit_rate": pl.Float32(),
    "mean_cost_per_1k_usd": pl.Float32(),
    "p99_guardrail_ms": pl.Float32(),
    "p99_total_ms": pl.Float32(),
}
