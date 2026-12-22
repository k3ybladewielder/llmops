"""Fase 4 tests: multi-turn trace analytics hotspots and CLI diagnostics."""

from __future__ import annotations

from pathlib import Path

import polars as pl

from llmops_engine.cli import main
from llmops_engine.domain.result import Err, Ok
from llmops_engine.transformations.trace_analytics import (
    extract_failure_hotspots,
    summarize_multiturn_failures,
)


def test_trace_analytics_rejects_invalid_schema() -> None:
    bad = pl.LazyFrame({"foo": [1, 2]})
    assert isinstance(summarize_multiturn_failures(bad), Err)
    assert isinstance(extract_failure_hotspots(bad), Err)


def test_trace_diagnostics_identifies_v2_regressed_multiturn_hotspot(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    assert main(["generate", "--data-dir", str(data_dir), "--total-spans", "15000"]) == 0
    assert main(["silver", "--data-dir", str(data_dir)]) == 0
    assert main(["trace-diagnostics", "--data-dir", str(data_dir), "--min-spans", "20"]) == 0
    assert main(["trace-diagnostics", "--data-dir", str(tmp_path / "missing")]) == 1

    silver_lf = pl.scan_parquet(data_dir / "silver" / "traces.parquet")
    hot_res = extract_failure_hotspots(silver_lf, min_spans=20)
    assert isinstance(hot_res, Ok)
    df = hot_res.value.collect()
    top_row = df.row(0, named=True)
    assert top_row["prompt_version"] == "v2_regressed"
    assert top_row["domain_id"] == "refund_support"
    assert top_row["turn_idx"] >= 2
