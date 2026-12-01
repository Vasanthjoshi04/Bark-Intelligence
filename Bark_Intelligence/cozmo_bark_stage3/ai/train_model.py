#!/usr/bin/env python3
"""Train a small bark/non-bark CNN with dog/session-grouped train/validation/test splits.

Relative audio paths are resolved against --audio-root (default: manifest directory).
The model export is an offline artifact; it is not automatically deployed to firmware.
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import classification_report, confusion_matrix
from sklearn.model_selection import GroupShuffleSplit

from features import logmel


def choose_group_column(data):
    """Prefer dog-level separation; never silently fall back when dog IDs are present but weak."""
    if "dog_id" in data.columns:
        values = data["dog_id"].astype("string").str.strip()
        if values.isna().any() or values.eq("").any():
            raise ValueError(
                "dog_id is present but contains missing values. Complete dog IDs for every "
                "recording; session-level fallback could leak the same dog across partitions."
            )
        if values.nunique() < 3:
            raise ValueError(
                "dog_id is present but has fewer than three distinct dogs. Collect recordings "
                "from at least three dogs; do not substitute session_id for dog-level evaluation."
            )
        return "dog_id", values.astype(str)

    if "session_id" in data.columns:
        values = data["session_id"].astype("string").str.strip()
        if values.isna().any() or values.eq("").any():
            raise ValueError("session_id contains missing values; provide a stable ID for every clip.")
        if values.nunique() < 3:
            raise ValueError("Need at least three distinct session_id groups for grouped splitting.")
        return "session_id", values.astype(str)

    raise ValueError("manifest must include complete dog_id values (preferred) or session_id values.")


def grouped_split(x, y, groups, test_size, seed, description):
    splitter = GroupShuffleSplit(n_splits=100, test_size=test_size, random_state=seed)
    for train_idx, held_idx in splitter.split(x, y, groups):
        if len(np.unique(y[train_idx])) == 2 and len(np.unique(y[held_idx])) == 2:
            return train_idx, held_idx
    raise ValueError(
        f"Could not create a {description} split containing both classes in both "
        "partitions. Collect more dogs/sessions and ensure each split has bark "
        "and non_bark examples."
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--audio-root", default=None)
    parser.add_argument("--output-dir", default="output")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    try:
        import tensorflow as tf
    except ImportError:
        print("ERROR: TensorFlow is required. Install ai/requirements.txt.", file=sys.stderr)
        return 2

    manifest_path = Path(args.manifest).resolve()
    if not manifest_path.is_file():
        print(f"ERROR: manifest not found: {manifest_path}", file=sys.stderr)
        return 2
    audio_root = Path(args.audio_root).resolve() if args.audio_root else manifest_path.parent
    output = Path(args.output_dir).resolve()

    try:
        data = pd.read_csv(manifest_path)
        data.columns = data.columns.astype(str).str.strip()
        missing = {"path", "label"} - set(data.columns)
        if missing:
            raise ValueError(f"manifest missing columns: {sorted(missing)}")
        if not {"dog_id", "session_id"} & set(data.columns):
            raise ValueError("manifest must include dog_id or session_id for grouped splitting")
        data["path"] = data["path"].astype("string").str.strip()
        data["label"] = data["label"].astype("string").str.strip().str.lower()
        if data[["path", "label"]].isna().any().any() or data["path"].eq("").any():
            raise ValueError("manifest contains empty path/label values")
        invalid = ~data["label"].isin(["bark", "non_bark"])
        if invalid.any():
            raise ValueError(f"unsupported labels: {data.loc[invalid, 'label'].unique().tolist()}")
        if data["path"].duplicated().any():
            raise ValueError("manifest contains duplicate paths")
        if data["label"].nunique() != 2:
            raise ValueError("manifest must contain both bark and non_bark labels")

        paths = []
        content_hashes = {}
        for row_index, value in enumerate(data["path"], start=2):
            candidate = Path(str(value))
            resolved = candidate.resolve() if candidate.is_absolute() else (audio_root / candidate).resolve()
            if not resolved.is_file():
                raise ValueError(f"audio file does not exist: {resolved}")
            if resolved.suffix.lower() not in {".wav", ".flac"}:
                raise ValueError(f"unsupported audio file extension: {resolved}")
            digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
            if digest in content_hashes:
                prior_row = content_hashes[digest]
                raise ValueError(
                    f"duplicate audio content in manifest rows {prior_row} and {row_index}; "
                    "remove duplicate recordings before training to avoid evaluation leakage"
                )
            content_hashes[digest] = row_index
            paths.append(resolved)

        group_column, groups = choose_group_column(data)
        y = (data["label"] == "bark").astype(np.int32).to_numpy()
        if min(np.bincount(y, minlength=2)) < 5:
            raise ValueError("Need at least 5 clips from each class for a meaningful split.")

        if group_column == "session_id":
            print("WARNING: dog_id is absent; evaluation is session-held-out, not dog-held-out.")
        print(f"Grouping evaluation by {group_column}: {groups.nunique()} distinct groups.")
        print(f"Extracting log-Mel features from {len(paths)} clips...")
        x = np.stack([logmel(path) for path in paths]).astype(np.float32)
        groups = groups.to_numpy()

        # First reserve a dog/session-held-out test set.
        train_val_idx, test_idx = grouped_split(
            x, y, groups, test_size=0.20, seed=args.seed, description="test"
        )
        # Then reserve validation groups only from the remaining training pool.
        rel_train_idx, rel_val_idx = grouped_split(
            x[train_val_idx], y[train_val_idx], groups[train_val_idx],
            test_size=0.20, seed=args.seed + 1, description="validation"
        )
        train_idx = train_val_idx[rel_train_idx]
        val_idx = train_val_idx[rel_val_idx]

        # Explicitly prove there is no group leakage between partitions.
        train_groups = set(groups[train_idx])
        val_groups = set(groups[val_idx])
        test_groups = set(groups[test_idx])
        if train_groups & val_groups or train_groups & test_groups or val_groups & test_groups:
            raise RuntimeError("Group leakage detected between data partitions.")

        tf.keras.utils.set_random_seed(args.seed)
        model = tf.keras.Sequential([
            tf.keras.layers.Input(shape=x.shape[1:]),
            tf.keras.layers.Reshape((*x.shape[1:], 1)),
            tf.keras.layers.Conv2D(8, 3, padding="same", activation="relu"),
            tf.keras.layers.MaxPool2D(),
            tf.keras.layers.SeparableConv2D(16, 3, padding="same", activation="relu"),
            tf.keras.layers.GlobalAveragePooling2D(),
            tf.keras.layers.Dense(16, activation="relu"),
            tf.keras.layers.Dense(1, activation="sigmoid"),
        ])
        model.compile(
            optimizer="adam", loss="binary_crossentropy",
            metrics=[tf.keras.metrics.BinaryAccuracy(name="accuracy")],
        )
        model.fit(
            x[train_idx], y[train_idx],
            validation_data=(x[val_idx], y[val_idx]),
            epochs=30, batch_size=16,
            callbacks=[tf.keras.callbacks.EarlyStopping(
                monitor="val_loss", patience=5, restore_best_weights=True
            )],
            verbose=2,
        )

        probabilities = model.predict(x[test_idx], verbose=0).ravel()
        predictions = (probabilities >= 0.5).astype(np.int32)
        matrix = confusion_matrix(y[test_idx], predictions, labels=[0, 1])
        metrics = {
            "test_samples": int(len(test_idx)),
            "train_samples": int(len(train_idx)),
            "validation_samples": int(len(val_idx)),
            "confusion_matrix_tn_fp_fn_tp": matrix.ravel().tolist(),
            "report": classification_report(
                y[test_idx], predictions, labels=[0, 1],
                target_names=["non_bark", "bark"], output_dict=True, zero_division=0
            ),
            "group_column": group_column,
            "grouping_level": "dog" if group_column == "dog_id" else "session",
            "grouping_warning": (
                None if group_column == "dog_id" else
                "Dog IDs were not supplied; this is session-held-out, not dog-held-out evaluation."
            ),
            "train_groups": sorted(map(str, train_groups)),
            "validation_groups": sorted(map(str, val_groups)),
            "test_groups": sorted(map(str, test_groups)),
            "threshold": 0.5,
            "caution": "Metrics are only as representative as the labelled data and held-out groups.",
        }

        output.mkdir(parents=True, exist_ok=True)
        (output / "holdout_metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        model.save(output / "keras_model.keras")

        def representative_dataset():
            for start in range(0, len(train_idx), 32):
                yield [x[train_idx[start:start + 32]].astype(np.float32)]

        converter = tf.lite.TFLiteConverter.from_keras_model(model)
        converter.optimizations = [tf.lite.Optimize.DEFAULT]
        converter.representative_dataset = representative_dataset
        converter.target_spec.supported_ops = [tf.lite.OpsSet.TFLITE_BUILTINS_INT8]
        converter.inference_input_type = tf.int8
        converter.inference_output_type = tf.int8
        (output / "bark_int8.tflite").write_bytes(converter.convert())
        print(json.dumps(metrics, indent=2))
        print(f"Artifacts written to: {output}")
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
