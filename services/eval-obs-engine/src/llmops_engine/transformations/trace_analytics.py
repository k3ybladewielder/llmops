"""Pure Polars LazyFrame diagnostics for multi-turn and tool-calling failures."""

from __future__ import annotations

import polars as pl

from llmops_engine.domain.result import Err, Ok, Result, SchemaValidationError
from llmops_engine.domain.schemas import SILVER_TRACES_SCHEMA
from llmops_engine.transformations.validation import validate_schema


def summarize_multiturn_failures(
    lf: pl.LazyFrame,
) -> Result[pl.LazyFrame, SchemaValidationError]:
    """Aggregate pass/schema/hallucination/tool-error rates by domain, prompt, and turn."""
    check = validate_schema(lf, SILVER_TRACES_SCHEMA, "silver_traces")
    if isinstance(check, Err):
        return check

    summary = (
        check.value.group_by(["domain_id", "prompt_version", "turn_idx"])
        .agg(
            pl.len().cast(pl.UInt32()).alias("span_count"),
            (1.0 - pl.col("eval_passed").mean()).cast(pl.Float32()).alias("failure_rate"),
            (1.0 - pl.col("json_schema_valid").mean())
            .cast(pl.Float32())
            .alias("schema_error_rate"),
            pl.col("hallucinated_policy").mean().cast(pl.Float32()).alias("hallucination_rate"),
            (1.0 - pl.col("tool_args_valid").mean()).cast(pl.Float32()).alias("tool_error_rate"),
            pl.col("total_latency_ms").quantile(0.99).cast(pl.Float32()).alias("p99_total_ms"),
        )
        .sort(["failure_rate", "span_count"], descending=[True, True])
    )
    return Ok(summary)


def extract_failure_hotspots(
    lf: pl.LazyFrame,
    min_spans: int = 50,
) -> Result[pl.LazyFrame, SchemaValidationError]:
    """Rank multi-turn + tool failure hotspots above minimum statistical support."""
    summary_res = summarize_multiturn_failures(lf)
    if isinstance(summary_res, Err):
        return summary_res

    hotspots = (
        summary_res.value.filter(pl.col("span_count") >= min_spans)
        .with_columns(
            (pl.col("span_count").cast(pl.Float32()) * pl.col("failure_rate"))
            .cast(pl.Float32())
            .alias("estimated_failed_spans")
        )
        .sort(["failure_rate", "estimated_failed_spans"], descending=[True, True])
    )
    return Ok(hotspots)
