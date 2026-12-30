#!/usr/bin/env python3
"""Build the EmuCoreV cheat catalog from the .psv packs in files/.

The catalog is consumed by the EmuCoreV Android app from
https://raw.githubusercontent.com/sashkinbro/EmuCoreV-Cheat/main/cheats.json

Requires Python 3.10+ and no third-party packages.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

REPO = "sashkinbro/EmuCoreV-Cheat"
BRANCH = "main"
DEFAULT_SOURCE = "vitacheat-db"

TITLE_ID_RE = re.compile(r"^[A-Z]{4}\d{5}$")
PACK_NAME_RE = re.compile(r"^([A-Za-z]{4}\d{5})(?:[-_](.+))?$")
BLOCK_RE = re.compile(r"^_V[01]", re.IGNORECASE)
HEADER_RE = re.compile(r"^#\s*([^:]+):\s*(.*)$")


def canonical_pack_bytes(data: bytes) -> bytes:
    """Return the LF representation used by GitHub's published pack files."""
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def write_json(path: Path, value: dict) -> None:
    """Write generated metadata with stable LF line endings on every OS."""
    content = json.dumps(value, indent=2) + "\n"
    path.write_bytes(content.encode("utf-8"))


def load_sources(root: Path) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    """Return the sources by id and, for every pack, where its cheats came from."""
    sources = json.loads((root / "sources.json").read_text(encoding="utf-8"))["sources"]
    packs = json.loads((root / "pack-sources.json").read_text(encoding="utf-8"))
    return {source["id"]: source for source in sources}, packs


def _version_text(value: str) -> str:
    """A placeholder such as `???` or `#.##` is no version."""
    return value if re.search(r"\d|latest", value, re.IGNORECASE) else ""


def _parse_hex(token: str) -> int | None:
    if token.startswith("$"):
        token = token[1:]
    elif token.lower().startswith("0x"):
        token = token[2:]
    if not token or len(token) > 8 or not re.fullmatch(r"[0-9a-fA-F]+", token):
        return None
    return int(token, 16)


def _is_native_code_line(line: str) -> bool:
    """Match Vita3K parser.cpp's `$XXXX AAAAAAAA BBBBBBBB` acceptance."""
    if not line.startswith("$"):
        return False
    tokens = line.split()
    if len(tokens) < 3:
        return False
    control = _parse_hex(tokens[0])
    first = _parse_hex(tokens[1])
    second = _parse_hex(tokens[2])
    return control is not None and control <= 0xFFFF and first is not None and second is not None


def parse_pack(path: Path) -> tuple[dict[str, str], int]:
    meta: dict[str, str] = {}
    blocks = 0
    current_declaration = False
    current_block_has_code = False
    in_header = True
    with path.open("r", encoding="utf-8-sig", errors="replace") as handle:
        for raw in handle:
            line = raw.strip()
            if line.startswith("#"):
                match = HEADER_RE.match(line)
                # Comments between the cheats are notes of their authors, not the header.
                if match and in_header:
                    meta[match.group(1).strip().lower()] = match.group(2).strip()
                continue
            if BLOCK_RE.match(line):
                in_header = False
                if current_declaration and current_block_has_code:
                    blocks += 1
                current_declaration = True
                current_block_has_code = False
                continue
            if current_declaration and _is_native_code_line(line):
                current_block_has_code = True
    if current_declaration and current_block_has_code:
        blocks += 1
    return meta, blocks


def build_entry(
    path: Path,
    title_id: str,
    variant: str,
    sources: dict[str, dict] | None = None,
    origins: list[dict] | None = None,
) -> dict:
    meta, blocks = parse_pack(path)
    data = canonical_pack_bytes(path.read_bytes())
    title = meta.get("title", title_id)
    # `-v100` and `-other` packs differ by the game version, which the entry states itself.
    if variant and not re.fullmatch(r"v\d[\d-]*|other", variant, re.IGNORECASE):
        title = f"{title} ({variant.upper()})"
    authors = [meta.get("code author", meta.get("credits", "")), meta.get("additional authors", "")]
    known = [(sources or {}).get(origin["source"], {}) for origin in origins or []]
    source_url = ""
    if origins and known[0]:
        source_url = f"{known[0]['url']}/blob/{known[0]['commit']}/{quote(origins[0]['path'])}"
    return {
        "id": f"vitacheat-{path.stem.lower().replace('_', '-')}",
        "titleId": title_id,
        "title": title,
        "region": meta.get("region", ""),
        "version": _version_text(meta.get("version", "")),
        "authors": ", ".join(author for author in authors if author),
        "description": meta.get("note", meta.get("type", "")),
        "blockCount": blocks,
        "packPath": f"files/{path.name}",
        "sha256": hashlib.sha256(data).hexdigest(),
        "downloadUrl": f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/files/{path.name}",
        "sourceUrl": source_url,
        "sourceName": ", ".join(source["name"] for source in known if source),
        "license": "See LICENSES/NOTICE.txt",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", default="files", help="directory holding the .psv packs")
    parser.add_argument("--output", default="cheats.json", help="catalog to write")
    parser.add_argument("--report", default="build-report.json", help="build report to write")
    args = parser.parse_args()

    files_dir = Path(args.files)
    if not files_dir.is_dir():
        parser.error(f"pack directory not found: {files_dir}")

    sources, pack_sources = load_sources(files_dir.resolve().parent)
    entries: list[dict] = []
    skipped: list[dict] = []
    seen: set[str] = set()

    for path in sorted(files_dir.glob("*.psv")):
        match = PACK_NAME_RE.match(path.stem)
        if not match:
            skipped.append({"file": path.name, "reason": "invalid title id"})
            continue

        title_id = match.group(1).upper()
        variant = match.group(2) or ""
        if title_id in seen and not variant:
            skipped.append({"file": path.name, "reason": "duplicate title id"})
            continue

        entry = build_entry(path, title_id, variant, sources, pack_sources.get(path.name))
        if entry["blockCount"] == 0:
            skipped.append({"file": path.name, "reason": "no _V0/_V1 cheat blocks"})
            continue

        if not variant:
            seen.add(title_id)
        entries.append(entry)

    # The plain pack of a game comes before its variants.
    entries.sort(key=lambda entry: (entry["titleId"], "-" in entry["packPath"], entry["packPath"]))
    generated_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    catalog = {
        "schemaVersion": 1,
        "generatedAt": generated_at,
        "source": {
            "name": sources[DEFAULT_SOURCE]["name"],
            "url": sources[DEFAULT_SOURCE]["url"],
            "commit": sources[DEFAULT_SOURCE]["commit"],
        },
        "entryCount": len(entries),
        "blockCount": sum(entry["blockCount"] for entry in entries),
        "entries": entries,
    }

    write_json(Path(args.output), catalog)

    report = {
        "generatedAt": generated_at,
        "sourceCommits": {source_id: source["commit"] for source_id, source in sources.items()},
        "packCount": len(entries),
        "blockCount": catalog["blockCount"],
        "skipped": skipped,
    }
    write_json(Path(args.report), report)

    print(f"catalog: {len(entries)} packs, {catalog['blockCount']} blocks, {len(skipped)} skipped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
