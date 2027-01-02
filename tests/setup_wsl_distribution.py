"""WSL distribution selection, precedence and persistence checks; no install runs here."""
from contextlib import ExitStack, redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase, main
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('studio_setup', ROOT / 'installer/setup.py')
setup = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup)


class WslDistributionTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='wsl-distro-setup-')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / 'installer').mkdir()
        shutil.copyfile(ROOT / 'installer/gpu-runtime-profiles.json',
                        self.root / 'installer/gpu-runtime-profiles.json')
        self.uv = self.root / 'uv.exe'
        self.uv.write_bytes(b'')

    def invoke_setup(self, *arguments, initial_config=None, run_side_effect=None,
                     install_rig_side_effect=None, mock_verify=True):
        if initial_config is not None:
            (self.root / 'config').mkdir(exist_ok=True)
            (self.root / 'config/runtime.json').write_text(json.dumps(initial_config), encoding='utf-8')
        mocks = {
            'select_gpu': MagicMock(),
            'forward_gpu_to_wsl': MagicMock(),
            'detect_windows_package_plan': MagicMock(return_value=('ada', 'torch28-cu128', {})),
            'source': MagicMock(),
            'ensure_venvs': MagicMock(return_value=self.root / '.venv/Scripts/python.exe'),
            'install_native_packages': MagicMock(),
            'run': MagicMock(side_effect=run_side_effect),
            'ensure_web': MagicMock(),
            'download_assets': MagicMock(),
            'record_workshop': MagicMock(),
            'install_rig': MagicMock(side_effect=install_rig_side_effect),
            'verify_rig': MagicMock(),
            'bundled_web': MagicMock(return_value=True),
        }
        if mock_verify:
            mocks['verify'] = MagicMock()
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ))
            os.environ.pop('TRELLIS_TORCH_PLAN', None)
            stack.enter_context(patch.dict(sys.modules, {'studio_import': SimpleNamespace(find_blender=lambda: '/blender')}))
            stack.enter_context(patch.object(sys, 'argv', ['setup.py', *arguments]))
            stack.enter_context(patch.object(setup, 'WINDOWS', True))
            stack.enter_context(patch.object(sys, 'platform', 'win32'))
            stack.enter_context(patch.object(setup.platform, 'machine', return_value='AMD64'))
            stack.enter_context(patch.object(setup, 'ROOT', self.root))
            stack.enter_context(patch.object(setup.shutil, 'disk_usage', return_value=SimpleNamespace(free=10**15)))
            for name, mock in mocks.items():
                stack.enter_context(patch.object(setup, name, mock))
            stack.enter_context(redirect_stdout(io.StringIO()))
            setup.main()
        return mocks

    def test_explicit_distribution_overrides_stale_runtime_config(self):
        mocks = self.invoke_setup(
            '--uv', str(self.uv), '--accept-dinov3-license', '--wsl-distribution', 'Ubuntu',
            initial_config={'wsl_distribution': 'Ubuntu-22.04', 'keep': 1},
        )
        wsl_calls = [call.args for call in mocks['run'].call_args_list if call.args and call.args[0] == 'wsl.exe']
        self.assertEqual(wsl_calls, [('wsl.exe', '-d', 'Ubuntu', '--exec', 'true')])
        mocks['install_rig'].assert_called_once()
        self.assertEqual(mocks['install_rig'].call_args.args[1], 'Ubuntu')
        saved = json.loads((self.root / 'config/runtime.json').read_text(encoding='utf-8'))
        self.assertEqual(saved, {'wsl_distribution': 'Ubuntu', 'keep': 1})

    def test_runtime_config_not_written_before_wsl_probe_succeeds(self):
        def fail_wsl(*args, **kwargs):
            if args and args[0] == 'wsl.exe':
                raise subprocess.CalledProcessError(4294967295, list(args))

        with self.assertRaises(subprocess.CalledProcessError):
            self.invoke_setup('--uv', str(self.uv), '--accept-dinov3-license', run_side_effect=fail_wsl)
        self.assertFalse((self.root / 'config/runtime.json').exists())

        existed_during_probe = []

        def check_order(*args, **kwargs):
            if args and args[0] == 'wsl.exe':
                existed_during_probe.append((self.root / 'config/runtime.json').exists())

        self.invoke_setup('--uv', str(self.uv), '--accept-dinov3-license', '--wsl-distribution', 'Ubuntu',
                          run_side_effect=check_order)
        self.assertEqual(existed_during_probe, [False])
        saved = json.loads((self.root / 'config/runtime.json').read_text(encoding='utf-8'))
        self.assertEqual(saved, {'wsl_distribution': 'Ubuntu'})

    def test_rig_only_honors_saved_and_explicit_distribution(self):
        mocks = self.invoke_setup('--rig-only', initial_config={'wsl_distribution': 'Ubuntu'})
        mocks['install_rig'].assert_called_once()
        self.assertEqual(mocks['install_rig'].call_args.args[1], 'Ubuntu')

        mocks = self.invoke_setup('--rig-only', '--verify-only')
        mocks['verify_rig'].assert_called_once_with('Ubuntu')

        mocks = self.invoke_setup(
            '--rig-only', '--wsl-distribution', 'Ubuntu',
            initial_config={'wsl_distribution': 'Ubuntu-22.04', 'keep': 1},
        )
        self.assertEqual(mocks['install_rig'].call_args.args[1], 'Ubuntu')
        saved = json.loads((self.root / 'config/runtime.json').read_text(encoding='utf-8'))
        self.assertEqual(saved, {'wsl_distribution': 'Ubuntu', 'keep': 1})

        mocks = self.invoke_setup('--rig-only', '--verify-only', '--wsl-distribution', 'Ubuntu-Custom')
        mocks['verify_rig'].assert_called_once_with('Ubuntu-Custom')

    def test_verify_only_honors_saved_and_explicit_distribution(self):
        mocks = self.invoke_setup('--verify-only', initial_config={'wsl_distribution': 'Ubuntu'}, mock_verify=False)
        mocks['verify_rig'].assert_called_once_with('Ubuntu')

        mocks = self.invoke_setup('--verify-only', '--wsl-distribution', 'Ubuntu',
                                  initial_config={'wsl_distribution': 'Ubuntu-22.04'}, mock_verify=False)
        mocks['verify_rig'].assert_called_once_with('Ubuntu')

    def test_install_studio_ps1_forwards_wsl_distribution_only_when_provided(self):
        script_text = (ROOT / 'Install-Studio.ps1').read_text(encoding='utf-8-sig')
        self.assertIn("[string]$WslDistribution=''", script_text)
        self.assertIn("if ($WslDistribution) { $taskArguments+=@('--wsl-distribution',$WslDistribution) }", script_text)
        if os.name != 'nt':
            return
        powershell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        self.assertTrue(powershell.is_file(), 'Windows PowerShell 5.1 is required on Windows.')
        with TemporaryDirectory(prefix='install-studio-ps1-') as fixture_dir:
            install_root = Path(fixture_dir) / 'Studio'
            for relative in ('.tools/uv', '.venv/Scripts', 'installer'):
                (install_root / relative).mkdir(parents=True)
            shutil.copyfile(ROOT / 'Install-Studio.ps1', install_root / 'Install-Studio.ps1')
            (install_root / 'installer/manifest.json').write_text('{}', encoding='utf-8')
            (install_root / 'Start-Studio.ps1').write_text("throw 'NoLaunch was ignored.'\n", encoding='utf-8')
            stub_python = install_root / '.venv/Scripts/python.exe'
            stub_uv = install_root / '.tools/uv/uv.exe'
            args_file = Path(fixture_dir) / 'setup-args.txt'
            compile_script = (
                "Add-Type -OutputAssembly $env:TRELLIS_SETUP_TEST_PYTHON -OutputType ConsoleApplication -TypeDefinition @'\n"
                "using System;\n"
                "using System.IO;\n"
                "public static class SetupArgsFixture {\n"
                "    public static void Main(string[] args) {\n"
                "        string exe = Path.GetFileNameWithoutExtension(Environment.GetCommandLineArgs()[0]);\n"
                "        if (string.Equals(exe, \"uv\", StringComparison.OrdinalIgnoreCase)) {\n"
                "            if (args.Length > 1 && args[1] == \"find\") {\n"
                "                Console.WriteLine(Environment.GetEnvironmentVariable(\"TRELLIS_SETUP_TEST_PYTHON\"));\n"
                "            }\n"
                "            return;\n"
                "        }\n"
                "        File.WriteAllLines(Environment.GetEnvironmentVariable(\"TRELLIS_SETUP_TEST_ARGS\"), args);\n"
                "    }\n"
                "}\n"
                "'@\n"
            )
            env = {
                **os.environ,
                'TRELLIS_SETUP_TEST_PYTHON': str(stub_python),
                'TRELLIS_SETUP_TEST_ARGS': str(args_file),
            }
            subprocess.run([str(powershell), '-NoProfile', '-NonInteractive', '-Command', compile_script],
                           env=env, check=True, capture_output=True, text=True, timeout=30)
            shutil.copyfile(stub_python, stub_uv)

            def run_ps1(*ps_args):
                args_file.unlink(missing_ok=True)
                subprocess.run(
                    [str(powershell), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                     '-File', str(install_root / 'Install-Studio.ps1'), *ps_args],
                    env=env, check=True, capture_output=True, text=True, timeout=30,
                )
                return args_file.read_text(encoding='utf-8').splitlines()

            default_workshop = run_ps1('-WorkshopOnly', '-NoLaunch')
            self.assertNotIn('--wsl-distribution', default_workshop)

            explicit_workshop = run_ps1('-WorkshopOnly', '-NoLaunch', '-WslDistribution', 'Ubuntu')
            index = explicit_workshop.index('--wsl-distribution')
            self.assertEqual(explicit_workshop[index + 1], 'Ubuntu')

            default_verify = run_ps1('-VerifyOnly')
            self.assertNotIn('--wsl-distribution', default_verify)

            explicit_verify = run_ps1('-VerifyOnly', '-WslDistribution', 'Ubuntu')
            index = explicit_verify.index('--wsl-distribution')
            self.assertEqual(explicit_verify[index + 1], 'Ubuntu')


if __name__ == '__main__':
    main()
