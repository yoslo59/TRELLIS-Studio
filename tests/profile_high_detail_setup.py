"""Verify Windows weight selection and reuse on disposable installations without downloads."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from installer import install_profile_high_detail as profile


class HighDetailSetup(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.archive = self.root / 'dino.zip'
        self.rows = []
        with ZipFile(self.archive, 'w') as archive:
            for name in ('config.json', 'model.safetensors'):
                data = name.encode()
                archive.writestr('dinov3/' + name, data)
                self.rows.append({'path': (profile.hd.DINO / name).as_posix(), 'bytes': len(data),
                                  'sha256': hashlib.sha256(data).hexdigest(), 'archive': 'dino.zip'})
        manifest = self.root / 'manifest.json'
        manifest.write_text(json.dumps({'assets': [{'path': 'unused-model'}, {'path': 'dino.zip'}]}))
        stack.enter_context(patch.object(profile.setup, 'MANIFEST', manifest))
        stack.enter_context(patch.object(profile.hd, '_foundation_weights', return_value=({}, self.rows)))
        self.fetch = stack.enter_context(patch.object(profile, 'fetch_asset', return_value=self.archive))

    def test_new_install_extracts_only_dino_under_models_and_reuses_it_on_retry(self):
        target = profile.install_dino(self.root)
        self.assertEqual(target, profile.hd.WEIGHTS / 'Trellis2/dinov3')
        self.fetch.assert_called_once_with(self.root, {'path': 'dino.zip'}, 'dino.zip')
        self.fetch.reset_mock()
        self.assertEqual(profile.install_dino(self.root), target)
        self.fetch.assert_not_called()
        (self.root / target / 'model.safetensors').write_bytes(b'damaged')
        with self.assertRaises(ValueError):
            profile.install_dino(self.root)
        self.assertEqual((self.root / target / 'model.safetensors').read_bytes(), b'damaged')

    def test_upgrade_uses_verified_foundation_encoder_in_place(self):
        directory = self.root / profile.hd.DINO
        directory.mkdir(parents=True)
        for row in self.rows:
            path = self.root / row['path']
            path.write_bytes(path.name.encode())
        self.assertEqual(profile.install_dino(self.root), profile.hd.DINO)
        self.fetch.assert_not_called()
        self.assertFalse((self.root / profile.hd.WEIGHTS).exists())

    def test_partial_upgrade_only_publishes_missing_members(self):
        destination = self.root / profile.hd.DINO
        destination.mkdir(parents=True)
        checkpoint = destination / 'model.safetensors'
        checkpoint.write_bytes(b'damaged')
        with self.assertRaises(ValueError):
            profile.install_dino(self.root)
        self.fetch.assert_not_called()
        self.assertEqual(checkpoint.read_bytes(), b'damaged')
        checkpoint.write_bytes(checkpoint.name.encode())
        before = checkpoint.stat().st_mtime_ns
        self.assertEqual(profile.install_dino(self.root), profile.hd.DINO)
        self.assertEqual(checkpoint.stat().st_mtime_ns, before)
        self.assertEqual((destination / 'config.json').read_bytes(), b'config.json')

    def test_pixal_hd_skips_native_birefnet_and_native_ultratex(self):
        with patch.object(profile, 'cuda_runtime'), patch.object(profile.hd, 'verify'), \
                patch.object(profile.pixal_hd_comfy_sources, 'verify') as pixal, \
                patch.object(profile, 'prepare_native_texture') as native:
            profile.ensure(self.root, native=False, pixal=True, verify_only=True)
            pixal.assert_called_once_with(self.root)
            native.assert_not_called()
            profile.ensure(self.root, native=True, pixal=False, verify_only=True)
            native.assert_called_once_with(self.root, verify_only=True)
            self.assertEqual(pixal.call_count, 1)

    def test_ultratex_upgrade_preserves_verified_witness_and_rejects_modified_sources(self):
        texture = profile.texture
        data = {'models': [], 'source_revisions': {'upstream': 'revision'},
                'source_files': [{'path': 'sources/flux2.py', 'sha256': 'pinned'}]}
        expected = texture._source_receipt(data)
        installed = dict(expected, files=expected['files'].copy(), gpu_witness={'verified': True})
        directory = self.root / texture.RUNTIME
        for name in texture.LEGACY_WITNESS_FILES:
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'[]' if name == 'model-manifest.json' else name.encode())
            installed['files'][name] = hashlib.sha256(path.read_bytes()).hexdigest()
        receipt = directory / 'source-manifest.json'
        original = json.dumps(installed).encode()
        receipt.write_bytes(original)
        self.assertTrue(texture._matches_source_receipt(self.root, installed, expected))
        with patch.object(texture, 'manifest', return_value=data), patch.object(texture, '_verify_license'), \
                patch.object(texture, '_install_dependencies'), patch.object(texture, 'install_sources'), \
                patch.object(texture, '_probe'), patch.object(texture, 'fetch_asset') as download:
            texture.install(self.root)
        download.assert_not_called()
        self.assertEqual(receipt.read_bytes(), original)
        self.assertEqual((directory / 'model-manifest.json').read_bytes(), b'[]')
        files = installed['files']
        for changes in ({'sources/flux2.py': 'changed'}, {'unknown.py': 'extra'}):
            self.assertFalse(texture._matches_source_receipt(self.root, dict(installed, files=files | changes), expected))
        (directory / 'native_ultratex_models.py').write_bytes(b'changed')
        self.assertFalse(texture._matches_source_receipt(self.root, installed, expected))


if __name__ == '__main__':
    unittest.main()
