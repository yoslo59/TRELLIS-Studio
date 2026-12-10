"""Install the Windows GGUF and UltraTex dependencies for the selected HD profiles."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from gpu_runtime import detect_windows_package_plan
from installer import install_native_game_geometry as geometry
from installer import install_native_high_detail as hd
from installer import install_native_ultratex as texture
from installer import native_workflow_python, pixal_hd_comfy_sources, setup
from installer.native_workflow_install_common import fetch_asset, install_packages, safe_path, verify_asset, write_json
from native_pixal3d import BIREFNET
from studio_model_assets import model_asset_path


def cuda_runtime(root, *, verify_only):
    """Prepare Workshop's existing CP311 environment without requesting generation weights."""
    root = Path(root).resolve(strict=True)
    if root != ROOT or os.name != 'nt':
        raise ValueError('Run the installed copy of this command on Windows.')
    python = safe_path(root, hd.PYTHON)
    probe = [python, '-B', root / 'gpu_runtime.py']
    if verify_only:
        subprocess.run(probe, cwd=root, check=True, timeout=180)
        return
    try:
        subprocess.run(probe, cwd=root, check=True, timeout=180)
        return
    except subprocess.CalledProcessError:
        pass
    _, plan_id, plan = detect_windows_package_plan(root)
    uv = safe_path(root, '.tools/uv/uv.exe')
    manifest = json.loads(setup.MANIFEST.read_text(encoding='utf-8'))
    setup.source('engine', manifest['sources']['engine'])
    setup.install_native_packages(uv, python, plan, plan_id)
    subprocess.run(probe, cwd=root, check=True, timeout=180)
    setup.record_venv_plan(plan_id)


def install_dino(root):
    # Older installs read the Foundation copy directly. Only the DINO archive
    # is needed on a new install; keep it in the model tree beside the GGUFs.
    config = safe_path(root, hd.CONFIG)
    target = hd.WEIGHTS / 'Trellis2/dinov3'
    if config.is_file():
        existing = json.loads(config.read_text(encoding='utf-8-sig'))
        if existing == hd._config():
            target = hd.DINO
        elif existing != hd._config(target):
            # hd.install verifies and preserves administrator-defined paths.
            return target
    elif safe_path(root, hd.DINO / 'model.safetensors').is_file():
        target = hd.DINO
    _, entries = hd._foundation_weights()
    directory = safe_path(root, target)
    missing = []
    for row in entries:
        final = safe_path(directory, Path(row['path']).name)
        if final.exists():
            verify_asset(final, row)
        else:
            missing.append((final, row))
    if missing:
        manifest = json.loads(setup.MANIFEST.read_text(encoding='utf-8'))
        archive_name, = {row['archive'] for row in entries}
        archive = next(asset for asset in manifest['assets'] if asset['path'] == archive_name)
        path = fetch_asset(root, archive, archive_name)
        directory.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix='.dino-', dir=directory) as work, ZipFile(path) as zipped:
            for final, row in missing:
                member = zipped.getinfo('dinov3/' + final.name)
                if member.file_size != row['bytes']:
                    raise ValueError(f'The DINO archive member has an unexpected size: {final.name}')
                pending = Path(work) / final.name
                with zipped.open(member) as source, pending.open('xb') as output:
                    shutil.copyfileobj(source, output, length=4 * 1024**2)
                verify_asset(pending, row)
            for final, row in missing:
                if final.exists():
                    verify_asset(final, row)
                else:
                    (Path(work) / final.name).rename(final)
    return target


def verify_mask(root, spec):
    import native_pixal3d

    paths = native_pixal3d._config('pixal3d', mask_only=True)
    for entry in spec['vision_sources']:
        verify_asset(safe_path(paths['birefnet'], entry['filename']), entry)
    weight = next(entry for entry in spec['weights'] if entry['path'] == BIREFNET)
    verify_asset(safe_path(paths['weights'], BIREFNET), weight)
    command = ('import sys; sys.path[:0] = [*sys.argv[3:], sys.argv[1]]; '
               'from native_game_asset import _namespace_module; '
               'from safetensors.torch import load_file; '
               'assert _namespace_module("studio_birefnet_probe", sys.argv[2], "birefnet").BiRefNet')
    subprocess.run([paths['python'], '-I', '-B', '-c', command, root, paths['birefnet'], *reversed(paths['dependencies'])],
                   cwd=root, check=True, timeout=120)


def prepare_native_texture(root, *, verify_only):
    spec = geometry._manifest()
    if verify_only:
        native_workflow_python.verify_runtime(root)
        verify_mask(root, spec)
        texture.verify(root)
        return
    python = native_workflow_python.install_runtime(root)
    try:
        verify_mask(root, spec)
    except (OSError, ValueError, subprocess.CalledProcessError):
        for entry in (*spec['vision_sources'], spec['birefnet_license']):
            fetch_asset(root, entry, entry['destination'])
        weight = next(entry for entry in spec['weights'] if entry['path'] == BIREFNET)
        path = fetch_asset(root, weight, model_asset_path(root, 'native-pixal3d', BIREFNET))
        dependencies = install_packages(root, python, geometry.DEPS, geometry.LOCK)
        wheel = geometry._cache_asset(root, spec['wheels']['torchvision'])
        setup.extract(wheel, dependencies)
        config = safe_path(root, 'config/native-birefnet.json')
        packet = {'python': '../' + native_workflow_python.RUNTIME_PATH,
                  'birefnet': '../' + (geometry.PACKAGES / 'birefnet_native').as_posix(),
                  'weights': '../' + path.parents[1].relative_to(root).as_posix(),
                  'dependencies': ['../' + geometry.DEPS.as_posix()]}
        if config.exists() and json.loads(config.read_text(encoding='utf-8-sig')) != packet:
            raise ValueError('The custom BiRefNet configuration was preserved. Check its model and dependencies.')
        write_json(root, config, packet)
        verify_mask(root, spec)
    geometry.install_recipe(root)
    texture.install(root)


def ensure(root, *, native, pixal, verify_only):
    if not (native or pixal):
        raise ValueError('Select a High Detail profile.')
    cuda_runtime(root, verify_only=verify_only)
    if verify_only:
        hd.verify(root)
    else:
        hd.install(root, dino_directory=install_dino(root))
    if native:
        prepare_native_texture(root, verify_only=verify_only)
    if pixal:
        (pixal_hd_comfy_sources.verify if verify_only else pixal_hd_comfy_sources.install)(root)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cuda-only', required=True, action='store_true')
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    os.environ['UV_LINK_MODE'] = 'copy'
    cuda_runtime(ROOT, verify_only=args.verify_only)
