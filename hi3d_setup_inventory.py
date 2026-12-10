"""Pinned Hi3D inventory shared between Setup and runtime checks."""
from pathlib import Path

from studio_model_assets import model_asset_path


def profile_models(manifest, profiles):
    """Select the managed checkpoints opened by the chosen embedded Comfy graphs."""
    from hi3d_comfy import PROFILES
    from pixelartistry_comfy import MULTIVIEW, PART
    profiles = set(profiles)
    if profiles.difference(PROFILES, MULTIVIEW, {PART}):
        raise ValueError('Unknown profile in the embedded Comfy model inventory.')
    if profiles.intersection(PROFILES):
        # Hi3D exposes the TRELLIS.2/Pixal3D geometry switch in the graph.
        return manifest
    common = {'birefnet.safetensors', 'dino_v3_L_naf_fp32.safetensors',
              'trellis_2_shape_vae_bf16.safetensors'}
    if PART in profiles:
        common.add('trellis_2_int8_convrot.safetensors')
    return {**manifest, 'models': [row for row in manifest['models'] if profiles and
            (row['path'].startswith('models/native-game-texture/') or Path(row['path']).name in common)]}


def managed_paths(root, manifest):
    root = Path(root).resolve()
    expected = {}
    for entry in manifest['models']:
        relative = entry['path']
        if relative.startswith('models/native-pixal3d/'):
            path = model_asset_path(root, 'native-pixal3d', entry['source_path'])
        elif relative.startswith('models/native-game-texture/'):
            path = model_asset_path(root, 'native-ultratex', entry['source_path'])
        else:
            path = root / relative
        expected[path.resolve()] = entry
    return expected
