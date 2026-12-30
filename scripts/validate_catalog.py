#!/usr/bin/env python3
"""Validate the EmuCoreV cheat catalog against the packs in files/.

Checks the catalog contract used by the Android client and verifies that every
entry matches the pack on disk byte for byte. Requires Python 3.10+.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

from build_catalog import BLOCK_RE, _is_native_code_line, canonical_pack_bytes, load_sources

TITLE_ID_RE = re.compile(r"^[A-Z]{4}\d{5}$")


def repeated_cheats(text: str) -> list[str]:
    """Names of cheats that stand twice in one pack with the same name and the same code."""
    blocks: list[tuple[str, list[str]]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if BLOCK_RE.match(line):
            blocks.append((line[3:].strip(), []))
        elif blocks and _is_native_code_line(line):
            blocks[-1][1].append(" ".join(line.upper().split()[:3]))
    seen: set[tuple[str, tuple[str, ...]]] = set()
    repeated = []
    for name, code in blocks:
        # Headings and notes carry a code of zeros only; they may repeat.
        if not any(re.search(r"[1-9A-F]", line) for line in code):
            continue
        key = (name.lower(), tuple(code))
        if key in seen:
            repeated.append(name)
        seen.add(key)
    return repeated


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", default="cheats.json")
    parser.add_argument("--files", default="files")
    args = parser.parse_args()

    problems: list[str] = []
    catalog_path = Path(args.catalog)
    if not catalog_path.is_file():
        print(f"error: catalog not found: {catalog_path}")
        return 1

    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    if catalog.get("schemaVersion") != 1:
        problems.append("schemaVersion must be 1")

    entries = catalog.get("entries")
    if not isinstance(entries, list) or not entries:
        problems.append("entries must be a non-empty array")
        entries = []

    try:
        sources, pack_sources = load_sources(Path(args.files).resolve().parent)
    except (OSError, ValueError, KeyError) as error:
        problems.append(f"sources cannot be read: {error}")
        sources, pack_sources = {}, {}
    ids: set[str] = set()
    pack_paths: set[str] = set()
    for entry in entries:
        entry_id = entry.get("id", "")
        title_id = entry.get("titleId", "")
        pack_path = entry.get("packPath", "")

        if not entry_id or entry_id in ids:
            problems.append(f"duplicate or empty id: {entry_id!r}")
        ids.add(entry_id)

        if not TITLE_ID_RE.match(title_id):
            problems.append(f"invalid titleId: {title_id!r}")

        if not entry.get("downloadUrl", "").startswith("https://"):
            problems.append(f"{title_id}: downloadUrl must be https")

        if entry.get("blockCount", 0) <= 0:
            problems.append(f"{title_id}: blockCount must be positive")

        pack_file = Path(args.files) / Path(pack_path).name
        if not pack_file.is_file():
            problems.append(f"{title_id}: pack missing on disk: {pack_file}")
            continue

        if pack_path in pack_paths:
            problems.append(f"{title_id}: duplicate packPath: {pack_path}")
        pack_paths.add(pack_path)

        origins = pack_sources.get(pack_file.name)
        if not origins or any(origin.get("source") not in sources for origin in origins):
            problems.append(f"{pack_file.name}: pack-sources.json does not say where it comes from")

        try:
            text = pack_file.read_bytes().decode("utf-8-sig")
        except UnicodeDecodeError:
            problems.append(f"{pack_file.name}: not UTF-8")
            continue
        for name in repeated_cheats(text):
            problems.append(f"{pack_file.name}: the cheat {name!r} stands there twice")

        digest = hashlib.sha256(canonical_pack_bytes(pack_file.read_bytes())).hexdigest()
        if entry.get("sha256") != digest:
            problems.append(f"{title_id}: sha256 mismatch")

        if entry.get("packPath") != f"files/{pack_file.name}":
            problems.append(f"{title_id}: packPath must be files/{pack_file.name}")

    on_disk = {f"files/{path.name}" for path in Path(args.files).glob("*.psv")}
    missing = on_disk - pack_paths
    if missing:
        problems.append(f"packs not in catalog: {', '.join(sorted(missing))}")

    unused = set(pack_sources) - {Path(path).name for path in on_disk}
    if unused:
        problems.append(f"pack-sources.json names missing packs: {', '.join(sorted(unused))}")

    if problems:
        for problem in problems:
            print(f"error: {problem}")
        return 1

    print(f"ok: {len(entries)} packs, {catalog.get('blockCount', 0)} blocks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
