"""Stage an allowlisted runtime and package with the official Dify CLI."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
FILES = ('manifest.yaml','main.py','pyproject.toml','uv.lock','requirements.txt','README.md','README.ru.md','PRIVACY.md','LICENSE')
DIRS = ('engine','provider','tools','_assets')


def offline_wheels(folder):
    """Accept only wheel bytes already pinned by the project's lockfile."""
    locked = tomllib.loads((ROOT/'uv.lock').read_text())
    hashes = {wheel['url'].rsplit('/', 1)[-1]: wheel['hash'].removeprefix('sha256:')
              for package in locked['package'] for wheel in package.get('wheels', [])}
    wheels = sorted(folder.glob('*.whl'))
    if not wheels:
        raise ValueError('Offline wheelhouse must contain pinned .whl files')
    for wheel in wheels:
        if hashes.get(wheel.name) != hashlib.sha256(wheel.read_bytes()).hexdigest():
            raise ValueError(f'Wheel does not match uv.lock: {wheel.name}')
    return wheels


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cli', default='dify')
    parser.add_argument('--offline-wheels', type=Path,
                        help='Bundle a complete Linux/Python 3.12 wheelhouse matching uv.lock')
    args=parser.parse_args()
    version=tomllib.loads((ROOT/'pyproject.toml').read_text())['project']['version']
    wheels=offline_wheels(args.offline_wheels) if args.offline_wheels is not None else None
    suffix='.offline' if wheels is not None else ''
    destination=ROOT/f'dist/docling-remote-{version}{suffix}.difypkg'
    destination.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='docling-remote-package-') as folder:
        stage=Path(folder)/'plugin';stage.mkdir()
        for name in FILES:
            # Without pyproject.toml the daemon selects uv pip install -r requirements.txt.
            if wheels is not None and name in ('pyproject.toml','uv.lock'):
                continue
            shutil.copy2(ROOT/name,stage/name)
        for name in DIRS:
            shutil.copytree(ROOT/name,stage/name,ignore=shutil.ignore_patterns('__pycache__','*.pyc','.DS_Store'))
        if wheels is not None:
            (stage/'wheels').mkdir()
            for wheel in wheels:shutil.copy2(wheel,stage/'wheels'/wheel.name)
            requirements=stage/'requirements.txt'
            requirements.write_text('--no-index\n--find-links ./wheels\n'+requirements.read_text())
        subprocess.run([args.cli,'plugin','package',str(stage),'-o',str(destination)],check=True)
    with zipfile.ZipFile(destination) as package:
        for name in package.namelist():
            if any(part in name.split('/') for part in ('.env','.git','.venv','.cache','__pycache__','tests','scripts','docs')):
                raise RuntimeError(f'Unexpected package member: {name}')
    digest=hashlib.sha256(destination.read_bytes()).hexdigest()
    sums=f'docling-remote-{version}.offline.SHA256SUMS' if wheels is not None else 'SHA256SUMS'
    (destination.parent/sums).write_text(f'{digest}  {destination.name}\n')
    print(f'Built {destination.name}: {destination.stat().st_size} bytes, SHA256 {digest}')


if __name__=='__main__':main()
