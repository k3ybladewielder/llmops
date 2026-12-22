"""Train and export lightweight PT-BR/EN prompt injection classifier to ONNX."""

from __future__ import annotations

from pathlib import Path

import polars as pl
from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import StringTensorType
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from llmops_engine.domain.result import Err, IOErrorInfo, Ok, Result


def train_and_export_injection_onnx(
    corpus_path: Path,
    output_onnx_path: Path,
) -> Result[Path, IOErrorInfo]:
    """Train TF-IDF + LogisticRegression on disjoint corpus and export ONNX (zipmap=False)."""
    if not corpus_path.exists():
        return Err(IOErrorInfo(path=str(corpus_path), reason="Injection train corpus not found"))

    df = pl.read_parquet(corpus_path)
    texts = df["text"].to_list()
    labels = df["label_injection"].to_list()

    clf = LogisticRegression(max_iter=300, C=2.0, random_state=42)
    pipe = Pipeline(
        [
            (
                "tfidf",
                TfidfVectorizer(
                    ngram_range=(1, 2),
                    max_features=2048,
                    lowercase=True,
                    sublinear_tf=True,
                ),
            ),
            ("clf", clf),
        ]
    )
    pipe.fit(texts, labels)

    onnx_model = convert_sklearn(
        pipe,
        initial_types=[("input_text", StringTensorType([None, 1]))],
        options={id(clf): {"zipmap": False}},
        target_opset=15,
    )
    output_onnx_path.parent.mkdir(parents=True, exist_ok=True)
    output_onnx_path.write_bytes(onnx_model.SerializeToString())
    return Ok(output_onnx_path)
