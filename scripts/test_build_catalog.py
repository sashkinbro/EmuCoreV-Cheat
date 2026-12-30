import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_catalog
import validate_catalog


class BuildCatalogTests(unittest.TestCase):
    def test_pack_digest_uses_lf_canonical_bytes(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            pack = Path(temporary_directory) / "PCSA00008.psv"
            pack.write_bytes(
                b"# Title: Example\r\n"
                b"# Region: US\r"
                b"# Version: 1.00\n"
                b"_V0 Test\r\n"
                b"$0200 81000000 00000001\r"
            )

            entry = build_catalog.build_entry(pack, "PCSA00008", "")

        expected = hashlib.sha256(
            b"# Title: Example\n"
            b"# Region: US\n"
            b"# Version: 1.00\n"
            b"_V0 Test\n"
            b"$0200 81000000 00000001\n"
        ).hexdigest()
        self.assertEqual(expected, entry["sha256"])

    def test_normalizer_handles_crlf_lf_and_cr(self):
        self.assertEqual(
            b"one\ntwo\nthree\n",
            build_catalog.canonical_pack_bytes(b"one\r\ntwo\nthree\r"),
        )

    def test_catalog_json_writer_keeps_lf_on_windows(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output = Path(temporary_directory) / "catalog.json"
            build_catalog.write_json(output, {"entryCount": 1})

            self.assertEqual(b'{\n  "entryCount": 1\n}\n', output.read_bytes())

    def test_pack_count_accepts_empty_name_when_code_is_valid(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            pack = Path(temporary_directory) / "PCSA00008.psv"
            pack.write_bytes(b"_V0\n$0000 00000000 00000000\n_V1 Named\n")

            _, block_count = build_catalog.parse_pack(pack)

        self.assertEqual(1, block_count)

    def test_pack_block_count_only_includes_native_parseable_code_blocks(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            pack = Path(temporary_directory) / "PCSA00008.psv"
            pack.write_bytes(
                b"_V0 Valid code with ignored trailing token\n"
                b"$0200 81000000 00000001 extra\n"
                b"_V1 Two-token shorthand is not accepted natively\n"
                b"$0200 81000000\n"
                b"_V0 Invalid hex is dropped\n"
                b"$02OO 81000004 00000001\n"
                b"_V1 Oversized control word is dropped\n"
                b"$10000 81000008 00000001\n"
                b"_V0 No code line\n"
            )

            _, block_count = build_catalog.parse_pack(pack)

        self.assertEqual(1, block_count)

    def _entry(self, text, name="PCSA00008.psv", variant="", **more):
        with tempfile.TemporaryDirectory() as temporary_directory:
            pack = Path(temporary_directory) / name
            pack.write_bytes(text.encode("utf-8"))
            return build_catalog.build_entry(pack, "PCSA00008", variant, **more)

    def test_comments_between_cheats_do_not_change_the_header(self):
        entry = self._entry(
            "# Title: Game\n# Version: 1.02\n# Code Author: A\n# Additional Authors: B, C\n"
            "_V0 One\n$0200 81000000 00000001\n# Version: 9.99\n# Title: Wrong\n_V0 Two\n$0200 81000004 00000001\n"
        )
        self.assertEqual(("Game", "1.02", "A, B, C", 2),
                         (entry["title"], entry["version"], entry["authors"], entry["blockCount"]))

    def test_version_variant_keeps_the_title_and_placeholders_are_no_version(self):
        text = "# Title: Game\n# Version: #.##\n_V0 One\n$0200 81000000 00000001\n"
        self.assertEqual(("Game", ""), tuple(self._entry(text, variant="v100")[key] for key in ("title", "version")))
        self.assertEqual("Game (MP)", self._entry(text, variant="mp")["title"])

    def test_entry_names_every_source_and_links_the_first(self):
        sources = {"a": {"name": "First", "url": "https://github.com/x/y", "commit": "c1"},
                   "b": {"name": "Second", "url": "https://github.com/z/w", "commit": "c2"}}
        entry = self._entry("_V0 One\n$0200 81000000 00000001\n", sources=sources,
                            origins=[{"source": "a", "path": "db/A (Mai).psv"}, {"source": "b", "path": "b.psv"}])
        self.assertEqual("First, Second", entry["sourceName"])
        self.assertEqual("https://github.com/x/y/blob/c1/db/A%20%28Mai%29.psv", entry["sourceUrl"])

    def test_the_same_cheat_twice_is_found_and_headings_may_repeat(self):
        text = ("_V0 ----\n$0000 00000000 00000000\n_V0 Gold\n$0200 81000000 00000001\n_V0 ----\n"
                "$0000 00000000 00000000\n_V0 Gold\n$0200 81000004 00000001\n")
        self.assertEqual([], validate_catalog.repeated_cheats(text))
        self.assertEqual(["Gold"], validate_catalog.repeated_cheats(text + "_V0 Gold\n$0200  81000000 00000001\n"))


if __name__ == "__main__":
    unittest.main()
