"""Verify Windows Setup's actual model selection without networking or GPU inference."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from generation_profiles import ACTIVE_WORKFLOW_IDS
from hi3d_comfy import PROFILES, recipe_path
from hi3d_setup_inventory import profile_models
from installer import install_comfy_hi3d as comfy
from installer import install_generation_profiles as setup
from pixal3d_comfy_graph import full_graph
from split_comfy import _recipe as part_prompt


def graph_weights(graph):
    return {value.replace('\\', '/').rsplit('/', 1)[-1] for node in graph.values()
            for value in node['inputs'].values() if isinstance(value, str)
            and value.endswith(('.safetensors', '.gguf', '.pt'))}


class Selection(unittest.TestCase):
    def test_setup_choices_match_the_generation_catalogue(self):
        self.assertEqual(setup.SUPPORTED, ACTIVE_WORKFLOW_IDS)
        for invalid in [[], ['game_d'], [setup.PART, 'game_asset_native']]:
            with self.assertRaises(ValueError):
                setup.required_terms(invalid)
        self.assertEqual(setup.required_terms([setup.PART, setup.GAME]), ['dinov3', 'flux'])
        self.assertEqual(setup.required_terms([setup.NATIVE, *PROFILES]), ['dinov3', 'flux', 'hi3d', 'meshlib'])

    def test_selected_checkpoints_match_every_embedded_graph(self):
        manifest = comfy.read(ROOT / comfy.MANIFEST)
        for profile in (*PROFILES, *setup.NAMES):
            with self.subTest(profile=profile):
                if profile in PROFILES:
                    graph = comfy.read(recipe_path(profile))['prompt']
                elif profile == setup.PART:
                    graph = part_prompt()
                else:
                    graph = full_graph(profile)
                required = profile_models(manifest, [profile])
                actual = {Path(row['path']).name for row in required['models']}
                if profile in setup.MULTIVIEW:
                    actual.update(path.name for path, _ in setup.multiview_weights(ROOT))
                self.assertEqual(actual, graph_weights(graph))
                files = comfy.model_entries(ROOT, required)
                vision_configs = [p for p in files if p.suffix == '.json']
                self.assertEqual(bool(vision_configs), profile in PROFILES)

    def test_combining_families_reuses_shared_targets_and_never_fetches_old_pixal_texture_vae(self):
        manifest = comfy.read(ROOT / comfy.MANIFEST)
        chosen = [setup.PART, setup.GAME]
        rows = profile_models(manifest, chosen)['models']
        self.assertEqual(len({row['path'] for row in rows}), len(rows))
        shared = comfy.model_entries(ROOT, profile_models(manifest, chosen))
        pixal = dict(setup.multiview_weights(ROOT))
        self.assertEqual({p.name for p in shared.keys() & pixal.keys()},
                         {'dino_v3_L_naf_fp32.safetensors', 'trellis_2_shape_vae_bf16.safetensors'})
        self.assertFalse(any('trellis_2_texture_vae' in p.name for p in pixal))

    def test_direct_and_character_selections_route_only_their_required_components(self):
        with TemporaryDirectory() as work, ExitStack() as stack:
            root = Path(work).resolve()
            blender = root / 'blender.exe'
            blender.touch()
            stack.enter_context(patch.object(setup, 'ROOT', root))
            stack.enter_context(patch.object(setup.sys, 'platform', 'win32'))
            state = stack.enter_context(patch.object(setup, 'license_state', return_value={'status': 'unknown'}))
            direct = stack.enter_context(patch.object(setup.install_direct3d, 'ensure'))
            host = stack.enter_context(patch.object(comfy, 'ensure'))
            geometry = stack.enter_context(patch.object(setup.install_native_game_geometry, 'ensure_surface'))
            python = stack.enter_context(patch.object(setup.native_workflow_python, 'install_runtime'))
            weights = stack.enter_context(patch.object(setup, 'multiview_weights', return_value=[]))
            stack.enter_context(patch.object(setup, 'adapter', return_value=SimpleNamespace(
                runtime_status=lambda *args, **kwargs: {'available': True})))
            with self.assertRaisesRegex(ValueError, 'Accept'):
                setup.ensure(root, ['direct3d_max_detail'])
            direct.assert_not_called()
            setup.ensure(root, ['direct3d_max_detail', 'direct3d_low_vram'], accepted=True)
            direct.assert_called_once_with(root, accept_model_terms=True, verify_only=False)
            host.assert_not_called()
            geometry.assert_not_called()
            setup.ensure(root, [setup.PART], accepted=True, blender=str(blender))
            host.assert_called_once_with(root, accepted=True, verify_only=False, uuid='',
                                         blender=str(blender), profiles=[setup.PART])
            python.assert_called_once_with(root)
            geometry.assert_called_once_with(root, verify_only=False)
            weights.assert_not_called()
            state.return_value = {'status': 'invalid_terms'}
            with self.assertRaisesRegex(ValueError, 'agreement'):
                setup.ensure(root, [setup.GAME], accepted=True)
            weights.assert_not_called()

    def test_adding_a_profile_preserves_prior_model_paths_and_unselected_blender(self):
        with TemporaryDirectory() as work, ExitStack() as stack:
            root = Path(work).resolve()
            (root / 'installer').mkdir()
            for file in ('comfy-hi3d-manifest.json', 'hi3d-manifest.json', 'comfy-hi3d-sources.lock.json',
                         'native-game-geometry-manifest.json', 'native-ultratex-manifest.json',
                         'pixal3d-manifest.json', 'ultratex-manifest.json'):
                shutil.copyfile(ROOT / 'installer' / file, root / 'installer' / file)
            manifest = comfy.read(root / comfy.MANIFEST)
            content = b'weight'
            for row in manifest['models']:
                row.update(url='unused', bytes=len(content), sha256=hashlib.sha256(content).hexdigest())
            (root / comfy.MANIFEST).write_text(json.dumps({**manifest, 'model_terms': []}))
            weights = comfy.managed_paths(root, manifest)
            existing = next(p for p in weights if p.name == 'hi3d_v1_int8.safetensors')
            existing.parent.mkdir(parents=True)
            existing.write_bytes(content)
            for path in ('rt/source/ComfyUI/main.py', 'rt/python.exe', 'config/blender.exe', comfy.WHEELS):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.touch()
            previous = {'weights': [{'path': '../' + existing.relative_to(root).as_posix()}],
                        'low_poly': {'blender': str(root / 'config/blender.exe')}}
            config = root / comfy.CONFIG
            config.write_text(json.dumps(previous))
            stack.enter_context(patch.object(comfy.sys, 'platform', 'win32'))
            stack.enter_context(patch.object(comfy, 'platform_files', return_value=(comfy.WHEELS,'uv','python','blender.exe')))
            stack.enter_context(patch.object(comfy.shutil, 'disk_usage', return_value=SimpleNamespace(free=99 << 30)))
            stack.enter_context(patch.object(comfy, 'ensure_sources', return_value=root / 'rt/source/ComfyUI'))
            stack.enter_context(patch.object(comfy, 'ensure_python', return_value=root / 'rt/python.exe'))
            def obtain(_root, _entry, path):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content)
            downloads = stack.enter_context(patch.object(comfy, 'obtain', side_effect=obtain))
            comfy.ensure(root, accepted=True, verify_only=False, profiles=[setup.GAME])
            installed = comfy.read(config)
            kept = {(config.parent / row['path']).resolve() for row in installed['weights']}
            self.assertIn(existing, kept)
            self.assertEqual(installed['low_poly'], previous['low_poly'])
            self.assertEqual({call.args[2] for call in downloads.call_args_list}, kept - {existing})


if __name__ == '__main__':
    unittest.main()
