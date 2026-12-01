#!/usr/bin/env python3
"""Validate a labelled audio manifest and report file/label problems."""
import argparse
import hashlib
import sys
from pathlib import Path

import pandas as pd

ALLOWED = {"bark", "non_bark"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="dataset/manifest.csv")
    parser.add_argument(
        "--audio-root", default=None,
        help="Resolve relative audio paths against this directory (default: manifest directory).",
    )
    args = parser.parse_args(argv)

    manifest_path = Path(args.manifest).resolve()
    if not manifest_path.is_file():
        print(f"ERROR: manifest not found: {manifest_path}", file=sys.stderr)
        return 2
    try:
        data = pd.read_csv(manifest_path)
    except Exception as exc:
        print(f"ERROR: cannot read manifest: {exc}", file=sys.stderr)
        return 2

    data.columns = data.columns.astype(str).str.strip()
    missing_columns = {"path", "label"} - set(data.columns)
    if missing_columns:
        print(f"ERROR: missing required columns: {sorted(missing_columns)}", file=sys.stderr)
        return 2
    if data.empty:
        print("ERROR: manifest contains no data rows.", file=sys.stderr)
        return 2

    data["path"] = data["path"].astype("string").str.strip()
    data["label"] = data["label"].astype("string").str.strip().str.lower()
    root = Path(args.audio_root).resolve() if args.audio_root else manifest_path.parent

    errors = []
    seen = set()
    seen_hashes = {}
    for index, row in data.iterrows():
        csv_row = index + 2
        rel = row["path"]
        label = row["label"]
        if pd.isna(rel) or not rel:
            errors.append(f"row {csv_row}: empty path")
            continue
        if pd.isna(label) or label not in ALLOWED:
            errors.append(f"row {csv_row}: invalid label {label!r}; expected bark/non_bark")
        candidate = Path(str(rel))
        resolved = (root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
        if not resolved.is_relative_to(root) and not candidate.is_absolute():
            errors.append(f"row {csv_row}: path escapes audio root: {rel}")
            continue
        if resolved in seen:
            errors.append(f"row {csv_row}: duplicate audio path: {rel}")
        seen.add(resolved)
        if not resolved.is_file():
            errors.append(f"row {csv_row}: missing audio file: {resolved}")
        elif resolved.suffix.lower() not in {".wav", ".flac"}:
            errors.append(f"row {csv_row}: unsupported extension: {resolved.suffix}")
        else:
            digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
            if digest in seen_hashes:
                prior_row, prior_label = seen_hashes[digest]
                errors.append(
                    f"row {csv_row}: duplicate audio content (same SHA256 as row {prior_row}); "
                    f"prior label={prior_label!r}, current label={label!r}"
                )
            else:
                seen_hashes[digest] = (csv_row, label)

    valid_labels = data["label"].isin(ALLOWED)
    print(f"Rows: {len(data)}")
    print(f"Bark labels: {(data['label'] == 'bark').sum()}")
    print(f"Non-bark labels: {(data['label'] == 'non_bark').sum()}")
    print(f"Invalid labels: {(~valid_labels).sum()}")
    print(f"Issues: {len(errors)}")
    for error in errors[:100]:
        print("ERROR:", error)
    if len(errors) > 100:
        print(f"... {len(errors) - 100} additional issue(s) omitted")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
