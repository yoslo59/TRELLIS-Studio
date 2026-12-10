"""Provision Pixal3D multiview models and the optional Linux GGUF refiner."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hi3d_comfy import _runtime as hi3d_runtime
from installer.install_native_high_detail import (
    FLEX_GEMM_SPCONV, WEIGHTS, _foundation_weights, _manifest, _verify_cuda_packages,
    patch_flex_gemm_output_offsets,
)
from installer.native_workflow_install_common import fetch_asset, safe_path, verify_asset, write_json
from installer.pixal_hd_comfy_sources import RUNTIME, _install_sources, _verify_sources, model_files
from installer.setup import digest
from pixal3d_runtime import load_manifest, weight_path


LOCK = Path('installer/requirements-pixal-hd-comfy-linux312.lock.txt')
NATIVE = Path('installer/pixal-hd-comfy-linux.json')
PINNED_PYTHON = '3.12.12'
DINO = Path('facebook/dinov3-vitl16-pretrain-lvd1689m')
OFFSETS = {
    'sparse_submanifold_conv_fwd_implicit_gemm.py': (
        'ff355cfe5a4c7eedf66252d7a538920fc199fb7bbf3eb9551998519663ae21ec',
        '6c99404c2238e67067d48c5f35e705095663ceb8e6dafa7e906a6bc57f087133'),
    'sparse_submanifold_conv_fwd_implicit_gemm_splitk.py': (
        '409005b5139b16a2fe6eb78c85a02910c1c48c08a792d5e4055cb5e8d73cb0ab',
        'e661ae2fd47eae70838e8f976ffe2dca26621794bc349711cf93390f1ca847d5'),
}


def _layout(root):
    fingerprint = hashlib.sha256((digest(root / LOCK) + digest(root / NATIVE) + PINNED_PYTHON).encode()).hexdigest()
    folder = safe_path(root, RUNTIME / ('linux312-' + fingerprint[:16]))
    return folder, fingerprint


def _native_manifest(root):
    return json.loads((root / NATIVE).read_text(encoding='utf-8'))


def multiview_models(root):
    # Geometry decodes only shape. UltraTex supplies final materials in the shared Hi3D component.
    return [(weight_path(root, row['path']), row) for row in load_manifest(root)['weights']
            if row['path'] != 'vae/trellis_2_texture_vae_bf16.safetensors']


def _dino_dir(root):
    # Reuse the identical Foundation or previous GGUF checkpoint if present.
    for folder in (WEIGHTS / DINO, WEIGHTS / 'Trellis2/dinov3' / DINO,
                   WEIGHTS / 'Aero-Ex/Dinov3' / DINO, Path('engine/MODELS/dinov3')):
        if safe_path(root, folder / 'model.safetensors').is_file():
            return safe_path(root, folder)
    return safe_path(root, WEIGHTS / DINO)


def _ensure_hd_models(root):
    mask, dino = _foundation_weights()
    for row in [mask, *_manifest()['assets']]:
        fetch_asset(root, row, row['path'])
    destination = _dino_dir(root)
    for row in dino:
        path = safe_path(root, destination / Path(row['path']).name)
        if path.exists():
            verify_asset(path, row)
    if all((destination / Path(row['path']).name).is_file() for row in dino):
        return
    foundation = json.loads((root / 'installer/manifest.json').read_text(encoding='utf-8'))
    archive = next(a for a in foundation['assets'] if a['path'] == dino[0]['archive'])
    archive_file = fetch_asset(root, archive, archive['path'])
    # Extract the pinned files directly into the official GGUF location. No weight copy is
    # needed when Foundation is already installed. An interrupted extraction can be resumed.
    import zipfile
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_file) as package, TemporaryDirectory(dir=destination) as tmp:
        for row in dino:
            name = Path(row['path']).name
            path = safe_path(root, destination / name)
            if path.exists():
                continue
            info = package.getinfo('dinov3/' + name)
            if info.file_size != row['bytes']:
                raise ValueError(f'Unexpected DINOv3 archive member: {name}')
            staged = Path(tmp) / name
            with package.open(info) as inp, staged.open('xb') as out:
                shutil.copyfileobj(inp, out)
            verify_asset(staged, row).replace(path)


def _cuda_extensions(root, python, folder, uv):
    native = _native_manifest(root)
    target = safe_path(root, folder / 'cuda')
    patches = _manifest()['patches']
    if not target.is_dir():
        wheels = [fetch_asset(root, item, Path('.downloads/pixal-comfy-linux') / item['name'])
                  for item in native['wheels']]
        with TemporaryDirectory(dir=folder) as temp:
            stage = Path(temp) / 'cuda'
            subprocess.run([uv, '--no-config', '--offline', 'pip', 'install', '--no-index', '--no-deps',
                            '--link-mode', 'copy', '--python', python, '--target', stage, *wheels], check=True)
            for patch in patches:
                source = safe_path(root, RUNTIME / 'custom_nodes/ComfyUI-Trellis2-GGUF' / Path(patch['source']))
                dest = safe_path(stage, patch['destination'])
                if digest(source) != patch['sha256'] or not dest.is_file():
                    raise ValueError(f'The GGUF Quad extension patch is missing: {source}')
                shutil.copyfile(source, dest)
            patch_flex_gemm_output_offsets(stage, OFFSETS)
            _verify_cuda_packages(stage, patches, expected=native['distributions'])
            stage.rename(target)
    _verify_cuda_packages(target, patches, expected=native['distributions'])
    for name, (_, expected) in OFFSETS.items():
        if digest(safe_path(root, target / FLEX_GEMM_SPCONV / name)) != expected:
            raise ValueError(f'Unexpected FlexGEMM output-index implementation: {name}')


def _python(root, folder):
    uv = safe_path(root, '.tools/uv/uv')
    environment = dict(os.environ, UV_PYTHON_INSTALL_DIR=str(root / '.tools/python'), UV_LINK_MODE='copy')
    subprocess.run([uv, '--no-config', 'python', 'install', '--no-bin', PINNED_PYTHON],
                   env=environment, check=True)
    result = subprocess.run([uv, '--no-config', 'python', 'find', '--managed-python', PINNED_PYTHON],
                            env=environment, check=True, capture_output=True, text=True)
    base = safe_path(root, Path(result.stdout.strip()).resolve(strict=True))
    folder.mkdir(parents=True, exist_ok=True)
    envdir = safe_path(root, folder / 'venv')
    python = safe_path(root, envdir / 'bin/python')
    if not python.is_file():
        subprocess.run([base, '-I', '-B', '-m', 'venv', '--copies', '--without-pip', envdir], check=True)
    subprocess.run([uv, '--no-config', 'pip', 'sync', '--require-hashes', '--only-binary', ':all:',
                    '--link-mode', 'copy', '--python', python, root / LOCK], env=environment, check=True)
    return uv, python


def _verify_python_packages(root, folder):
    site = safe_path(root, folder / 'venv/lib/python3.12/site-packages')
    installed = {pkg.metadata['Name'].lower().replace('_', '-'): pkg.version
                 for pkg in importlib.metadata.distributions(path=[str(site)]) if pkg.metadata['Name']}
    for row in (root / LOCK).read_text(encoding='utf-8').splitlines():
        if not row or row.startswith('#'):
            continue
        name, _, url, checksum = row.split()
        version = Path(unquote(urlsplit(url).path)).name.split('-')[1]
        if not checksum.startswith('--hash=sha256:') or installed.get(name.lower().replace('_', '-')) != version:
            raise ValueError(f'The Linux GGUF refiner needs {name} {version}. Rerun --with-pixal-comfy-hd.')


def _check_imports(root, folder, python):
    probe = """
import sys
sys.path.insert(0, sys.argv[1])
import torch, torchvision, triton, xformers.ops
import cumesh, o_voxel, custom_rasterizer_kernel, nvdiffrast.torch
from nvdiffrec_render.renderutils import _C as render_kernel
import flex_gemm.ops.grid_sample, gguf, meshlib.mrmeshnumpy, meshlib.mrmeshpy, pymeshlab, rembg
assert sys.version_info[:2] == (3, 12) and torch.__version__ == '2.9.1+cu128'
assert torch.cuda.is_available(), 'The NVIDIA device is unavailable to the GGUF interpreter.'
assert '%d.%d' % torch.cuda.get_device_capability() in sys.argv[2:], 'Unsupported GPU for this GGUF wheel set.'
assert callable(cumesh.remeshing.reconstruct_mesh_dc_quad)
"""
    environment = dict(os.environ, HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                       U2NET_HOME=str(root / 'models/rembg'))
    subprocess.run([python, '-I', '-B', '-c', probe, safe_path(root, folder / 'cuda'),
                    *_native_manifest(root)['compute_capabilities']],
                   cwd=folder, env=environment, check=True, timeout=180)


def _check_architecture(root, python):
    allowed = _native_manifest(root)['compute_capabilities']
    result = subprocess.run([python, '-I', '-B', '-c',
        'import torch; print("%d.%d" % torch.cuda.get_device_capability() if torch.cuda.is_available() else "none")'],
        check=True, capture_output=True, text=True, timeout=90)
    if result.stdout.strip() not in allowed:
        raise ValueError(f'These Linux GGUF wheels require NVIDIA compute capability {", ".join(allowed)}. '
                         f'Detected {result.stdout.strip()}. High Detail · Pixal3D Four-view turnaround uses the Hi3D runtime independently.')


def hd_runtime(root, *, full=False):
    folder, fingerprint = _layout(root)
    try:
        receipt = json.loads(safe_path(root, folder / 'ready.json').read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise ValueError('Install the Linux Pixal3D HD component with --with-pixal-comfy-hd.') from error
    python = safe_path(root, folder / 'venv/bin/python')
    cuda = safe_path(root, folder / 'cuda')
    packs = safe_path(root, RUNTIME / 'custom_nodes')
    if (receipt != {'schema': 1, 'environment': fingerprint} or not python.is_file() or not cuda.is_dir()
            or any(not (packs / name / 'nodes.py').is_file() for name in ('ComfyUI-Trellis2-GGUF', 'ComfyUI-GGUF'))):
        raise ValueError('Repair the isolated Linux Pixal3D HD refiner.')
    if full:
        _verify_python_packages(root, folder)
        _verify_sources(root)
        _verify_cuda_packages(cuda, _manifest()['patches'], expected=_native_manifest(root)['distributions'])
        for name, (_, expected) in OFFSETS.items():
            if digest(safe_path(root, cuda / FLEX_GEMM_SPCONV / name)) != expected:
                raise ValueError(f'Unexpected FlexGEMM output-index implementation: {name}')
    return dict(python=str(python), packs=str(packs), models=str(safe_path(root, WEIGHTS)),
                dinov3=str(_dino_dir(root)), u2net=str(root / 'models/rembg'),
                deps=[str(cuda)], environment={}, capabilities=_native_manifest(root)['compute_capabilities'])


def ensure(root, *, hd, verify_only, accepted):
    if sys.platform != 'linux' or platform.machine() != 'x86_64':
        raise ValueError('This component requires Linux x86_64.')
    if not verify_only and not accepted:
        raise ValueError('Read and accept the Hi3D, DINOv3 and FLUX.2 Klein model agreements.')
    shared = hi3d_runtime('hi3d_comfy_1024', root / 'config/comfy-hi3d-runtime.json')
    if hd:
        _check_architecture(root, shared['python'])
    for path, row in multiview_models(root):
        path = safe_path(root, path)
        if verify_only:
            verify_asset(path, row)
        else:
            fetch_asset(root, row, path)
    if not hd:
        return
    folder, fingerprint = _layout(root)
    if verify_only:
        config = hd_runtime(root, full=True)
        for path, row in model_files(config['models'], config['u2net'], config['dinov3']):
            verify_asset(safe_path(root, path), row)
        _check_imports(root, folder, config['python'])
    else:
        _install_sources(root)
        uv, python = _python(root, folder)
        _verify_python_packages(root, folder)
        _cuda_extensions(root, python, folder, uv)
        _check_imports(root, folder, python)
        _ensure_hd_models(root)
        write_json(root, folder / 'ready.json', {'schema': 1, 'environment': fingerprint})
    from installer.workflow_source_gguf import ensure_gguf_canvas
    ensure_gguf_canvas(root, verify_only=verify_only)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--hd', action='store_true')
    parser.add_argument('--verify-only', action='store_true')
    parser.add_argument('--accept-model-licenses', action='store_true')
    args = parser.parse_args()
    try:
        ensure(args.root.resolve(), hd=args.hd, verify_only=args.verify_only, accepted=args.accept_model_licenses)
        print('Pixal3D Linux component ready:', 'Turnaround and High Detail' if args.hd else 'Turnaround')
    except (KeyError, OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f'Pixal3D Linux setup stopped: {error}\n')
