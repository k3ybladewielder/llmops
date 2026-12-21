"""Fase 0 tests: domain invariants, schema contracts, JSON schemas, and confined I/O."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import yaml

from llmops_engine.domain.constants import (
    BR_REGIONS,
    DOMAIN_CODES,
    DOMAINS,
    PLATFORM_OVERHEAD_BUDGET_P99_MS,
)
from llmops_engine.domain.result import Err, Ok
from llmops_engine.domain.schemas import BRONZE_SPANS_SCHEMA, SILVER_TRACES_SCHEMA
from llmops_engine.domain.types import DEFAULT_DOMAIN_POLICIES, SemanticCacheSpec
from llmops_engine.effects.io import query_duckdb, scan_parquet, sink_parquet
from llmops_engine.transformations.validation import validate_schema

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_config_yaml_matches_domain_constants() -> None:
    cfg = yaml.safe_load((REPO_ROOT / "config.yaml").read_text(encoding="utf-8"))
    domain_ids = tuple(d["id"] for d in cfg["domains"])
    assert domain_ids == DOMAINS
    for item in cfg["domains"]:
        assert item["domain_code"] == DOMAIN_CODES[item["id"]]
        policy = DEFAULT_DOMAIN_POLICIES[item["id"]]
        assert policy.max_autonomous_refund_brl == item["max_autonomous_refund_brl"]
    assert cfg["latency_budget_ms"]["platform_overhead_p99_target"] == (
        PLATFORM_OVERHEAD_BUDGET_P99_MS
    )
    assert cfg["simulation"]["num_regions"] == len(BR_REGIONS)


def test_shared_contracts_are_valid_json_schemas() -> None:
    contracts_dir = REPO_ROOT / "contracts"
    expected_files = {
        "gateway_request.schema.json",
        "guardrail_verdict.schema.json",
        "trace_span.schema.json",
        "eval_gate_report.schema.json",
    }
    found = {p.name for p in contracts_dir.glob("*.json")}
    assert expected_files.issubset(found)
    for name in expected_files:
        schema = json.loads((contracts_dir / name).read_text(encoding="utf-8"))
        assert schema["additionalProperties"] is False
        assert len(schema["required"]) > 0


def test_semantic_cache_fits_l3_budget() -> None:
    spec = SemanticCacheSpec()
    embeddings_bytes = spec.capacity * spec.embedding_dim * 4
    assert embeddings_bytes <= 12 * 1024 * 1024


def test_validate_schema_detects_missing_and_mismatched_columns() -> None:
    lf = pl.LazyFrame({"trace_id": ["t1"], "span_id": ["s1"]})
    res = validate_schema(lf, BRONZE_SPANS_SCHEMA, "bronze")
    assert isinstance(res, Err)
    assert "session_id" in res.error.missing_columns

    full_row = {
        col: pl.Series(col, [], dtype=dtype)
        for col, dtype in SILVER_TRACES_SCHEMA.items()
    }
    valid_lf = pl.DataFrame(full_row).lazy()
    ok_res = validate_schema(valid_lf, SILVER_TRACES_SCHEMA, "silver")
    assert isinstance(ok_res, Ok)


def test_io_parquet_roundtrip_and_path_confinement(tmp_path: Path) -> None:
    safe_dir = tmp_path / "data"
    out_file = safe_dir / "sample.parquet"
    lf = pl.LazyFrame({"id": [1, 2], "val": [10.0, 20.0]})

    write_res = sink_parquet(lf, out_file, base_dir=tmp_path)
    assert isinstance(write_res, Ok)

    read_res = scan_parquet(out_file, base_dir=tmp_path)
    assert isinstance(read_res, Ok)
    assert read_res.value.collect().height == 2

    outside = tmp_path.parent / "escape.parquet"
    escape_res = sink_parquet(lf, outside, base_dir=tmp_path)
    assert isinstance(escape_res, Err)

    symlink_path = safe_dir / "link.parquet"
    symlink_path.symlink_to(out_file)
    sym_res = scan_parquet(symlink_path, base_dir=tmp_path)
    assert isinstance(sym_res, Err)

    rows = query_duckdb("SELECT 42 AS answer")
    assert rows == [(42,)]
