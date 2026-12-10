"""Install or verify the pinned Direct3D V3 image encoder in the Studio models directory."""

import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from component_install_state import license_state
from installer.setup import digest, fetch
from studio_workspace import write

MANIFEST = Path(__file__).with_name('direct3d-dino-manifest.json')
DIRECTORY = 'direct3d-v3/image_encoder'
FILES = {'LICENSE.md', 'config.json', 'preprocessor_config.json', 'model.safetensors'}


def _manifest():
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    entries = manifest['files']
    if (manifest['schema'] != 1 or manifest['directory'] != DIRECTORY
            or {entry['name'] for entry in entries} != FILES or len(entries) != len(FILES)
            or not all(type(entry['bytes']) is int and entry['bytes'] > 0
                       and re.fullmatch('[a-f0-9]{64}', entry['sha256']) for entry in entries)):
        raise ValueError('The Direct3D DINOv3 encoder manifest is invalid.')
    return manifest


def _receipt(manifest):
    return dict(schema=1, component='direct3d-v3/image_encoder', upstream=manifest['upstream'],
                upstream_revision=manifest['upstream_revision'], files=manifest['files'])


def verify_direct3d_dino(root):
    """Verify all bytes offline, including the complete accompanying Meta agreement."""
    manifest = _manifest()
    directory = Path(root) / 'models' / DIRECTORY
    for entry in manifest['files']:
        target = directory / entry['name']
        if not target.is_file() or target.stat().st_size != entry['bytes'] or digest(target) != entry['sha256']:
            raise RuntimeError(f'Missing or unverified Direct3D DINOv3 file: {target}')
    return _receipt(manifest)


def ensure_direct3d_dino(root, *, accept_license=False):
    """Reuse verified local files, downloading any missing file with Studio resume support."""
    root = Path(root).resolve()
    manifest = _manifest()
    directory = root / 'models' / DIRECTORY
    if all((directory / entry['name']).is_file() for entry in manifest['files']):
        return verify_direct3d_dino(root)
    if not accept_license and license_state(root, ['dinov3'])['accepted'] is not True:
        raise RuntimeError('Read licenses/DINOv3-LICENSE.md and accept the DINOv3 agreement before downloading.')
    repo, revision = manifest['repository'], manifest['revision']
    if (not re.fullmatch(r'[\w.-]+/[\w.-]+', repo or '') or not re.fullmatch('[a-f0-9]{40}', revision or '')):
        raise RuntimeError('A verified public download revision for the Direct3D DINOv3 encoder is required.')
    for entry in manifest['files']:
        url = f"https://huggingface.co/{repo}/resolve/{revision}/{DIRECTORY}/{entry['name']}"
        fetch(dict(entry, url=url), directory / entry['name'], root=root)
    return _receipt(manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--verify-only', action='store_true', help='Check installed files offline.')
    parser.add_argument('--accept-dinov3-license', action='store_true')
    parser.add_argument('--receipt', type=Path, help='Write a JSON receipt after all SHA-256 checks pass.')
    args = parser.parse_args()
    receipt = (verify_direct3d_dino(args.root) if args.verify_only else
               ensure_direct3d_dino(args.root, accept_license=args.accept_dinov3_license))
    if args.receipt:
        write(args.receipt, receipt)
    print(json.dumps(receipt, indent=2))


if __name__ == '__main__':
    main()
