"""Verify the role-bound Direct3D API, stored recipes and retry in both editions."""
import asyncio
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from _support import isolated_workspace
from builtin_multiview_profile import request
from direct3d_candidates import MULTIVIEW, PROFILES, visual_nodes
from server_runtime import PrivateStudio
from studio_workspace import read, write


class PixelArtistryAdmission(unittest.TestCase):
    def test_submit_edit_and_retry_all_inputs(self):
        async def verify(module, server):
            module.STUDIO.workspace.queue['paused'] = True
            uploads = {}
            for number, role in enumerate(('front', 'left', 'back', 'right', 'clay'), 1):
                identifier = str(number) * 32
                directory = module.STUDIO.workspace.root / 'uploads' / identifier
                directory.mkdir(parents=True)
                Image.new('RGB', (12, 16), (0, 0, number * 40)).save(directory / 'source.webp', lossless=True)
                write(directory / 'upload.json', {'kind':'image', 'file':'source.webp', 'name':role + '.webp'})
                uploads[role] = (identifier, (directory / 'source.webp').read_bytes())

            with patch.object(module, 'workflow_capability', return_value={'available':True, 'reason':''}):
                for profile in PROFILES:
                    multi = profile == MULTIVIEW
                    endpoint = '/api/v1/generations' + ('/multiview' if multi else '')
                    roles = ('front', 'left', 'back', 'right') if multi else ('front', 'clay')
                    payload = {'profile_id':profile, 'upload_id':uploads['front'][0]}
                    for role in roles[1:]:
                        payload[role + '_upload_id'] = uploads[role][0]
                    geometry = visual_nodes(profile)['budget']['resolution']
                    override = {geometry:{'steps':13}}
                    if multi:
                        payload['workflow_options'] = override
                    else:
                        payload['overrides'] = {'workflow_options':override}
                    missing = payload.copy()
                    missing.pop(roles[-1] + '_upload_id')
                    self.assertIn((await request(module, 'POST', endpoint, missing, server=server))[0], (400,422))
                    code, response = await request(module, 'POST', endpoint, payload, server=server)
                    self.assertEqual(code, 202, response)
                    folder = module.OUTPUT / response['id']
                    saved = read(folder / 'settings.json')
                    self.assertEqual(saved['workflow_id'], profile)
                    self.assertEqual(saved['workflow_options'][geometry]['steps'], 13)
                    self.assertEqual(saved['direct3d_nodes'], visual_nodes(profile))
                    revised, _, sources = module.STUDIO.retry_recipe(folder, saved, 0,
                        {'workflow_options':{geometry:{'steps':14}}})
                    self.assertEqual(revised['workflow_options'][geometry]['steps'], 14)
                    self.assertEqual(revised['direct3d_inputs'], saved['direct3d_inputs'])
                    for role in roles:
                        original = folder / saved['direct3d_inputs'][role]
                        self.assertIn(original, sources)
                        self.assertEqual(original.read_bytes(), uploads[role][1])

        with isolated_workspace('pixelartistry') as root:
            import app
            asyncio.run(verify(app, False))
            private = PrivateStudio(root / 'server-user', 'a' * 32)
            asyncio.run(verify(private.studio, True))


if __name__ == '__main__':
    unittest.main()
