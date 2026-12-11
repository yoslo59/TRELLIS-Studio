"""CPU contracts for Pixal3D staging and isolated ComfyUI child startup."""
import hashlib
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pixal3d_setup as setup


class LinuxStaging(TestCase):
    def setUp(self):
        data = self.enterContext(TemporaryDirectory())
        self.root = Path(data)
        self.runtime = self.root / 'pixal-test'
        self.uv = self.root / '.tools' / 'uv' / 'uv'
        self.uv.parent.mkdir(parents=True)
        self.uv.touch()
        self.enterContext(patch.multiple(setup, ROOT=self.root, RUNTIME=self.runtime))
        self.enterContext(patch.object(setup.sys, 'platform', 'linux'))
        self.enterContext(patch.object(setup.sys, 'version_info', (3, 11, 18)))
        self.enterContext(patch.object(setup.platform, 'machine', return_value='x86_64'))

    def test_only_stages_source_and_dependencies(self):
        with patch.object(setup, 'install_source') as source, patch.object(setup, 'install_dependencies') as deps:
            setup.prepare_linux_runtime({}, self.root)
            source.assert_called_once_with({}, self.root, False)
            deps.assert_called_once_with(self.root, linux=True)
        self.assertEqual(list(self.runtime.iterdir()), [])

    def test_refuses_to_change_an_installed_runtime(self):
        self.runtime.mkdir()
        (self.runtime / 'verified.json').write_text('{}')
        with patch.object(setup, 'install_source') as source:
            with self.assertRaisesRegex(RuntimeError, 'receipt was preserved'):
                setup.prepare_linux_runtime({})
            source.assert_not_called()

    def test_linux_wheels_are_hash_required_and_staged_atomically(self):
        self.runtime.mkdir()
        def install(command, **kwargs):
            self.assertEqual(Path(command[0]), self.uv)
            self.assertIn('--require-hashes', command)
            self.assertIn('--no-config', command)
            self.assertEqual(Path(command[-1]), setup.LINUX_LOCKFILE)
            self.assertFalse((self.runtime / 'deps').exists())
            Path(command[command.index('--target') + 1]).mkdir()
        with patch.object(setup.subprocess, 'run', side_effect=install) as run:
            setup.install_dependencies(None, linux=True)
            setup.install_dependencies(None, linux=True)
            self.assertEqual(run.call_count, 1)
        marker = self.runtime / 'deps/.studio-pixal3d-deps.json'
        self.assertEqual(json.loads(marker.read_text()), {
            'sha256': hashlib.sha256(setup.LINUX_LOCKFILE.read_bytes()).hexdigest()})

    def test_lock_uses_exact_artifacts_and_preserves_package_set(self):
        rows = [line for line in setup.LINUX_LOCKFILE.read_text().splitlines() if not line.startswith('#')]
        names = {name.lower() for name in re.findall(r'^([\w.-]+)==', setup.LOCKFILE.read_text(), re.M)}
        self.assertEqual({row.split()[0] for row in rows}, names)
        self.assertEqual(len(rows), len(names))
        for row in rows:
            self.assertRegex(row, r'^[\w.-]+ @ https://files\.pythonhosted\.org/\S+\.whl --hash=sha256:[0-9a-f]{64}$')
        self.assertIn('av-18.1.1-', next(row for row in rows if row.startswith('av @ ')))


class ChildBootstrap(TestCase):
    def test_child_keeps_comfy_directory_after_importing_comfy_options(self):
        """Reach the actual main.py entry point, stopping before server or GPU."""
        import pixal3d_comfy_run as runner
        for phase in ('geometry', 'refiner'):
            with self.subTest(phase=phase), TemporaryDirectory() as temporary:
                root = Path(temporary)
                comfy = root / 'Comfy directory with spaces'
                (comfy / 'comfy').mkdir(parents=True)
                (comfy / 'comfy/__init__.py').write_text('', encoding='utf-8')
                (comfy / 'comfy/options.py').write_text(
                    'import sys\nfrom pathlib import Path\n'
                    'def enable_args_parsing():\n'
                    '    stage = Path(sys.argv[sys.argv.index("--base-directory") + 1])\n'
                    '    (stage / "options-enabled").touch()\n', encoding='utf-8')
                (comfy / 'comfyui_version.py').write_text('__version__="0.45.4"\n', encoding='utf-8')
                (comfy / 'cuda_malloc.py').write_text('', encoding='utf-8')
                (comfy / 'main.py').write_text(
                    'import json, os, sys\nfrom pathlib import Path\n'
                    'stage = Path(sys.argv[sys.argv.index("--base-directory") + 1])\n'
                    'assert (stage / "options-enabled").is_file()\n'
                    '(stage / "main-reached.json").write_text(json.dumps(dict('
                    'entrypoint=__file__, arguments=sys.argv, u2net=os.environ.get("U2NET_HOME"))))\n'
                    'raise RuntimeError("Fixture stopped before server or model loading")\n', encoding='utf-8')
                cfg = dict(comfy=str(comfy), model_paths=str(root / 'models.yaml'), nodes=['fixture'])
                if phase == 'refiner':
                    cfg['hd'] = dict(deps=[str(root / 'overlay')], environment={}, u2net=str(root / 'u2net'))
                task = root / 'task.json'
                task.write_text(json.dumps(dict(runtime=cfg, prompt={}, phase=phase,
                                                work=str(root / 'work'), job=str(root / 'job'))), encoding='utf-8')
                with patch.object(sys, 'path', sys.path.copy()), patch.object(sys, 'argv', sys.argv.copy()), \
                        patch.dict(sys.modules), patch.dict('os.environ'):
                    for name in ('comfy', 'comfy.options', 'comfyui_version', 'cuda_malloc'):
                        sys.modules.pop(name, None)
                    with self.assertRaisesRegex(RuntimeError, 'Fixture stopped before server or model loading'):
                        runner._child(task)
                reached = json.loads((root / 'main-reached.json').read_text())
                self.assertEqual(Path(reached['entrypoint']), comfy / 'main.py')
                self.assertEqual(reached['arguments'][0], str(comfy / 'main.py'))
                self.assertIn('--offline', reached['arguments'])
                self.assertEqual('--whitelist-custom-nodes' in reached['arguments'], phase == 'geometry')
                if phase == 'refiner':
                    self.assertEqual(reached['u2net'], cfg['hd']['u2net'])


if __name__ == '__main__':
    main()
