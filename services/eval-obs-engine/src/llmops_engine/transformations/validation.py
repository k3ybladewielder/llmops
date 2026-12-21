"""Pure schema validation for Polars LazyFrames/DataFrames."""

from __future__ import annotations

import polars as pl

from llmops_engine.domain.result import Err, Ok, Result, SchemaValidationError


def validate_schema(
    lf: pl.LazyFrame,
    expected: dict[str, pl.DataType],
    layer: str,
) -> Result[pl.LazyFrame, SchemaValidationError]:
    """Validate that a LazyFrame contains all expected columns with matching dtypes."""
    schema = lf.collect_schema()
    missing = tuple(col for col in expected if col not in schema)
    mismatches = tuple(
        f"{col}: expected {dtype}, got {schema[col]}"
        for col, dtype in expected.items()
        if col in schema and schema[col] != dtype
    )
    if missing or mismatches:
        return Err(
            SchemaValidationError(
                layer=layer,
                missing_columns=missing,
                type_mismatches=mismatches,
            )
        )
    return Ok(lf)
