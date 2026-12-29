"""Maintainer checks on the published examples. No model calls or user files."""
import codecs
import importlib.util
import re
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PAGES = ("SKILL.md", "README.md", "CHANGELOG.md", "TEST-REPORT.md")
spec = importlib.util.spec_from_file_location("package", ROOT / "scripts" / "package.py")
package = importlib.util.module_from_spec(spec)
spec.loader.exec_module(package)


def blocks(markdown):
    return [m[2] for m in re.finditer(
        r"^(\x60{3,}|~{3,})text\n(.*?)\n\1$", markdown, re.MULTILINE | re.DOTALL
    )]


def verify_edits(original, copy, base, result, edits):
    """Verify synthetic UTF-8 examples with ordered (id, byte offset, before, after)."""
    if original != copy:
        raise ValueError("original copy differs")
    for data in (original, base, result):
        data.decode("utf-8", "strict")
    cursor = 0
    seen = set()
    expected = bytearray()
    for ident, at, before, after in edits:
        if not ident or ident in seen or at < cursor or at > len(base):
            raise ValueError("invalid location or id")
        if before == after or not base.startswith(before, at):
            raise ValueError("incorrect source range")
        base[cursor:at].decode("utf-8", "strict")
        before.decode("utf-8", "strict")
        after.decode("utf-8", "strict")
        expected.extend(base[cursor:at])
        expected.extend(after)
        cursor = at + len(before)
        seen.add(ident)
    expected.extend(base[cursor:])
    if result != expected:
        raise ValueError("unlisted changes")


class Review(unittest.TestCase):
    def test_entrypoint(self):
        text = (ROOT / "SKILL.md").read_text(encoding="utf8")
        start, meta, body = text.split("---\n", 2)
        self.assertEqual(start, "")
        self.assertIn("name: prompt-architect\n", meta)
        self.assertRegex(meta, r"(?m)^description: .{1,1024}$")
        self.assertRegex(meta, r'(?m)^metadata:\n  version: "1\.1"$')
        for label in ("v1.1", "已采纳稿", "BOM", "证据不足", "退化", "未实测"):
            self.assertIn(label, body)

    def test_relative_links_and_versions(self):
        for p in PAGES:
            text = (ROOT / p).read_bytes().decode("utf8")
            self.assertIn("v1.1", text)
            self.assertNotIn("\ufffd", text)
            for link in re.findall(r"\]\(([^)#]+\.md)\)", text):
                self.assertIn(link, PAGES, p)
                self.assertTrue((ROOT / link).is_file())

    def test_readme_original_and_single_replacement(self):
        prompt, old, new = blocks((ROOT / "README.md").read_text(encoding="utf8"))[:3]
        original = prompt.split("【原文开始】\n")[1].split("\n【原文结束】")[0].encode()
        start = original.index(b"\n") + 1
        verify_edits(original, old.encode(), original, new.encode(), [
            (1, start, "输出格式为一段文字。".encode(),
             "输出格式为编号列表，每个问题单独一行。".encode())])
        self.assertTrue(new.endswith("{{客户来信}}"))

    def test_historical_comparison(self):
        records = blocks((ROOT / "TEST-REPORT.md").read_text(encoding="utf8"))
        sample, first, second = records[:3]
        self.assertIn(first, sample)
        self.assertEqual(first.count("？"), 3)
        self.assertEqual(second.splitlines(), [
            f"{i}. {s}？" for i, s in enumerate(first.split("？")[:-1], 1)])

    def test_selected_duplicate_preserves_mixed_bytes(self):
        prefix = codecs.BOM_UTF8 + "cafe\u0301 🧑‍💻 العربية\t  \r\n".encode()
        suffix = b"~~~~md\n~~~yaml\nx: '{{x}}'\n~~~\n~~~~\r\n| A\\|B |  "
        old = prefix + b"\tA\n\tA\r\n" + suffix
        new = prefix + b"\tA\n\tB\r\n" + suffix
        edits = [(1, old.rindex(b"\tA") + 1, b"A", b"B")]
        verify_edits(old, old, old, new, edits)
        for broken in (new[3:], new.rstrip(), new + b"\n", new.replace(b"\r\n", b"\n"),
                       new.replace(b"\t", b" "), new.replace(b"A\\|", b"A|"),
                       new.replace("e\u0301".encode(), "é".encode()), new.replace(b"{{x}}", b"x")):
            with self.assertRaises(ValueError):
                verify_edits(old, old, old, broken, edits)

    def test_selected_only_then_cumulative(self):
        original = b"note\n4\nnote\nend"
        accepted = b"note\n5\nnote\nend"
        final = b"note\n5\nend"
        date = ("01", 5, b"4", b"5")
        drop = ("02", 7, b"note\n", b"")
        add = ("03", len(original), b"", b"\nack")
        verify_edits(original, original, original, final + b"\nack", [date, drop, add])
        verify_edits(original, original, original, accepted, [date])
        verify_edits(original, original, accepted, final, [drop])
        verify_edits(original, original, original, final, [date, drop])
        for wrong in (b"note\n4\nend", b"5\nnote\nend", final + b"\nack"):
            with self.assertRaises(ValueError):
                verify_edits(original, original, accepted, wrong, [drop])

    def test_bad_reference_or_edit(self):
        x = b"same"
        edit = (1, 0, b"s", b"S")
        for original, edits in [(b"some", []), (x, [edit, edit]), (x, [edit, (2, 0, b"", b"!")]),
                                (x, [(1, 0, b"m", b"M")]), (x, [(1, 5, b"", b"x")]),
                                (x, [(1, 0, b"s", b"s")]), (b"\xff", [])]:
            with self.assertRaises(ValueError):
                verify_edits(original, x, x, x, edits)
        with self.assertRaises(UnicodeDecodeError):
            verify_edits(b"\xff", b"\xff", x, x, [])

    def test_unchanged_and_truncation(self):
        x = b"{{start}}\r\n" + b"unchanged\n" * 12000 + b"{{end}}"
        verify_edits(x, x, x, x, [])
        with self.assertRaises(ValueError):
            verify_edits(x, x, x, x[:-1], [])

    def test_license_and_notice_in_both_archives(self):
        license_bytes = (ROOT / "LICENSE").read_bytes()
        notice = b"Required Notice: Copyright (c) 2026 misakadengdeng"
        self.assertIn(b"PolyForm Noncommercial License 1.0.0", license_bytes)
        self.assertIn(notice, license_bytes.splitlines())
        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "build"
            package.build(dest)
            for kind in ("skill", "source"):
                with zipfile.ZipFile(dest / f"{package.NAME}-{package.VERSION}-{kind}.zip") as archive:
                    self.assertEqual(archive.read(f"{package.NAME}/LICENSE"), license_bytes)
                    readme = archive.read(f"{package.NAME}/README.md")
                    self.assertIn(notice, readme.splitlines())

    def test_package_rejects_linked_source(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "source"
            root.mkdir()
            outside = Path(tmp) / "unrelated.txt"
            outside.write_text("synthetic sample", encoding="utf8")
            try:
                (root / "SKILL.md").hardlink_to(outside)
            except OSError as exc:
                self.skipTest(f"Hard links unavailable: {exc}")
            target = Path(tmp) / "build"
            with patch.object(package, "ROOT", root), self.assertRaisesRegex(ValueError, "SKILL.md"):
                package.build(target)
            self.assertFalse(target.exists())

    def test_package_rejects_version_in_comment(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp) / "source"
            for rel in package.RUNTIME + package.EXTRA:
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_bytes(b"fixture")
            (root / "SKILL.md").write_bytes(
                b'---\nname: prompt-architect\nmetadata:\n  version: "9.9" # version: "1.1"\n---\n'
            )
            target = Path(tmp) / "build"
            with patch.object(package, "ROOT", root), self.assertRaisesRegex(ValueError, "version"):
                package.build(target)
            self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
