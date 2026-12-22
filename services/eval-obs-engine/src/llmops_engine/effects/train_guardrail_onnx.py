"""Train and export lightweight PT-BR/EN prompt injection classifier to ONNX."""

from __future__ import annotations

from pathlib import Path

from skl2onnx import convert_sklearn
from skl2onnx.common.data_types import StringTensorType
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

from llmops_engine.domain.result import Err, IOErrorInfo, Result
from llmops_engine.effects.io import scan_parquet, write_bytes_safe


def train_and_export_injection_onnx(
    corpus_path: Path,
    output_onnx_path: Path,
) -> Result[Path, IOErrorInfo]:
    """Train TF-IDF + LogisticRegression on disjoint corpus and export ONNX (zipmap=False)."""
    scan_res = scan_parquet(corpus_path, base_dir=corpus_path.parents[1])
    if isinstance(scan_res, Err):
        return scan_res

    df = scan_res.value.collect()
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
    return write_bytes_safe(
        onnx_model.SerializeToString(),
        output_onnx_path,
        base_dir=output_onnx_path.parents[1],
    )
