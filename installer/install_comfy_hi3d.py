"""Install the optional, pinned Hi3D subprocess runtime on Windows x64 or experimental Linux x64."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from hi3d_comfy import LOW_POLY, PROFILES, run_profile
from hi3d_setup_inventory import managed_paths, profile_models
from hi3d_setup_sources import lock, tree_digest, verify
from installer.native_workflow_install_common import safe_path
from installer.setup import digest, extract, fetch

MANIFEST = 'installer/comfy-hi3d-manifest.json'
WHEELS = 'installer/requirements-comfy-hi3d-win311.lock.txt'
LINUX_WHEELS = 'installer/requirements-comfy-hi3d-linux311.lock.txt'
# The previous Linux lock differed by the optional Comfy web assets. Existing
# installations can still verify offline. A new install uses the headless lock.
LEGACY_LINUX_WHEEL_LOCK = '75c53c53f299c2eba0ff8be3f97b42d5ac9ef5d03fbfa3d234934b1f35a0b9de'
CONFIG = 'config/comfy-hi3d-runtime.json'
CUDA_PROBE = ROOT / 'installer/hi3d_cuda_probe.py'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def atomic(path, value):
    pending = path.with_name('.' + uuid4().hex + '.tmp')
    try:
        pending.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


def check_asset(path, item):
    return path.is_file() and path.stat().st_size == item['bytes'] and digest(path) == item['sha256']


def obtain(root, item, path):
    path = safe_path(root, path)
    part = safe_path(root, path.with_name(path.name + '.part'))
    if check_asset(path, item):
        print(f'Reused verified {path.name}', flush=True)
        return path
    if path.exists():
        if not path.is_file():
            raise RuntimeError(f'Cannot repair non-file model location {path.name}.')
        os.replace(path, path.with_name(path.name + '.invalid-' + uuid4().hex))
    if part.is_file() and part.stat().st_size >= item['bytes'] and not check_asset(part, item):
        os.replace(part, part.with_name(part.name + '.invalid-' + uuid4().hex))
    fetch(item, path, root=root)
    return path


def model_entries(root, manifest):
    result = {}
    for path, entry in managed_paths(root, manifest).items():
        item = dict(entry)
        if 'url' not in item:
            original = next(row for row in read(root / item['source_manifest'])[item['source_group']]
                            if row['path'] == item['source_path'])
            if (original['bytes'], original['sha256']) != (item['bytes'], item['sha256']):
                raise ValueError(f'Conflicting pinned metadata for {path.name}.')
            item['url'] = original['url']
        result[safe_path(root, path)] = item
    encoders = {Path(row['path']).parent.name for row in manifest['models'] if row['path'].startswith('models/hi3d/')}
    for original in read(root / 'installer/hi3d-manifest.json')['weights']:
        if original['path'].split('/')[0] in encoders and original['path'].endswith('.json'):
            result[safe_path(root, 'models/hi3d/' + original['path'])] = original
    return result


def ensure_sources(root, entries, previous):
    if previous.get('managed_sources') is True:
        try:
            current = safe_path(root, Path(os.path.abspath(root / 'config' / previous['comfy'])))
            if current.parent.parent != root / 'rt':
                raise ValueError('Unexpected managed runtime location.')
            verify(root, current, {row['id']:row['revision'] for row in entries})
            return current
        except (OSError, KeyError, ValueError):
            pass
    target = safe_path(root, root / 'rt' / uuid4().hex[:8])
    target.mkdir(parents=True)
    for row in entries:
        archive = obtain(root, row, root / '.downloads' / ('hi3d-' + row['revision'][:12] + '.zip'))
        stage = target / ('ComfyUI' if row['id'] == 'comfy' else 'ComfyUI/custom_nodes/' + row['id'])
        extract(archive, stage, strip_root=True)
        if tree_digest(stage) != row['tree_sha256']:
            raise RuntimeError('A Hi3D source archive did not match its pinned tree.')
    return target / 'ComfyUI'


def env_for_gpu(uuid):
    env = {k:v for k,v in os.environ.items() if not k.startswith(('UV_', 'PIP_', 'PYTHON'))}
    env.update(PYTHONNOUSERSITE='1', PYTHONUTF8='1', UV_LINK_MODE='copy', UV_SYSTEM_CERTS='true',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1')
    if uuid:
        if not re.fullmatch(r'GPU-[0-9a-fA-F-]{36}', uuid):
            raise ValueError('The selected GPU identifier is invalid.')
        env['CUDA_VISIBLE_DEVICES'] = uuid
    return env


def run(cmd, env, timeout):
    return subprocess.run([str(x) for x in cmd], env=env, timeout=timeout, check=True,
                          stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def platform_files():
    if os.name == 'nt':
        return WHEELS, '.tools/uv/uv.exe', 'Scripts/python.exe', 'blender.exe'
    if sys.platform == 'linux' and platform.machine() == 'x86_64':
        return LINUX_WHEELS, '.tools/uv/uv', 'bin/python', 'blender'
    raise ValueError('This Hi3D component requires x64 Windows or Linux.')


def require_linux_gpu(env):
    # WSL2 exposes the Windows driver's utility here, even if it is not on PATH.
    smi = shutil.which('nvidia-smi')
    if not smi and Path('/usr/lib/wsl/lib/nvidia-smi').is_file():
        smi = '/usr/lib/wsl/lib/nvidia-smi'
    if not smi:
        raise ValueError('Hi3D requires an NVIDIA GPU and compatible driver; nvidia-smi was not found.')
    probe = subprocess.run([smi, '-L'], env=env, capture_output=True, text=True, timeout=10)
    if probe.returncode or not re.search(r'^GPU \d+:', probe.stdout, re.MULTILINE):
        raise ValueError('Hi3D could not detect an NVIDIA GPU. Check the driver and GPU visibility.')


def ensure_python(root, previous, env):
    wheels, uv_path, python_path, _ = platform_files()
    lockfile = root / wheels
    uv = safe_path(root, uv_path)
    stamp = digest(lockfile)
    if previous.get('managed_sources') is True and previous.get('wheel_lock') == stamp:
        try:
            exe = safe_path(root, Path(os.path.abspath(root / 'config' / previous['python'])))
            run([exe, '-I', '-B', CUDA_PROBE], env, 90)
            return exe
        except (OSError, KeyError, ValueError, subprocess.SubprocessError):
            print('Existing Hi3D runtime failed validation; preparing a new isolated environment.', flush=True)
    env = dict(env, UV_CACHE_DIR=str(safe_path(root, '.downloads/hi3d-wheel-cache')))
    envdir = safe_path(root, root / 'rt' / ('p' + uuid4().hex[:7]))
    envdir.parent.mkdir(parents=True, exist_ok=True)
    base = Path(sys._base_executable).resolve()
    if sys.platform == 'linux':
        # The managed root rejects symlinks; uv uses them on Linux by default.
        run([base, '-I', '-B', '-m', 'venv', '--copies', '--without-pip', envdir], env, 120)
    else:
        run([uv,'--no-config','venv','--python',base,envdir], env, 120)
    exe = safe_path(root, envdir / python_path) if sys.platform == 'linux' else envdir / python_path
    run([uv,'--no-config','pip','sync','--python',exe,'--require-hashes','--strict',lockfile], env, 3600)
    run([uv,'--no-config','pip','check','--python',exe], env, 120)
    run([exe, '-I', '-B', CUDA_PROBE], env, 90)
    return exe


def yaml_config(root, comfy, manifest):
    # JSON is a YAML 1.2 subset; JSON escapes Windows paths and special characters.
    result = {'studio_nodes': {'custom_nodes': str(comfy / 'custom_nodes')}}
    for path, row in managed_paths(root, manifest).items():
        original = Path(row['path'])
        relative = original.parts[2:]
        if original.parts[1] == 'hi3d':
            key, directory = 'clip_vision', path.parent.parent
        else:
            key, directory = relative[0], path.parent
        result[f'weights_{len(result)}'] = {key:str(directory)}
    return result


def validate_graphs(root, config, blender, profiles=PROFILES):
    from PIL import Image, ImageDraw
    print('Validating Hi3D node graphs without generating a model.', flush=True)
    with tempfile.TemporaryDirectory(prefix='v-', dir=root / 'rt', ignore_cleanup_errors=True) as scratch:
        scratch = Path(scratch)
        reference = scratch / 'check.png'
        image=Image.new('RGBA',(64,64),(0,0,0,0))
        ImageDraw.Draw(image).rounded_rectangle((8,8,55,55),radius=8,fill=(110,158,202,255))
        image.save(reference)
        for profile in profiles:
            if profile == LOW_POLY and not blender:
                continue
            job=scratch / profile[:16]
            job.mkdir(exist_ok=True)
            run_profile(profile, reference, job/'model.glb', job,
                        progress=lambda title,_:print(title,flush=True),
                        config_path=config, validate_only=True)


def ensure(root, *, accepted, verify_only, uuid='', blender='', profiles=None):
    root = Path(root).resolve()
    cfg = safe_path(root, CONFIG)
    manifest = read(root / MANIFEST)
    selected = tuple(PROFILES if profiles is None else profiles)
    required = profile_models(manifest, selected)
    hi3d_profiles = [profile for profile in selected if profile in PROFILES]
    if not accepted:
        raise ValueError('Review and explicitly accept the Hi3D, DINO and FLUX model terms in Setup first.')
    for term in manifest['model_terms']:
        if not hi3d_profiles and term['path'] == 'licenses/Hi3D-1.0-LICENSE.md':
            continue
        if not check_asset(root / term['path'], term):
            raise ValueError('A bundled Hi3D agreement did not match its pinned content.')
    wheels, _, _, blender_name = platform_files()
    previous = read(cfg) if cfg.is_file() else {}
    runtime_env = env_for_gpu(uuid)
    if uuid:
        os.environ['CUDA_VISIBLE_DEVICES'] = uuid
    runtime_env['CUDA_VISIBLE_DEVICES'] = os.environ.get('CUDA_VISIBLE_DEVICES', '0')
    if sys.platform == 'linux':
        require_linux_gpu(runtime_env)
        runtime_env['TRITON_CACHE_DIR'] = str(safe_path(root, '.downloads/hi3d-triton-cache'))
    all_models = model_entries(root, required)
    # Upgrading one family must preserve the configured Blender for other profiles.
    if profiles is not None and not blender:
        blender = previous.get('low_poly', {}).get('blender', '')
    if verify_only:
        accepted_locks = {digest(root/wheels)}
        if sys.platform == 'linux':
            accepted_locks.add(LEGACY_LINUX_WHEEL_LOCK)
        if previous.get('managed_sources') is not True or previous.get('wheel_lock') not in accepted_locks:
            raise ValueError('The managed Hi3D runtime has not been installed.')
        if bool(dict(previous.get('low_poly', {})).get('blender')) != bool(blender) or (
            blender and Path(previous['low_poly']['blender']) != Path(blender)
        ):
            raise ValueError('The Blender choice changed; reconfigure Low Poly.')
        run([safe_path(root, Path(os.path.abspath(root / 'config' / previous['python']))), '-I','-B',CUDA_PROBE], runtime_env, 90)
        for path, entry in all_models.items():
            if not check_asset(path, entry):
                raise ValueError(f'A pinned Hi3D file is missing or damaged: {path.name}.')
        if hi3d_profiles:
            validate_graphs(root, cfg, blender, hi3d_profiles)
        else:
            sources = safe_path(root, Path(os.path.abspath(cfg.parent / previous['comfy'])))
            verify(root, sources, {row['id']: row['revision'] for row in lock(root)})
        return
    if shutil.disk_usage(root).free < 6*1024**3:
        raise ValueError('Keep at least 6 GiB free before preparing the optional Hi3D runtime.')
    print('Checking the selected GPU with the isolated Hi3D CUDA runtime.', flush=True)
    python = ensure_python(root, previous, runtime_env)
    sources = ensure_sources(root, lock(root), previous)
    missing = sum(entry['bytes'] - min(entry['bytes'], part.stat().st_size if part.is_file() else 0)
                  for path, entry in all_models.items()
                  if not check_asset(path, entry)
                  for part in [path.with_name(path.name + '.part')])
    if shutil.disk_usage(root).free < missing + 4*1024**3:
        raise ValueError(f'Hi3D needs approximately {(missing + 4*1024**3)/1024**3:.1f} GiB free for remaining downloads and a working margin.')
    for path, entry in all_models.items():
        obtain(root, entry, path)
    cfg.parent.mkdir(parents=True, exist_ok=True)
    paths = sources.parent / ('m-' + uuid4().hex[:8] + '.yaml')
    # Include previously prepared profiles without downloading their files again.
    previous_paths = {(cfg.parent / row['path']).resolve() for row in previous.get('weights', [])}
    kept = {p: row for p, row in managed_paths(root, manifest).items() if p in all_models or
            (p in previous_paths and p.is_file() and p.stat().st_size == row['bytes'])}
    atomic(paths, yaml_config(root, sources, {**manifest, 'models': list(kept.values())}))
    candidate = cfg.with_name('.h-' + uuid4().hex[:8] + '.json')
    relative = lambda p: os.path.relpath(p,cfg.parent).replace('\\','/')
    draft = dict(schema=1, managed_sources=True, wheel_lock=digest(root/wheels),
                 python=relative(python), comfy=relative(sources), model_paths=relative(paths),
                 weights=[dict(path=relative(p), bytes=e['bytes'], sha256=e['sha256'])
                          for p,e in kept.items()])
    if blender:
        blender = str(Path(blender).resolve())
        if not Path(blender).is_file() or Path(blender).name.lower() != blender_name:
            raise ValueError('The selected Blender executable is unavailable.')
        draft['low_poly'] = {'blender':blender}
    atomic(candidate, draft)
    try:
        if hi3d_profiles:
            validate_graphs(root, candidate, blender, hi3d_profiles)
        if cfg.exists():
            shutil.copyfile(cfg, cfg.with_name('comfy-hi3d-previous-' + uuid4().hex[:8] + '.json'))
        os.replace(candidate, cfg)
        tested = candidate.with_suffix('.verified.json')
        if tested.exists():
            os.replace(tested, cfg.with_name('comfy-hi3d-verified.json'))
    finally:
        candidate.unlink(missing_ok=True)
        candidate.with_suffix('.verified.json').unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify-only', action='store_true')
    parser.add_argument('--accept-model-licenses', action='store_true')
    parser.add_argument('--gpu-uuid', default='')
    parser.add_argument('--blender', default='')
    args = parser.parse_args()
    try:
        if sys.version_info[:2] != (3,11) or sys.maxsize < 2**32:
            raise ValueError('This Hi3D component requires Studio managed Python 3.11 x64.')
        platform_files()
        # Verification may use an existing Linux installation, but fresh model
        # downloads still require explicit acceptance from the human operator.
        accepted = args.accept_model_licenses or (sys.platform == 'linux' and args.verify_only)
        ensure(ROOT, accepted=accepted, verify_only=args.verify_only,
               uuid=args.gpu_uuid, blender=args.blender)
        print('Hi3D CUDA runtime, sources, models and configured recipes verified.', flush=True)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        parser.exit(1, f'COMFY HI3D SETUP STOPPED: {error}\n')
