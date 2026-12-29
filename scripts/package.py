"""Build private review copies. The Skill includes four Markdown files and the license."""
import argparse
import hashlib
import re
import stat
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ('SKILL.md', 'README.md', 'CHANGELOG.md', 'TEST-REPORT.md', 'LICENSE')
REVIEW = ('AUDIT-REPORT', 'FINDINGS', 'FIXES', 'TEST-RESULTS', 'RELEASE-CHECKLIST')
EXTRA = ('scripts/package.py', 'tests/test_review.py') + tuple(f'audit/{n}.md' for n in REVIEW)
NAME = 'prompt-architect'
VERSION = '1.1'


def build(destination):
    entries = {}
    for rel in RUNTIME + EXTRA:
        path = ROOT / rel
        if (not path.is_file() or path.is_symlink() or path.resolve() != path
                or path.stat().st_nlink > 1):
            raise ValueError(f'Expected an unlinked regular source file: {rel}')
        data = path.read_bytes()
        if not data.decode('utf8').strip():
            raise ValueError(f'Empty file: {rel}')
        entries[rel] = data
    # Check this project's fixed header, never a comment or example in the body.
    lines = entries['SKILL.md'].decode('utf8').splitlines()
    if lines[0] != '---' or '---' not in lines[1:]:
        raise ValueError('Missing Skill header')
    header = lines[1:lines.index('---', 1)]
    fields = [line for line in header if re.match(r'^\s*(?:name|metadata|version)\s*:', line)]
    if fields != [f'name: {NAME}', 'metadata:', f'  version: "{VERSION}"']:
        raise ValueError('Skill name or version mismatch')
    destination.mkdir(parents=True, exist_ok=False)
    sums = []
    for kind, paths in [('skill', RUNTIME), ('source', RUNTIME + EXTRA)]:
        target = destination / f'{NAME}-{VERSION}-{kind}.zip'
        expected = {f'{NAME}/{k}': entries[k] for k in sorted(paths)}
        with zipfile.ZipFile(target, 'x') as archive:
            for name, data in expected.items():
                member = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
                member.create_system = 3
                member.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(member, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        with zipfile.ZipFile(target) as archive:
            if (archive.namelist() != list(expected) or archive.testzip() is not None
                    or any(archive.read(k) != v for k, v in expected.items())):
                raise ValueError(f'Archive verification failed: {kind}')
        sums.append(f'{hashlib.sha256(target.read_bytes()).hexdigest()}  {target.name}\n')
        print(f'{kind}: {len(expected)} entries verified')
    with (destination / 'SHA256SUMS').open('x', encoding='utf8', newline='\n') as f:
        f.writelines(sums)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path, help='New directory for both ZIP files')
    build(parser.parse_args().destination)
