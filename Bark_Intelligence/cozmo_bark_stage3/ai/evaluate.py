#!/usr/bin/env python3
"""Evaluate bark predictions against a labelled manifest.

Manifest CSV: path,label[,category]
Predictions CSV: path,predicted_label
Labels: bark, non_bark
"""
import argparse
import sys
from pathlib import Path

import pandas as pd
from sklearn.metrics import (
    classification_report, confusion_matrix, f1_score,
    precision_score, recall_score,
)

LABELS = ("non_bark", "bark")


def read_csv(path: str, description: str) -> pd.DataFrame:
    file_path = Path(path)
    if not file_path.is_file():
        raise ValueError(f"{description} file not found: {file_path}")
    try:
        frame = pd.read_csv(file_path)
    except Exception as exc:
        raise ValueError(f"Cannot read {description} CSV {file_path}: {exc}") from exc
    frame.columns = frame.columns.astype(str).str.strip()
    if frame.empty:
        raise ValueError(f"{description} CSV has no data rows: {file_path}")
    return frame


def validate_columns(frame, required, description):
    missing = sorted(set(required) - set(frame.columns))
    if missing:
        raise ValueError(f"{description} CSV missing required columns: {', '.join(missing)}")


def normalize_column(frame, column, description):
    frame[column] = frame[column].astype("string").str.strip()
    invalid = frame[column].isna() | frame[column].eq("")
    if invalid.any():
        rows = (frame.index[invalid] + 2).tolist()
        raise ValueError(f"{description}: empty {column!r} at CSV row(s) {rows[:10]}")


def normalize_labels(frame, column, description):
    frame[column] = frame[column].astype("string").str.strip().str.lower()
    invalid = frame[column].isna() | ~frame[column].isin(LABELS)
    if invalid.any():
        values = frame.loc[invalid, column].drop_duplicates().astype(str).tolist()
        raise ValueError(
            f"{description}: invalid {column} values {values[:10]}; "
            "expected only 'bark' or 'non_bark'"
        )


def validate_unique_paths(frame, description):
    duplicate = frame["path"].duplicated(keep=False)
    if duplicate.any():
        values = frame.loc[duplicate, "path"].drop_duplicates().astype(str).tolist()
        raise ValueError(f"{description} contains duplicate paths: {values[:10]}")


def prepare_data(manifest_path, predictions_path):
    manifest = read_csv(manifest_path, "Manifest")
    predictions = read_csv(predictions_path, "Predictions")
    validate_columns(manifest, {"path", "label"}, "Manifest")
    validate_columns(predictions, {"path", "predicted_label"}, "Predictions")

    manifest = manifest.copy()
    predictions = predictions.copy()
    for frame, description in ((manifest, "Manifest"), (predictions, "Predictions")):
        normalize_column(frame, "path", description)
    normalize_labels(manifest, "label", "Manifest")
    normalize_labels(predictions, "predicted_label", "Predictions")
    validate_unique_paths(manifest, "Manifest")
    validate_unique_paths(predictions, "Predictions")

    truth_columns = ["path", "label"] + (["category"] if "category" in manifest else [])
    truth = manifest[truth_columns].copy().rename(columns={"label": "label_truth"})
    merged = predictions[["path", "predicted_label"]].merge(
        truth, on="path", how="inner", validate="one_to_one"
    )
    if merged.empty:
        raise ValueError("No prediction paths matched manifest paths.")
    return manifest, predictions, merged


def evaluate(manifest, predictions, merged):
    y_true = (merged["label_truth"] == "bark").astype(int)
    y_pred = (merged["predicted_label"] == "bark").astype(int)
    matrix = confusion_matrix(y_true, y_pred, labels=[0, 1])
    tn, fp, fn, tp = matrix.ravel()

    print("=== Bark Classification Evaluation ===")
    print(f"Manifest rows:          {len(manifest)}")
    print(f"Prediction rows:        {len(predictions)}")
    print(f"Matched rows evaluated: {len(merged)}")
    print(f"Manifest-only paths:    {len(manifest) - len(merged)}")
    print(f"Prediction-only paths:  {len(predictions) - len(merged)}")
    print("\n=== Metrics (positive class: bark) ===")
    print(f"Precision: {precision_score(y_true, y_pred, zero_division=0):.4f}")
    print(f"Recall:    {recall_score(y_true, y_pred, zero_division=0):.4f}")
    print(f"F1-score:  {f1_score(y_true, y_pred, zero_division=0):.4f}")
    print("\n=== Confusion Matrix ===")
    print("Rows=actual, columns=predicted; order=[non_bark, bark]")
    print(f"TN={tn}, FP={fp}, FN={fn}, TP={tp}")
    print(matrix)
    print("\n=== Classification Report ===")
    print(classification_report(
        y_true, y_pred, labels=[0, 1], target_names=list(LABELS), zero_division=0
    ))

    if "category" in merged.columns:
        negatives = merged.loc[merged["label_truth"] == "non_bark"].copy()
        print("\n=== False Positives by Category ===")
        if negatives.empty:
            print("No matched non_bark samples.")
        else:
            negatives["category"] = (
                negatives["category"].fillna("unknown").astype(str).str.strip()
                .replace("", "unknown")
            )
            negatives["false_positive"] = negatives["predicted_label"].eq("bark")
            summary = negatives.groupby("category").agg(
                false_positives=("false_positive", "sum"),
                total_samples=("false_positive", "count"),
            )
            summary["false_positive_rate"] = (
                summary["false_positives"] / summary["total_samples"]
            )
            print(summary.to_string(float_format=lambda value: f"{value:.4f}"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--predictions", required=True)
    args = parser.parse_args(argv)
    try:
        manifest, predictions, merged = prepare_data(args.manifest, args.predictions)
        evaluate(manifest, predictions, merged)
    except (ValueError, OSError, pd.errors.ParserError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
