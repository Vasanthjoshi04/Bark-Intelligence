#!/usr/bin/env python3
"""Validate a labelled manifest and copy audio into a portable dataset.

Relative manifest paths are resolved against --audio-root. Output filenames are
made collision-safe using a short content hash. Source files are never modified.
"""
import argparse
import csv
import hashlib
import sys
from pathlib import Path

REQUIRED = {"path", "label"}
ALLOWED = {"bark", "non_bark"}
FIELDS = ["source_path", "built_path", "label", "sha256",
          "dog_id", "session_id", "source", "notes"]


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", default="cozmo_bark_stage3/dataset/manifest_template.csv")
    parser.add_argument("--audio-root", default=".")
    parser.add_argument("--output", default="dataset_built")
    args = parser.parse_args(argv)

    manifest = Path(args.manifest).resolve()
    audio_root = Path(args.audio_root).resolve()
    output = Path(args.output).resolve()
    if not manifest.is_file():
        print(f"ERROR: manifest not found: {manifest}", file=sys.stderr)
        return 2
    try:
        with manifest.open(newline="", encoding="utf-8-sig") as handle:
            reader = csv.DictReader(handle)
            missing = REQUIRED - set(reader.fieldnames or [])
            if missing:
                raise ValueError(f"manifest missing columns: {sorted(missing)}")
            rows = list(reader)
    except (OSError, csv.Error, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if not rows:
        print("ERROR: manifest has no data rows; add labelled audio before building.", file=sys.stderr)
        return 2

    errors, copied, seen, destinations = [], [], set(), set()
    for line, row in enumerate(rows, start=2):
        rel = (row.get("path") or "").strip()
        label = (row.get("label") or "").strip().lower()
        if not rel:
            errors.append(f"line {line}: empty path")
            continue
        if label not in ALLOWED:
            errors.append(f"line {line}: label must be bark/non_bark")
            continue

        raw = Path(rel)
        src = (audio_root / raw).resolve() if not raw.is_absolute() else raw.resolve()
        if not raw.is_absolute() and not src.is_relative_to(audio_root):
            errors.append(f"line {line}: path escapes audio root: {rel}")
            continue
        if not src.is_file():
            errors.append(f"line {line}: missing audio file: {src}")
            continue
        if src.suffix.lower() not in {".wav", ".flac"}:
            errors.append(f"line {line}: unsupported audio extension: {src.suffix}")
            continue
        if src in seen:
            errors.append(f"line {line}: duplicate source path: {rel}")
            continue
        seen.add(src)

        digest = sha256(src)
        # Preserve a readable stem while preventing same-basename overwrites.
        safe_stem = "".join(c if c.isalnum() or c in "-_." else "_" for c in src.stem)[:60]
        filename = f"{safe_stem}_{digest[:10]}{src.suffix.lower()}"
        dst = output / label / filename
        if dst in destinations:
            errors.append(f"line {line}: output filename collision: {dst}")
            continue
        destinations.add(dst)
        copied.append((src, dst, {
            "source_path": rel, "built_path": str(dst.relative_to(output)),
            "label": label, "sha256": digest,
            "dog_id": row.get("dog_id", "") or "",
            "session_id": row.get("session_id", "") or "",
            "source": row.get("source", "") or "",
            "notes": row.get("notes", "") or "",
        }))

    if errors:
        print(f"Validation failed: {len(errors)} issue(s); no files copied.", file=sys.stderr)
        for error in errors:
            print("ERROR:", error, file=sys.stderr)
        return 2

    try:
        for src, dst, _ in copied:
            dst.parent.mkdir(parents=True, exist_ok=True)
            import shutil
            shutil.copy2(src, dst)
        output.mkdir(parents=True, exist_ok=True)
        with (output / "built_manifest.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(record for _, _, record in copied)
    except OSError as exc:
        print(f"ERROR: failed to write dataset: {exc}", file=sys.stderr)
        return 2

    print(f"Dataset built successfully: {len(copied)} clip(s) copied to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
