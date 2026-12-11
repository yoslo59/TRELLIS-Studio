"""CPU contracts for candidate-view fidelity, publication, cancellation and recipe."""
import hashlib
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import image_views as views


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class RecipeContracts(unittest.TestCase):
    def test_import_needs_no_pillow_torch_or_runtime(self):
        code = (f'import sys;sys.path.insert(0,{str(ROOT)!r});import image_views;'
                "assert 'torch' not in sys.modules;assert 'PIL' not in sys.modules;"
                "assert 'fastapi' not in sys.modules")
        result = subprocess.run([sys.executable, '-I', '-B', '-c', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_camera_recipe_is_content_independent_and_opposite(self):
        prompts = views.prompts_for(90)
        self.assertEqual(tuple(prompts), ('left', 'back', 'right'))
        for role, angle in (('left', '+90'), ('back', '180'), ('right', '-90')):
            self.assertIn(angle + ' degrees', prompts[role])
            self.assertIn('Allow natural self-occlusion', prompts[role])
            self.assertIn('ORIGINAL hand, limb, support or mounting point', prompts[role])
            for content in ('Test44', 'samurai', 'katana', 'yellow', 'chain', 'car', 'vehicle'):
                # Whole words avoid the unrelated word "camera".
                self.assertNotIn(content.lower(), prompts[role].lower().split())
        self.assertIn('toward the LEFT edge', prompts['left'])
        self.assertIn('toward the RIGHT edge', prompts['right'])
        self.assertEqual(views.STEPS, 25)
        self.assertEqual(views.GUIDANCE, 4)
        self.assertEqual(views.DEFAULT_SEED, 12345)

    def test_forty_degree_views_do_not_request_ninety_degree_profiles(self):
        prompts = views.prompts_for(40)
        for role, angle in (('left', '+40'), ('right', '-40')):
            self.assertIn(angle + ' degrees', prompts[role])
            self.assertIn('Three-quarter view at 40 degrees', prompts[role])
            self.assertNotIn('Strict side view', prompts[role])
            self.assertNotIn('90 degrees', prompts[role])
        self.assertEqual(prompts['back'], views.prompts_for(90)['back'])

    def test_availability_reuses_existing_pins_without_loading_images(self):
        with patch.object(views, 'worker_python'), patch.object(views, '_runtime_spec') as pins:
            report = views.availability(ROOT)
        self.assertTrue(report['available'])
        self.assertEqual(report['roles'], ['left', 'back', 'right'])
        self.assertEqual(report['output_resolution'], 768)
        self.assertEqual(report['side_angles'], [40, 90])
        self.assertEqual(report['license'], views.base.LICENSE)
        pins.assert_called_once_with(ROOT)
        with patch.object(views, 'worker_python', side_effect=ValueError('Repair the native texture runtime.')):
            self.assertEqual(views.availability(ROOT)['reason'], 'Repair the native texture runtime.')


class ImageContracts(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.source = self.root / 'source.png'
        self.output = self.root / 'outputs'
        self.output.mkdir()
        (self.output / 'settings.json').write_text('preserve metadata', encoding='utf-8')
        Image.new('RGBA', (320, 160), (255, 0, 0, 128)).save(self.source)
        self.spec = SimpleNamespace(hashes={'base': 'pinned'}, dependencies=())

    @staticmethod
    def pixels(*_):
        return ({role: Image.new('RGB', (768, 768), color) for role, color in
                 zip(views.ROLES, ('#204060', '#809020', '#a05040'))}, {'timings_seconds': {}})

    def generate(self, implementation=None, **options):
        with patch.object(views, '_runtime_spec', return_value=self.spec), patch.object(
                views, '_generate_pixels', side_effect=implementation or self.pixels):
            return views.generate_views(self.source, self.output, runtime_root=self.root, **options)

    def assert_no_images(self):
        self.assertFalse(any((self.output / (role + '.png')).exists() for role in views.ROLES))
        work = self.output / 'work'
        if work.exists():
            self.assertEqual(list(work.iterdir()), [])
        self.assertEqual((self.output / 'settings.json').read_text(encoding='utf-8'), 'preserve metadata')

    def test_reference_preserves_aspect_and_composites_alpha_on_neutral_gray(self):
        original = self.source.read_bytes()
        prepared = views.prepare_source(self.source)
        self.assertEqual(prepared.original_size, (320, 160))
        self.assertEqual(prepared.image.size, (768, 768))
        self.assertEqual(prepared.content_box, (0, 192, 768, 576))
        self.assertEqual(prepared.image.getpixel((0, 0)), (128, 128, 128))
        self.assertEqual(prepared.image.getpixel((384, 384)), (192, 64, 64))
        self.assertTrue(prepared.alpha_composited)
        self.assertEqual(self.source.read_bytes(), original)

    def test_exif_orientation_is_applied_before_dimensions_and_framing(self):
        image = Image.new('RGB', (160, 80), '#803020')
        exif = Image.Exif()
        exif[274] = 6
        image.save(self.source, exif=exif)
        prepared = views.prepare_source(self.source)
        self.assertEqual(prepared.original_size, (80, 160))
        self.assertEqual(prepared.content_box, (192, 0, 576, 768))

    def test_three_rgb_candidates_keep_original_source_and_role_metadata(self):
        original = sha(self.source)
        report = self.generate(side_angle=40)
        self.assertEqual(sha(self.source), original)
        self.assertEqual(report['source_sha256'], original)
        self.assertTrue(report['source_unchanged'])
        self.assertFalse(report['alpha_restored'])
        self.assertEqual(report['source_size'], [320, 160])
        self.assertEqual(report['content_box'], [0, 192, 768, 576])
        self.assertEqual(report['model_sha256'], {'base': 'pinned'})
        self.assertEqual([item['azimuth'] for item in report['views']], [40, 180, -40])
        self.assertEqual([item['role'] for item in report['views']], list(views.ROLES))
        for item in report['views']:
            target = self.output / item['filename']
            self.assertEqual(item['sha256'], sha(target))
            self.assertEqual((item['width'], item['height']), (768, 768))
            with Image.open(target) as image:
                self.assertEqual(image.mode, 'RGB')
                self.assertEqual(image.size, (768, 768))
        self.assertFalse((self.output / 'result.json').exists())

    def test_validation_prevents_expensive_loading_for_invalid_seed_and_angle(self):
        with patch.object(views, '_runtime_spec') as runtime:
            for seed in (True, -1, 2147483648, 1.5):
                with self.subTest(seed=seed), self.assertRaises(ValueError):
                    views.generate_views(self.source, self.output, runtime_root=self.root, seed=seed)
            for angle in (True, 0, 45, 90.0, '90'):
                with self.subTest(angle=angle), self.assertRaises(ValueError):
                    views.generate_views(self.source, self.output, runtime_root=self.root, side_angle=angle)
            runtime.assert_not_called()
        self.assert_no_images()

    def test_cancellation_prevents_loading_and_discards_completed_batch(self):
        with patch.object(views, '_runtime_spec') as runtime, self.assertRaises(InterruptedError):
            views.generate_views(self.source, self.output, runtime_root=self.root, cancelled=lambda: True)
        runtime.assert_not_called()
        stopped = False
        def finish(*args):
            nonlocal stopped
            stopped = True
            return self.pixels()
        with self.assertRaises(InterruptedError):
            self.generate(finish, cancelled=lambda: stopped)
        self.assert_no_images()

    def test_changed_source_is_retained_and_no_candidate_is_published(self):
        def change(*_):
            Image.new('RGB', (320, 160), 'blue').save(self.source)
            return self.pixels()
        with self.assertRaisesRegex(ValueError, 'source image changed'):
            self.generate(change)
        with Image.open(self.source) as source:
            self.assertEqual(source.getpixel((0, 0)), (0, 0, 255))
        self.assert_no_images()

    def test_existing_candidates_are_never_overwritten(self):
        target = self.output / 'back.png'
        target.write_bytes(b'keep manually uploaded data')
        with patch.object(views, '_runtime_spec') as runtime, self.assertRaisesRegex(ValueError, 'new files'):
            views.generate_views(self.source, self.output, runtime_root=self.root)
        runtime.assert_not_called()
        self.assertEqual(target.read_bytes(), b'keep manually uploaded data')
        self.assertFalse((self.output / 'left.png').exists())

    def test_failure_after_first_publication_rolls_back_only_this_attempt(self):
        def fail(message, percentage):
            if message == 'Saving the back reference':
                self.assertTrue((self.output / 'left.png').exists())
                raise OSError('Simulated publication failure')
        with self.assertRaisesRegex(OSError, 'publication failure'):
            self.generate(progress=fail)
        self.assert_no_images()

    def test_post_publication_cancellation_or_source_change_rolls_back_all_three(self):
        stopped = False
        def cancel(message, percentage):
            nonlocal stopped
            if percentage == 100:
                stopped = True
        with self.assertRaises(InterruptedError):
            self.generate(progress=cancel, cancelled=lambda: stopped)
        self.assert_no_images()
        def change(message, percentage):
            if percentage == 100:
                Image.new('RGB', (320, 160), 'green').save(self.source)
        with self.assertRaisesRegex(ValueError, 'source image changed'):
            self.generate(progress=change)
        self.assert_no_images()

    def test_partial_or_wrong_sized_backend_results_fail_as_a_batch(self):
        partial = self.pixels()[0]
        partial.pop('right')
        with self.assertRaisesRegex(ValueError, 'incomplete set'):
            self.generate(lambda *_: (partial, {}))
        self.assert_no_images()
        wrong = self.pixels()[0]
        wrong['back'] = Image.new('RGB', (64, 64))
        with self.assertRaisesRegex(ValueError, 'unexpected image dimensions'):
            self.generate(lambda *_: (wrong, {}))
        self.assert_no_images()

    def test_oversized_generated_file_rejects_the_whole_set(self):
        save = Image.Image.save
        def oversized(image, target, *args, **kwargs):
            save(image, target, *args, **kwargs)
            with Path(target).open('ab') as stream:
                stream.write(b'x' * 8192)
        with patch.object(views, 'MAX_SOURCE_BYTES', 4096), patch.object(Image.Image, 'save', oversized):
            with self.assertRaisesRegex(ValueError, '25 MB reference limit'):
                self.generate()
        self.assert_no_images()

    def test_unsupported_or_empty_inputs_fail_before_runtime(self):
        with patch.object(views, '_runtime_spec') as runtime:
            for size in ((15, 80), (900, 80)):
                Image.new('RGB', size).save(self.source)
                with self.subTest(size=size), self.assertRaises(ValueError):
                    views.generate_views(self.source, self.output, runtime_root=self.root)
            Image.new('RGBA', (64, 64), (0, 0, 0, 0)).save(self.source)
            with self.assertRaisesRegex(ValueError, 'visible subject'):
                views.generate_views(self.source, self.output, runtime_root=self.root)
            Image.new('RGB', (64, 64)).save(self.source, format='BMP')
            with self.assertRaisesRegex(ValueError, 'still PNG'):
                views.generate_views(self.source, self.output, runtime_root=self.root)
            runtime.assert_not_called()
        self.assert_no_images()

    def test_animated_and_oversized_sources_are_rejected(self):
        frames = [Image.new('RGB', (64, 64), color) for color in ('red', 'blue')]
        frames[0].save(self.source, format='PNG', save_all=True, append_images=frames[1:], duration=100)
        with self.assertRaisesRegex(ValueError, 'still PNG'):
            self.generate()
        Image.new('RGB', (64, 64)).save(self.source)
        with patch.object(views, 'MAX_SOURCE_BYTES', 4), patch.object(views, '_runtime_spec') as runtime:
            with self.assertRaisesRegex(ValueError, '25 MB'):
                views.generate_views(self.source, self.output, runtime_root=self.root)
        runtime.assert_not_called()
        self.assert_no_images()


if __name__ == '__main__':
    unittest.main()
