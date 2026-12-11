"""CPU contracts for clay input fidelity, cancellation, publication and base loading."""
import ast
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import image_clay as clay


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class ImageContracts(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / 'source.png'
        self.output = self.root / 'clay.png'
        Image.new('RGB', (333, 201), (90, 30, 180)).save(self.source)
        self.spec = SimpleNamespace(hashes={'base': 'pinned'}, dependencies=())

    def generate(self, implementation=None, **options):
        if implementation is None:
            implementation = lambda prepared, *_: (prepared.image.copy(), {'timings_seconds': {}})
        with patch.object(clay, '_runtime_spec', return_value=self.spec), patch.object(
                clay, '_generate_pixels', side_effect=implementation):
            return clay.generate_clay(self.source, self.output, runtime_root=self.root, **options)

    def test_import_needs_only_the_standard_library(self):
        code = (f"import sys;sys.path.insert(0,{str(ROOT)!r});import image_clay;"
                "assert 'torch' not in sys.modules;assert 'PIL' not in sys.modules")
        result = subprocess.run([sys.executable, '-I', '-B', '-c', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_non_grid_source_retains_framing_and_output_dimensions(self):
        original = sha(self.source)
        prepared = clay.prepare_source(self.source)
        self.assertEqual(prepared.original_size, (333, 201))
        self.assertEqual(prepared.image.width, 1024)
        self.assertEqual(prepared.image.height % 16, 0)
        left, top, right, bottom = prepared.content_box
        self.assertEqual(right - left, 1024)
        self.assertLessEqual(abs((bottom - top) / (right - left) - 201 / 333), 1 / 1024)
        report = self.generate()
        with Image.open(self.output) as result:
            self.assertEqual(result.size, (333, 201))
        self.assertEqual(sha(self.source), original)
        self.assertEqual(report['source_sha256'], original)
        self.assertEqual(report['output_sha256'], sha(self.output))
        self.assertFalse(any((self.root / 'work').iterdir()))

    def test_transparency_is_preserved_exactly_at_original_size(self):
        source = Image.new('RGBA', (69, 37), (15, 30, 45, 255))
        alpha = Image.new('L', source.size, 0)
        for column in range(source.width):
            alpha.paste(round(column * 255 / (source.width - 1)), (column, 0, column + 1, source.height))
        source.putalpha(alpha)
        source.save(self.source)
        report = self.generate()
        with Image.open(self.output) as result:
            self.assertEqual(result.getchannel('A').tobytes(), alpha.tobytes())
        self.assertTrue(report['alpha_preserved'])

    def test_jpeg_orientation_defines_output_dimensions(self):
        self.source = self.root / 'source.jpg'
        source = Image.new('RGB', (120, 80))
        exif = Image.Exif()
        exif[274] = 6
        source.save(self.source, exif=exif)
        report = self.generate()
        self.assertEqual(report['source_size'], [80, 120])
        with Image.open(self.output) as result:
            self.assertEqual(result.size, (80, 120))

    def test_cancellation_prevents_loading_or_output(self):
        with patch.object(clay, '_runtime_spec') as runtime:
            with self.assertRaises(InterruptedError):
                clay.generate_clay(self.source, self.output, runtime_root=self.root, cancelled=lambda: True)
        runtime.assert_not_called()
        self.assertFalse(self.output.exists())

    def test_cancellation_after_generation_discards_candidate(self):
        stopped = False
        def finish(prepared, *_):
            nonlocal stopped
            stopped = True
            return prepared.image.copy(), {}
        with self.assertRaises(InterruptedError):
            self.generate(finish, cancelled=lambda: stopped)
        self.assertFalse(self.output.exists())
        self.assertFalse(any((self.root / 'work').iterdir()))

    def test_changed_source_is_not_published(self):
        def changed(prepared, *_):
            Image.new('RGB', (333, 201), 'red').save(self.source)
            return prepared.image.copy(), {}
        with self.assertRaisesRegex(ValueError, 'source image changed'):
            self.generate(changed)
        self.assertFalse(self.output.exists())

    def test_existing_output_and_source_are_never_overwritten(self):
        self.output.write_bytes(b'keep')
        with self.assertRaises(ValueError):
            self.generate()
        self.assertEqual(self.output.read_bytes(), b'keep')
        with self.assertRaises(ValueError):
            clay.generate_clay(self.source, self.source, runtime_root=self.root)

    def test_wrong_generator_dimensions_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'unexpected image dimensions'):
            self.generate(lambda *_: (Image.new('RGB', (64, 64)), {}))
        self.assertFalse(self.output.exists())

    def test_oversized_png_is_not_published(self):
        limit = max(1024, self.source.stat().st_size + 16)
        save = Image.Image.save
        def oversized(image, file, *args, **kwargs):
            save(image, file, *args, **kwargs)
            with Path(file).open('ab') as stream:
                stream.write(b'x' * (limit + 1))
        with patch.object(clay, 'MAX_SOURCE_BYTES', limit), patch.object(Image.Image, 'save', oversized):
            with self.assertRaisesRegex(ValueError, '25 MB reference limit'):
                self.generate()
        self.assertFalse(self.output.exists())
        self.assertFalse(any((self.root / 'work').iterdir()))

    def test_image_limits_and_formats_fail_before_runtime(self):
        for size in ((15, 80), (900, 80)):
            Image.new('RGB', size).save(self.source)
            with self.subTest(size=size), self.assertRaises(ValueError):
                clay.prepare_source(self.source)
        Image.new('RGB', (64, 64)).save(self.source)
        with patch.object(clay, 'MAX_SOURCE_BYTES', 4), self.assertRaises(ValueError):
            clay.prepare_source(self.source)
        with patch.object(clay, 'MAX_SOURCE_PIXELS', 100), self.assertRaises(ValueError):
            clay.prepare_source(self.source)
        Image.new('RGBA', (64, 64), (0, 0, 0, 0)).save(self.source)
        with self.assertRaisesRegex(ValueError, 'visible subject'):
            clay.prepare_source(self.source)
        Image.new('RGB', (64, 64)).save(self.source, format='BMP')
        with self.assertRaisesRegex(ValueError, 'PNG, JPEG or WebP'):
            clay.prepare_source(self.source)

    def test_animation_is_rejected(self):
        frames = [Image.new('RGB', (64, 64), color) for color in ('red', 'blue')]
        frames[0].save(self.source, format='PNG', save_all=True, append_images=frames[1:], duration=100)
        with self.assertRaisesRegex(ValueError, 'still PNG'):
            clay.prepare_source(self.source)

    def test_seed_validation_rejects_bool_and_out_of_range(self):
        for seed in (True, -1, 2147483648, 1.5):
            with self.subTest(seed=seed), self.assertRaises(ValueError):
                self.generate(seed=seed)

    def test_missing_source_has_a_readable_refusal(self):
        self.source.unlink()
        with self.assertRaisesRegex(ValueError, 'not available'):
            self.generate()


class RuntimePins(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.code = self.root / 'code'
        environment = self.root / '.tools/wtivo/runtime'
        executable = environment / ('Scripts/python.exe' if clay.os.name == 'nt' else 'bin/python')
        executable.parent.mkdir(parents=True)
        executable.write_bytes(b'python fixture')
        (environment / 'pyvenv.cfg').write_text('version_info = 3.12\n', encoding='utf-8')
        manifest = dict(schema=1, source_files=[], models=[])
        for relative in clay.SOURCE_FILES:
            path = self.root / 'runtime/native-game-texture' / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'fixed source')
            manifest['source_files'].append(dict(path=relative, bytes=path.stat().st_size, sha256=sha(path)))
        for relative in clay.MODEL_FILES.values():
            path = self.root / 'models/native-game-texture' / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'weight')
            manifest['models'].append(dict(path=relative, bytes=6, sha256=sha(path)))
        target = self.code / 'installer/native-ultratex-manifest.json'
        target.parent.mkdir(parents=True)
        target.write_text(json.dumps(manifest), encoding='utf-8')
        self.addCleanup(patch.stopall)
        patch.object(clay, 'CODE_ROOT', self.code).start()
        patch('native_ultratex.dependencies.dependency_paths', return_value=()).start()

    def test_base_runtime_needs_no_adapters_and_checks_content_before_running(self):
        report = clay.availability(self.root)
        self.assertTrue(report['available'], report)
        spec = clay._runtime_spec(self.root, verify_weights=True)
        self.assertEqual(set(spec.hashes), set(clay.MODEL_FILES.values()))
        spec.assets.backbone.write_bytes(b'broken')
        with self.assertRaisesRegex(ValueError, 'Repair.*texture weights'):
            clay._runtime_spec(self.root, verify_weights=True)

    def test_modified_source_runtime_is_unavailable(self):
        source = self.root / 'runtime/native-game-texture/sources/flux2.py'
        source.write_bytes(b'other source')
        self.assertFalse(clay.availability(self.root)['available'])

    def test_cancel_during_hash_verification(self):
        with self.assertRaises(InterruptedError):
            clay._runtime_spec(self.root, verify_weights=True, cancelled=lambda: True)

    def test_worker_python_excludes_an_incompatible_app_interpreter(self):
        self.assertIn('.tools', clay.worker_python(self.root).parts)
        (self.root / '.tools/wtivo/runtime/pyvenv.cfg').write_text('version = 3.11\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Python 3.12'):
            clay.worker_python(self.root)
        self.assertFalse(clay.availability(self.root)['available'])


class BaseModelLoader(unittest.TestCase):
    def load(self, branch):
        source = ROOT / 'native_ultratex/native_ultratex_models.py'
        function = next(node for node in ast.parse(source.read_text(encoding='utf-8')).body
                        if isinstance(node, ast.FunctionDef) and node.name == 'load_klein_gguf')
        class Linear:
            bias = None
        class Model:
            def state_dict(self): return {'layer.weight': SimpleNamespace(shape=(2, 3))}
            def named_modules(self): return [('layer', Linear())]
            def set_submodule(self, name, value): self.layer = value
            def load_state_dict(self, *args, **kwargs): pass
            def eval(self): return self
        asset = SimpleNamespace(backbone='base.gguf', adapter=Mock(return_value='texture.safetensors'))
        adapter = (SimpleNamespace(shape=(2, 1)), SimpleNamespace(shape=(1, 3)), 1.0)
        lora = Mock(return_value={'layer': adapter})
        namespace = dict(torch=SimpleNamespace(device=lambda *_: nullcontext()), nn=SimpleNamespace(Linear=Linear),
                         GGUFReader=lambda *_: SimpleNamespace(tensors=[SimpleNamespace(name='layer.weight')]),
                         PackedTensor=lambda *_: SimpleNamespace(shape=(2, 3)), load_lora=lora,
                         PackedLinear=lambda weight, bias, adapter, *a, **k: SimpleNamespace(adapter=adapter))
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(source), 'exec'), namespace)
        model = namespace['load_klein_gguf'](asset, SimpleNamespace(Flux2=lambda *_: Model(), Klein9BParams=lambda: None),
                                             None, branch, device='cpu', dtype='float32')
        return asset, lora, model, adapter

    def test_base_branch_does_not_read_an_adapter(self):
        assets, lora, model, _ = self.load(None)
        assets.adapter.assert_not_called()
        lora.assert_not_called()
        self.assertIsNone(model.layer.adapter)

    def test_existing_texture_branch_keeps_its_adapter(self):
        assets, lora, model, adapter = self.load('albedo')
        assets.adapter.assert_called_once_with('albedo')
        lora.assert_called_once_with('texture.safetensors')
        self.assertIs(model.layer.adapter, adapter)


if __name__ == '__main__':
    unittest.main()
