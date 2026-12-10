"""CPU regression checks for the per-part native recipe and its actual stage images."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image
import trimesh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cpu_raster
from generation_profiles import workflow_descriptor
from native_game_previews import publish_finish_stage
from native_workflow_options import settings, summary
from split_character import PRESET, builtin_profile


class CharacterPartTests(unittest.TestCase):
    def test_part_profile_changes_only_the_active_upstream_geometry_and_lod_settings(self):
        baseline = settings(PRESET)
        profile = builtin_profile(workflow_descriptor)
        options = settings(PRESET, profile['settings']['workflow_options'])
        changes = {(stage, key): value for stage, fields in options.items()
                   for key, value in fields.items() if value != baseline[stage][key]}
        self.assertEqual(changes, {
            ('316', 'value'): True, ('94', 'target_resolution'): 1024, ('325', 'resolution'): 1024,
            ('327', 'input_res'): 1024, ('327', 'final_res'): 1024,
            ('335', 'target_tris'): 4500, ('335', 'relative_voxel_size'): 0.005,
        })
        self.assertEqual(options['327']['proxy_points'], 12_000_000)
        self.assertEqual(summary(PRESET, options)['geometry_backend'], 'trellis2')
        self.assertEqual(profile['settings']['texture_method'], 'ultratex')
        self.assertEqual((options['358']['view_count'], options['364']['view_count']), (12, 6))
        self.assertEqual(options['374']['atlas_size'], options['377']['texture_size'])
        self.assertEqual(options['377']['texture_size'], 2048)
        self.assertTrue(options['341']['bake_normal_detail'])
        self.assertEqual(settings(PRESET), baseline)
        edited = settings(PRESET, {'335': {'target_tris': 2200}}, saved=options)
        self.assertEqual(summary(PRESET, edited)['triangles'], 2200)
        self.assertEqual(edited['335']['relative_voxel_size'], 0.005)

    def test_each_finished_glb_publishes_only_its_real_stage(self):
        with TemporaryDirectory() as directory:
            job = Path(directory)
            work = job / 'finishing'
            (work / 'uv-bake').mkdir(parents=True)
            (work / 'lod-game').mkdir()
            mesh = trimesh.creation.box()
            normal = (121, 142, 250)
            material = trimesh.visual.material.PBRMaterial(normalTexture=Image.new('RGB', (12, 6), normal))
            mesh.visual = trimesh.visual.TextureVisuals(uv=mesh.vertices[:, :2] + 0.5, material=material)
            for stage, path, output in (
                ('reduced', 'lod-game/lodsmith_decimated.glb', 'workflow-game-reduced.png'),
                ('uv', 'uv-bake/input_low.glb', 'workflow-game-uv.png'),
                ('normal', 'uv-bake/normal-ready.glb', 'workflow-game-normal.png'),
            ):
                mesh.export(work / path)
                self.assertFalse((job / output).exists())
                # CI runs the same raster math without the optional Numba compiler.
                with patch.object(cpu_raster, '_raster_compiled', cpu_raster._raster_impl):
                    publish_finish_stage(job, work, stage)
                with Image.open(job / output) as saved:
                    if stage == 'normal':
                        self.assertEqual(saved.size, (12, 6))
                        self.assertEqual(saved.getpixel((0, 0)), normal)
                    else:
                        self.assertEqual(saved.size, (384, 384))
                        self.assertGreater(np.asarray(saved)[:, :, 3].max(), 0)
            with Image.open(job / 'workflow-game-reduced.png') as low, Image.open(job / 'workflow-game-uv.png') as uv:
                self.assertFalse(np.array_equal(low, uv))


if __name__ == '__main__':
    unittest.main()
