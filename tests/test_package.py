import hashlib
from pathlib import Path
import sys
import zipfile

import pytest

from scripts import package


@pytest.fixture
def package_project(tmp_path, monkeypatch):
    root = tmp_path / 'project'
    root.mkdir()
    for name in package.FILES:
        (root / name).write_text('runtime content\n')
    (root / 'pyproject.toml').write_text('[project]\nversion = "0.1.5"\n')
    (root / 'requirements.txt').write_text('example==1.0\n')
    for name in package.DIRS:
        (root / name).mkdir()
        (root / name / 'runtime.txt').write_text('runtime content\n')
    (root / '.env').write_text('private fixture\n')
    wheelhouse = tmp_path / 'wheelhouse'
    wheelhouse.mkdir()
    wheel = wheelhouse / 'example-1.0-py3-none-any.whl'
    wheel.write_bytes(b'locked wheel fixture')
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    (root / 'uv.lock').write_text(
        '[[package]]\nname = "example"\nversion = "1.0"\n'
        f'wheels = [{{url = "https://example.invalid/{wheel.name}", hash = "sha256:{digest}"}}]\n'
    )
    monkeypatch.setattr(package, 'ROOT', root)
    return root, wheelhouse, wheel


@pytest.mark.parametrize('offline', [False, True])
def test_package_dependency_mode_and_allowlist(package_project, monkeypatch, offline):
    root, wheelhouse, wheel = package_project
    (root / 'dist').mkdir()
    sums = root / 'dist/SHA256SUMS'
    sums.write_text('normal package checksum\n')
    def cli(command, check):
        assert command[:3] == ['dify', 'plugin', 'package']
        assert check is True
        stage = Path(command[3])
        with zipfile.ZipFile(command[5], 'w') as archive:
            for path in stage.rglob('*'):
                if path.is_file():
                    archive.write(path, path.relative_to(stage))
    monkeypatch.setattr(package.subprocess, 'run', cli)
    args = ['package.py'] + (['--offline-wheels', str(wheelhouse)] if offline else [])
    monkeypatch.setattr(sys, 'argv', args)
    package.main()
    suffix = '.offline' if offline else ''
    path = root / f'dist/docling-remote-0.1.5{suffix}.difypkg'
    with zipfile.ZipFile(path) as archive:
        assert '.env' not in archive.namelist()
        assert ('pyproject.toml' in archive.namelist()) is not offline
        assert ('uv.lock' in archive.namelist()) is not offline
        expected = (root / 'requirements.txt').read_bytes()
        if offline:
            expected = b'--no-index\n--find-links ./wheels\n' + expected
            assert archive.read(f'wheels/{wheel.name}') == wheel.read_bytes()
            assert sums.read_text() == 'normal package checksum\n'
        assert archive.read('requirements.txt') == expected
    assert (root / 'requirements.txt').read_text() == 'example==1.0\n'


@pytest.mark.parametrize('invalid', ['empty', 'modified', 'unlocked'])
def test_offline_wheelhouse_rejects_untrusted_content(package_project, invalid):
    _, wheelhouse, wheel = package_project
    if invalid == 'empty':
        wheel.unlink()
    elif invalid == 'modified':
        wheel.write_bytes(b'changed wheel bytes')
    else:
        wheel.rename(wheelhouse / 'unexpected-1.0-py3-none-any.whl')
    with pytest.raises(ValueError):
        package.offline_wheels(wheelhouse)
