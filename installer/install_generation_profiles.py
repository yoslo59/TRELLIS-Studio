"""Provision the selected built-in Studio generation profiles on Windows."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from component_install_state import PROFILE_OPTIONS, license_state
from direct3d_candidates import PROFILES as DIRECT3D
from hi3d_comfy import LOW_POLY, PROFILES as HI3D
from installer import install_comfy_hi3d, install_direct3d, install_native_game_geometry, install_native_ultratex
from installer import install_profile_high_detail as high_detail
from installer import native_workflow_python
from installer.kimodo_install_common import lock
from installer.native_workflow_install_common import safe_path
from pixelartistry_comfy import DETAIL, GAME, MULTIVIEW, PART, TURNAROUND, NAMES, adapter

NATIVE = 'high_detail_native'
SUPPORTED = frozenset(PROFILE_OPTIONS)


def required_terms(profiles):
    profiles = set(profiles)
    if not profiles or not profiles <= SUPPORTED:
        raise ValueError('Select at least one current Studio generation profile.')
    return sorted({term for profile in profiles for term in PROFILE_OPTIONS[profile]['terms']})


def ensure_native_multiview(root, *, verify_only):
    # Keep the native worker's pinned source, dependencies, complete weight
    # manifest and capability receipt together. Its legacy readiness contract
    # includes the texture VAE even when UltraTex supplies the material pass.
    python = safe_path(root, '.venv/Scripts/python.exe')
    if not python.is_file():
        raise ValueError('Install the Workshop Python runtime before native Pixal3D.')
    option = '--verify-only' if verify_only else '--accept-dinov3-license'
    subprocess.run([python, '-B', '-u', root / 'pixal3d_setup.py', option], cwd=root, check=True)


def ensure(root, profiles, *, accepted=False, verify_only=False, gpu_uuid='', blender=''):
    root = Path(root).resolve(strict=True)
    profiles = set(profiles)
    terms = license_state(root, required_terms(profiles))
    if terms['status'] == 'invalid_terms':
        raise ValueError('A selected model agreement differs from its pinned revision. Repair Setup.')
    if not verify_only and not accepted:
        raise ValueError('Accept the selected model agreements before installing generation profiles.')
    if sys.platform != 'win32' or root != ROOT:
        raise ValueError('Run the installed copy of this command on Windows.')
    os.environ['UV_LINK_MODE'] = 'copy'
    if gpu_uuid:
        # Use the same UUID validation as the embedded Python runtime.
        install_comfy_hi3d.env_for_gpu(gpu_uuid)
        os.environ['CUDA_VISIBLE_DEVICES'] = gpu_uuid
    comfy = profiles.intersection(HI3D.keys() | {PART})
    native_hd = bool(profiles.intersection({NATIVE, DETAIL, TURNAROUND}))
    native_texture = native_hd or GAME in profiles
    surface = bool(profiles.intersection({PART, GAME}))
    if surface or LOW_POLY in profiles:
        if not blender:
            from native_game_geometry import find_game_blender
            found = find_game_blender()
            blender = str(found) if found else ''
        if not blender or not Path(blender).is_file():
            raise ValueError('Choose Blender 5.2 or later for the selected low-poly workflow.')
    with lock(safe_path(root, '.downloads/generation-profiles.lock')):
        if native_hd:
            high_detail.ensure(root, native=True, pixal=False, verify_only=verify_only)
        elif GAME in profiles:
            # Native Game uses the Pixal worker for shape, so do not provision
            # the High Detail GGUF weights merely to get its shared texture pass.
            high_detail.cuda_runtime(root, verify_only=verify_only)
            high_detail.prepare_native_texture(root, verify_only=verify_only)
        if surface:
            if not native_texture:
                if verify_only:
                    native_workflow_python.verify_runtime(root)
                else:
                    native_workflow_python.install_runtime(root)
            install_native_game_geometry.ensure_surface(root, verify_only=verify_only)
        if comfy:
            install_comfy_hi3d.ensure(root, accepted=True, verify_only=verify_only, uuid=gpu_uuid,
                                      blender=blender, profiles=sorted(comfy))
        if profiles.intersection(MULTIVIEW):
            ensure_native_multiview(root, verify_only=verify_only)
        if profiles.intersection(DIRECT3D):
            install_direct3d.ensure(root, accept_model_terms=accepted, verify_only=verify_only)
            if not native_texture:
                # Direct3D's Comfy engine has its own package versions. The
                # reference tools use the isolated native image editor instead.
                if not surface:
                    if verify_only:
                        native_workflow_python.verify_runtime(root)
                    else:
                        native_workflow_python.install_runtime(root)
                install_native_ultratex.ensure_image_references(root, verify_only=verify_only)
        for profile in sorted(profiles.intersection({PART})):
            status = adapter(profile).runtime_status(profile, root=root)
            if not status['available']:
                raise ValueError(f'{NAMES[profile]}: {status["reason"]}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--profiles', nargs='+', choices=sorted(SUPPORTED), required=True)
    parser.add_argument('--accept-model-licenses', action='store_true')
    parser.add_argument('--verify-only', action='store_true')
    parser.add_argument('--gpu-uuid', default='')
    parser.add_argument('--blender', default='')
    args = parser.parse_args()
    ensure(args.root, args.profiles, accepted=args.accept_model_licenses, verify_only=args.verify_only,
           gpu_uuid=args.gpu_uuid, blender=args.blender)
    print('Selected Studio generation profiles verified.', flush=True)
