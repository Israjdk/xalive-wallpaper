"""Tests for the dpkg-deb-free Debian package builder."""

import hashlib
import importlib.util
import io
import tarfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    'xalive_build_deb', PROJECT_ROOT / 'packaging' / 'build_deb.py'
)
build_deb = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build_deb)


def _read_ar(data: bytes) -> tuple[list[str], dict[str, bytes]]:
    assert data.startswith(b'!<arch>\n')
    offset = 8
    order = []
    members = {}
    while offset < len(data):
        header = data[offset : offset + 60]
        name = header[:16].decode('ascii').strip().rstrip('/')
        size = int(header[48:58].decode('ascii').strip())
        members[name] = data[offset + 60 : offset + 60 + size]
        order.append(name)
        offset += 60 + size + size % 2
    return order, members


def _tar_members(payload: bytes) -> tuple[list[str], dict[str, tarfile.TarInfo]]:
    with tarfile.open(fileobj=io.BytesIO(payload), mode='r:xz') as tar:
        members = {member.name: member for member in tar.getmembers()}
    return list(members), members


def test_deb_layout_matches_dpkg_deb(tmp_path):
    staged = tmp_path / 'staged'
    debian = staged / 'DEBIAN'
    debian.mkdir(parents=True)
    (debian / 'control').write_text(
        'Package: xalive\nVersion: 1.4.0\nArchitecture: all\n', encoding='utf-8'
    )
    binary = staged / 'usr' / 'bin' / 'xalive'
    binary.parent.mkdir(parents=True)
    binary.write_text('#!/bin/sh\n', encoding='utf-8')
    binary.chmod(0o755)

    output = tmp_path / 'xalive_1.4.0_all.deb'
    build_deb.build(staged, output, tmp_path / 'work')

    order, members = _read_ar(output.read_bytes())
    assert order == ['debian-binary', 'control.tar.xz', 'data.tar.xz']
    assert members['debian-binary'] == b'2.0\n'

    control_names, _ = _tar_members(members['control.tar.xz'])
    assert control_names == ['control', 'md5sums']

    data_names, data_members = _tar_members(members['data.tar.xz'])
    assert 'usr/bin/xalive' in data_names
    assert all(name.startswith('usr/') for name in data_names)
    assert data_members['usr/bin/xalive'].mode == 0o755
    assert data_members['usr/bin/xalive'].uid == 0
    assert data_members['usr/bin/xalive'].gid == 0

    with tarfile.open(fileobj=io.BytesIO(members['control.tar.xz']), mode='r:xz') as tar:
        md5sums = tar.extractfile('md5sums').read().decode('utf-8')
    digest = hashlib.md5(b'#!/bin/sh\n').hexdigest()
    assert f'{digest}  usr/bin/xalive' in md5sums
