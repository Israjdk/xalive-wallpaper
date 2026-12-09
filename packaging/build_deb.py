#!/usr/bin/env python3
"""Assemble a Debian package without dpkg-deb.

Used on non-Debian build hosts (for example Arch) where dpkg-deb is not
available. The output matches the layout produced by `dpkg-deb --build -Zxz`:
an ar archive with debian-binary, control.tar.xz and data.tar.xz members.

Usage: build_deb.py <staged-tree> <output.deb>
"""

from __future__ import annotations

import hashlib
import sys
import tarfile
import tempfile
from pathlib import Path


def _tarinfo(tar: tarfile.TarFile, path: Path, arcname: str) -> tarfile.TarInfo:
    info = tar.gettarinfo(str(path), arcname=arcname)
    info.uid = 0
    info.gid = 0
    info.uname = 'root'
    info.gname = 'root'
    if info.isdir():
        info.mode = 0o755
    return info


def _add_path(tar: tarfile.TarFile, path: Path, arcname: str) -> None:
    info = _tarinfo(tar, path, arcname)
    if info.isreg():
        with path.open('rb') as handle:
            tar.addfile(info, handle)
    else:
        tar.addfile(info)


def _add_tree(tar: tarfile.TarFile, tree: Path, root: Path) -> None:
    for path in sorted(tree.rglob('*'), key=lambda item: item.relative_to(root).as_posix()):
        _add_path(tar, path, path.relative_to(root).as_posix())


def _write_md5sums(debian_dir: Path, tree: Path, root: Path) -> Path:
    lines = []
    for path in sorted(tree.rglob('*'), key=lambda item: item.relative_to(root).as_posix()):
        if not path.is_file() or path.is_symlink():
            continue
        digest = hashlib.md5(path.read_bytes()).hexdigest()
        lines.append(f'{digest}  {path.relative_to(root).as_posix()}\n')
    md5sums = debian_dir / 'md5sums'
    md5sums.write_text(''.join(lines), encoding='utf-8')
    return md5sums


def _tar_xz(output: Path, entries: list[tuple[Path, str]]) -> bytes:
    with tarfile.open(output, 'w:xz', format=tarfile.GNU_FORMAT) as tar:
        for path, arcname in entries:
            _add_path(tar, path, arcname)
    return output.read_bytes()


def _ar_member(name: str, data: bytes) -> bytes:
    header = (
        f'{name + "/":<16}'
        f'{"0":<12}'
        f'{"0":<6}'
        f'{"0":<6}'
        f'{"644":<8}'
        f'{len(data):<10}'
        '`\n'
    ).encode('ascii')
    if len(header) != 60:
        raise ValueError(f'invalid ar header length: {len(header)}')
    payload = data if len(data) % 2 == 0 else data + b'\n'
    return header + payload


def build(staged: Path, output: Path, work: Path) -> None:
    work.mkdir(parents=True, exist_ok=True)
    debian_dir = staged / 'DEBIAN'
    md5sums = _write_md5sums(debian_dir, staged / 'usr', staged)
    (work / 'debian-binary').write_text('2.0\n', encoding='ascii')

    control_tar = _tar_xz(
        work / 'control.tar.xz',
        [(debian_dir / 'control', 'control'), (md5sums, 'md5sums')],
    )
    with tarfile.open(work / 'data.tar.xz', 'w:xz', format=tarfile.GNU_FORMAT) as tar:
        _add_tree(tar, staged / 'usr', staged)

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('wb') as handle:
        handle.write(b'!<arch>\n')
        handle.write(_ar_member('debian-binary', (work / 'debian-binary').read_bytes()))
        handle.write(_ar_member('control.tar.xz', control_tar))
        handle.write(_ar_member('data.tar.xz', (work / 'data.tar.xz').read_bytes()))


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        sys.stderr.write(__doc__.strip() + '\n')
        return 2
    staged = Path(argv[1])
    output = Path(argv[2])
    with tempfile.TemporaryDirectory() as temporary:
        build(staged, output, Path(temporary))
    sys.stdout.write(f'Built {output}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
