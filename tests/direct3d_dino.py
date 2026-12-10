"""Verify an offline encoder and resume its pinned optional download with synthetic responses."""

import hashlib
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from installer import direct3d_dino as installer


class Direct3DDino(unittest.TestCase):
    def test_pins_match_the_expected_encoder(self):
        manifest = installer._manifest()
        weight = next(entry for entry in manifest['files'] if entry['name'] == 'model.safetensors')
        self.assertEqual(weight['bytes'], 3_362_432_800)
        self.assertEqual(manifest['upstream_revision'], 'c807c9eeea853df70aec4069e6f56b28ddc82acc')
        self.assertEqual(manifest['repository'], 'Yoslo59/TRELLIS-Studio-models')
        self.assertRegex(manifest['revision'], r'^[0-9a-f]{40}$')

    def test_resume_and_verify_without_replacing_files(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = root / 'models' / installer.DIRECTORY
            directory.mkdir(parents=True)
            manifest = installer._manifest()
            manifest.update(repository='fixture/models', revision='a' * 40)
            data = {entry['name']: entry['name'].encode() * 32 for entry in manifest['files']}
            for entry in manifest['files']:
                payload = data[entry['name']]
                entry.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
            source = root / 'fixture.json'
            source.write_text(json.dumps(manifest), encoding='utf-8')
            partial = directory / 'model.safetensors.part'
            partial.write_bytes(data['model.safetensors'][:17])
            requests = {}

            def open_download(request):
                name = request.full_url.rsplit('/', 1)[1]
                self.assertEqual(request.full_url, f"https://huggingface.co/fixture/models/resolve/{'a' * 40}/"
                                                   f"{installer.DIRECTORY}/{name}")
                offset = int(request.get_header('Range').split('=')[1][:-1])
                requests[name] = offset
                payload = data[name]
                result = io.BytesIO(payload[offset:])
                result.status = 206 if offset else 200
                result.headers = {'Content-Length': str(len(payload) - offset)}
                if offset:
                    result.headers['Content-Range'] = f'bytes {offset}-{len(payload)-1}/{len(payload)}'
                return result

            with patch.object(installer, 'MANIFEST', source), patch('installer.setup.open_download', open_download), \
                    patch.object(installer, 'license_state', return_value={'accepted': None}):
                with self.assertRaisesRegex(RuntimeError, 'accept the DINOv3'):
                    installer.ensure_direct3d_dino(root)
                self.assertEqual(requests, {})
                receipt = installer.ensure_direct3d_dino(root, accept_license=True)
                self.assertEqual(requests['model.safetensors'], 17)
                self.assertFalse(partial.exists())
                requests.clear()
                self.assertEqual(installer.ensure_direct3d_dino(root), receipt)
                self.assertEqual(requests, {})
                target = directory / 'config.json'
                target.write_bytes(b'local modification')
                with self.assertRaisesRegex(RuntimeError, 'unverified'):
                    installer.ensure_direct3d_dino(root)
                self.assertEqual(target.read_bytes(), b'local modification')


if __name__ == '__main__':
    unittest.main()
