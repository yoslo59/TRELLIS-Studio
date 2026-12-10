"""Provision the selected built-in Studio generation profiles on Windows."""
import argparse
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from component_install_state import PROFILE_OPTIONS, license_state
from direct3d_candidates import PROFILES as DIRECT3D
from hi3d_comfy import LOW_POLY, PROFILES as HI3D
from installer import install_comfy_hi3d, install_direct3d, install_native_game_geometry
from installer import native_workflow_python
from installer.kimodo_install_common import lock
from installer.native_workflow_install_common import fetch_asset, safe_path, verify_asset
from pixelartistry_comfy import DETAIL, GAME, MULTIVIEW, PART, NAMES, adapter
from pixal3d_runtime import load_manifest, weight_path

NATIVE = 'high_detail_native'
SUPPORTED = frozenset(PROFILE_OPTIONS)


def required_terms(profiles):
    profiles = set(profiles)
    if not profiles or not profiles <= SUPPORTED:
        raise ValueError('Select at least one current Studio generation profile.')
    return sorted({term for profile in profiles for term in PROFILE_OPTIONS[profile]['terms']})


def multiview_weights(root):
    # The three Pixal multiview graphs decode geometry with the shape VAE.
    # UltraTex supplies their material pass, including the texture VAE.
    for row in load_manifest(root)['weights']:
        if row['path'] != 'vae/trellis_2_texture_vae_bf16.safetensors':
            yield weight_path(root, row['path']), row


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
    comfy = profiles.intersection(HI3D.keys() | NAMES.keys())
    surface = bool(profiles.intersection({PART, GAME}))
    if surface or LOW_POLY in profiles:
        if not blender:
            from native_game_geometry import find_game_blender
            found = find_game_blender()
            blender = str(found) if found else ''
        if not blender or not Path(blender).is_file():
            raise ValueError('Choose Blender 5.2 or later for the selected low-poly workflow.')
    with lock(safe_path(root, '.downloads/generation-profiles.lock')):
        if profiles.intersection({NATIVE, DETAIL}):
            from installer.install_profile_high_detail import ensure as ensure_high_detail
            ensure_high_detail(root, native=NATIVE in profiles, pixal=DETAIL in profiles, verify_only=verify_only)
        if surface:
            if verify_only:
                native_workflow_python.verify_runtime(root)
            else:
                native_workflow_python.install_runtime(root)
            install_native_game_geometry.ensure_surface(root, verify_only=verify_only)
        if comfy:
            install_comfy_hi3d.ensure(root, accepted=True, verify_only=verify_only, uuid=gpu_uuid,
                                      blender=blender, profiles=sorted(comfy))
        if profiles.intersection(MULTIVIEW):
            for path, row in multiview_weights(root):
                if verify_only:
                    verify_asset(path, row)
                else:
                    fetch_asset(root, row, path)
        if profiles.intersection(DIRECT3D):
            install_direct3d.ensure(root, accept_model_terms=accepted, verify_only=verify_only)
        for profile in sorted(profiles.intersection(NAMES)):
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
