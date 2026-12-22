"""Pure Polars LazyFrame transformations for Bronze -> Silver trace normalization."""

from __future__ import annotations

import polars as pl

from llmops_engine.domain.result import Err, Result, SchemaValidationError
from llmops_engine.domain.schemas import BRONZE_SPANS_SCHEMA, SILVER_TRACES_SCHEMA
from llmops_engine.transformations.validation import validate_schema


def deduplicate_spans(lf: pl.LazyFrame) -> pl.LazyFrame:
    """Deterministically sort and deduplicate spans by span_id."""
    return lf.sort(["timestamp_epoch_ms", "span_id"]).unique(
        subset=["span_id"],
        keep="first",
        maintain_order=True,
    )


def clamp_and_sanitize_spans(lf: pl.LazyFrame) -> pl.LazyFrame:
    """Enforce bounded numeric ranges and exact Bronze schema dtypes."""
    return lf.with_columns(
        pl.col("cache_similarity").clip(0.0, 1.0).cast(pl.Float32()),
        pl.col("injection_score").clip(0.0, 1.0).cast(pl.Float32()),
        pl.col("cost_usd").clip(0.0, None).cast(pl.Float32()),
        pl.col("ttft_ms").clip(0.0, None).cast(pl.Float32()),
        pl.col("tpot_ms").clip(0.0, None).cast(pl.Float32()),
        pl.col("guardrail_latency_ms").clip(0.0, None).cast(pl.Float32()),
        pl.max_horizontal(
            pl.col("total_latency_ms").clip(0.0, None),
            pl.col("ttft_ms").clip(0.0, None),
        ).cast(pl.Float32()).alias("total_latency_ms"),
    )


def enrich_silver_columns(
    lf: pl.LazyFrame,
    spike_start_day: int = 45,
    spike_end_day: int = 52,
) -> pl.LazyFrame:
    """Derive spike-window indicator and deterministic eval_passed flag."""
    is_spike = (pl.col("day_idx") >= spike_start_day) & (pl.col("day_idx") <= spike_end_day)
    eval_passed = (
        (pl.col("http_status") == 200)
        & pl.col("json_schema_valid")
        & (~pl.col("hallucinated_policy"))
        & pl.col("tool_args_valid")
        & (~pl.col("policy_violation"))
    )
    return lf.with_columns(
        is_spike.cast(pl.Boolean()).alias("is_spike_window"),
        eval_passed.cast(pl.Boolean()).alias("eval_passed"),
    )


def bronze_to_silver(
    lf: pl.LazyFrame,
    spike_start_day: int = 45,
    spike_end_day: int = 52,
) -> Result[pl.LazyFrame, SchemaValidationError]:
    """Run the pure Bronze -> Silver pipeline and verify both input and output contracts."""
    in_check = validate_schema(lf, BRONZE_SPANS_SCHEMA, "bronze_spans")
    if isinstance(in_check, Err):
        return in_check

    transformed = (
        in_check.value.pipe(deduplicate_spans)
        .pipe(clamp_and_sanitize_spans)
        .pipe(enrich_silver_columns, spike_start_day=spike_start_day, spike_end_day=spike_end_day)
    )
    return validate_schema(transformed, SILVER_TRACES_SCHEMA, "silver_traces")
