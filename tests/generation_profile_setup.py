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
from generation_profiles import builtin_profiles
from hi3d_comfy import PROFILES, recipe_path
from hi3d_setup_inventory import profile_models
from installer import install_comfy_hi3d as comfy
from installer import install_generation_profiles as setup
import pixal3d_setup as legacy_pixal
from split_comfy import _recipe as part_prompt


def graph_weights(graph):
    return {value.replace('\\', '/').rsplit('/', 1)[-1] for node in graph.values()
            for value in node['inputs'].values() if isinstance(value, str)
            and value.endswith(('.safetensors', '.gguf', '.pt'))}


class Selection(unittest.TestCase):
    def test_setup_choices_match_the_generation_catalogue(self):
        profiles = {profile['id']: profile for profile in builtin_profiles()}
        self.assertEqual(setup.SUPPORTED, profiles.keys())
        for key, profile in profiles.items():
            self.assertEqual(setup.PROFILE_OPTIONS[key]['name'], profile['name'])
        for invalid in [[], ['game_d'], [setup.PART, 'game_asset_native']]:
            with self.assertRaises(ValueError):
                setup.required_terms(invalid)
        self.assertEqual(setup.required_terms([setup.PART, setup.GAME]), ['dinov3', 'flux'])
        self.assertEqual(setup.required_terms([setup.NATIVE, *PROFILES]), ['dinov3', 'flux', 'hi3d', 'meshlib'])
        self.assertEqual(setup.required_terms([setup.TURNAROUND]), ['dinov3', 'flux', 'meshlib'])
        for profile in setup.MULTIVIEW:
            self.assertEqual(setup.PROFILE_OPTIONS[profile]['hardware'], 'NativeWorkflows')
            self.assertEqual(setup.PROFILE_OPTIONS[profile]['name'], profiles[profile]['name'])
        self.assertEqual(setup.PROFILE_OPTIONS[setup.PART]['hardware'], 'ComfyNative')

    def test_selected_checkpoints_match_every_embedded_graph(self):
        manifest = comfy.read(ROOT / comfy.MANIFEST)
        for profile in (*PROFILES, setup.PART):
            with self.subTest(profile=profile):
                if profile in PROFILES:
                    graph = comfy.read(recipe_path(profile))['prompt']
                else:
                    graph = part_prompt()
                required = profile_models(manifest, [profile])
                actual = {Path(row['path']).name for row in required['models']}
                self.assertEqual(actual, graph_weights(graph))
                files = comfy.model_entries(ROOT, required)
                vision_configs = [p for p in files if p.suffix == '.json']
                self.assertEqual(bool(vision_configs), profile in PROFILES)

    def test_native_pixal_verification_keeps_its_complete_legacy_manifest(self):
        with TemporaryDirectory() as work, ExitStack() as stack:
            root = Path(work).resolve()
            (root / 'installer').mkdir()
            shutil.copyfile(ROOT / 'installer/pixal3d-manifest.json', root / 'installer/pixal3d-manifest.json')
            stack.enter_context(patch.object(legacy_pixal, 'ROOT', root))
            runtime = root / 'models/pixal3d'
            stack.enter_context(patch.object(legacy_pixal, 'RUNTIME', runtime))
            stack.enter_context(patch.object(sys, 'argv', ['pixal3d_setup.py', '--verify-only']))
            stack.enter_context(patch.object(legacy_pixal, 'runtime_status', return_value={'ready': True}))
            verified = stack.enter_context(patch.object(legacy_pixal, 'verified', return_value=True))
            probe = stack.enter_context(patch.object(legacy_pixal, 'verify_runtime'))
            downloads = stack.enter_context(patch.object(legacy_pixal, 'obtain', side_effect=AssertionError('No downloads.')))
            legacy_pixal.main()
            weights = legacy_pixal.load_manifest(root)['weights']
            self.assertEqual(len(weights), 4)
            self.assertIn('vae/trellis_2_texture_vae_bf16.safetensors', {row['path'] for row in weights})
            self.assertEqual({call.args[0] for call in verified.call_args_list},
                             {legacy_pixal.weight_path(root, row['path']) for row in weights})
            probe.assert_called_once_with(False)
            downloads.assert_not_called()
            self.assertFalse(runtime.exists())

    def routing_fixture(self, stack, root):
        blender = root / 'blender.exe'
        blender.touch()
        python = root / '.venv/Scripts/python.exe'
        python.parent.mkdir(parents=True)
        python.touch()
        stack.enter_context(patch.object(setup, 'ROOT', root))
        stack.enter_context(patch.object(setup.sys, 'platform', 'win32'))
        state = stack.enter_context(patch.object(setup, 'license_state', return_value={'status': 'unknown'}))
        methods = {
            'direct': (setup.install_direct3d, 'ensure'),
            'comfy': (comfy, 'ensure'),
            'surface': (setup.install_native_game_geometry, 'ensure_surface'),
            'python_install': (setup.native_workflow_python, 'install_runtime'),
            'python_verify': (setup.native_workflow_python, 'verify_runtime'),
            'hd': (setup.high_detail, 'ensure'),
            'cuda': (setup.high_detail, 'cuda_runtime'),
            'texture': (setup.high_detail, 'prepare_native_texture'),
            'process': (setup.subprocess, 'run'),
        }
        mocks = {name: stack.enter_context(patch.object(module, method))
                 for name, (module, method) in methods.items()}
        mocks['adapter'] = stack.enter_context(patch.object(setup, 'adapter', return_value=SimpleNamespace(
            runtime_status=lambda *args, **kwargs: {'available': True})))
        return SimpleNamespace(**mocks, state=state, blender=blender, python=python)

    def test_direct_and_character_selections_route_only_their_required_components(self):
        with TemporaryDirectory() as work, ExitStack() as stack:
            root = Path(work).resolve()
            calls = self.routing_fixture(stack, root)
            with self.assertRaisesRegex(ValueError, 'Accept'):
                setup.ensure(root, ['direct3d_max_detail'])
            calls.direct.assert_not_called()
            setup.ensure(root, ['direct3d_max_detail', 'direct3d_low_vram'], accepted=True)
            calls.direct.assert_called_once_with(root, accept_model_terms=True, verify_only=False)
            calls.comfy.assert_not_called()
            calls.surface.assert_not_called()
            setup.ensure(root, [setup.PART], accepted=True, blender=str(calls.blender))
            calls.comfy.assert_called_once_with(root, accepted=True, verify_only=False, uuid='',
                                               blender=str(calls.blender), profiles=[setup.PART])
            calls.python_install.assert_called_once_with(root)
            calls.surface.assert_called_once_with(root, verify_only=False)
            calls.process.assert_not_called()
            calls.hd.assert_not_called()
            calls.cuda.assert_not_called()
            calls.texture.assert_not_called()
            calls.state.return_value = {'status': 'invalid_terms'}
            with self.assertRaisesRegex(ValueError, 'agreement'):
                setup.ensure(root, [setup.GAME], accepted=True)
            calls.process.assert_not_called()

    def test_native_aliases_use_native_helpers_and_the_canonical_cp311_worker(self):
        for verify_only in (False, True):
            for selected in ([setup.DETAIL], [setup.TURNAROUND], [setup.GAME], sorted(setup.MULTIVIEW)):
                with self.subTest(selected=selected, verify_only=verify_only), TemporaryDirectory() as work, ExitStack() as stack:
                    root = Path(work).resolve()
                    calls = self.routing_fixture(stack, root)
                    setup.ensure(root, selected, accepted=not verify_only, verify_only=verify_only,
                                 blender=str(calls.blender))
                    if set(selected) & {setup.DETAIL, setup.TURNAROUND}:
                        calls.hd.assert_called_once_with(root, native=True, pixal=False, verify_only=verify_only)
                        calls.cuda.assert_not_called()
                        calls.texture.assert_not_called()
                    else:
                        calls.hd.assert_not_called()
                        calls.cuda.assert_called_once_with(root, verify_only=verify_only)
                        calls.texture.assert_called_once_with(root, verify_only=verify_only)
                    if setup.GAME in selected:
                        calls.surface.assert_called_once_with(root, verify_only=verify_only)
                    else:
                        calls.surface.assert_not_called()
                    option = '--verify-only' if verify_only else '--accept-dinov3-license'
                    calls.process.assert_called_once_with(
                        [calls.python, '-B', '-u', root / 'pixal3d_setup.py', option], cwd=root, check=True)
                    calls.comfy.assert_not_called()
                    calls.direct.assert_not_called()
                    calls.adapter.assert_not_called()
                    calls.python_install.assert_not_called()
                    calls.python_verify.assert_not_called()

    def test_combined_selection_reuses_native_helpers_and_keeps_comfy_and_direct_routes(self):
        with TemporaryDirectory() as work, ExitStack() as stack:
            root = Path(work).resolve()
            calls = self.routing_fixture(stack, root)
            hi3d = next(iter(PROFILES))
            selected = [setup.DETAIL, setup.TURNAROUND, setup.GAME, setup.PART, hi3d, 'direct3d_multiview']
            setup.ensure(root, selected, accepted=True, blender=str(calls.blender))
            calls.hd.assert_called_once_with(root, native=True, pixal=False, verify_only=False)
            calls.surface.assert_called_once_with(root, verify_only=False)
            calls.comfy.assert_called_once_with(root, accepted=True, verify_only=False, uuid='',
                                               blender=str(calls.blender), profiles=sorted([hi3d, setup.PART]))
            calls.direct.assert_called_once_with(root, accept_model_terms=True, verify_only=False)
            calls.adapter.assert_called_once_with(setup.PART)
            self.assertEqual(calls.process.call_count, 1)
            calls.cuda.assert_not_called()
            calls.texture.assert_not_called()
            calls.python_install.assert_not_called()

    def test_native_pixal_refuses_a_missing_canonical_worker_even_if_an_alias_exists(self):
        with TemporaryDirectory() as work, patch.object(setup.subprocess, 'run') as process:
            root = Path(work).resolve()
            alias = root / '.tools/python/python.exe'
            alias.parent.mkdir(parents=True)
            alias.touch()
            with self.assertRaisesRegex(ValueError, 'Workshop Python'):
                setup.ensure_native_multiview(root, verify_only=True)
            process.assert_not_called()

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
            comfy.ensure(root, accepted=True, verify_only=False, profiles=[setup.PART])
            installed = comfy.read(config)
            kept = {(config.parent / row['path']).resolve() for row in installed['weights']}
            self.assertIn(existing, kept)
            self.assertEqual(installed['low_poly'], previous['low_poly'])
            self.assertEqual({call.args[2] for call in downloads.call_args_list}, kept - {existing})


if __name__ == '__main__':
    unittest.main()
