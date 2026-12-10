"""Editable native Game Asset recipe for one prepared character part."""

from native_workflow_options import settings, summary


PROFILE_ID = 'game_asset_character_part'
PRESET = 'game_asset_native'


def builtin_profile(workflow_descriptor):
    options = settings(PRESET, {
        '316': {'value': True},
        '94': {'target_resolution': 1024},
        '325': {'resolution': 1024},
        '327': {'input_res': 1024, 'final_res': 1024},
        '335': {'target_tris': 4500, 'relative_voxel_size': 0.005},
    })
    values = summary(PRESET, options)
    values.pop('seed')
    for stage in options.values():
        stage.pop('seed', None)
    descriptor = dict(workflow_descriptor(PRESET), resolution=values['resolution'],
                      target_faces=values['triangles'], texture_size=values['texture_size'])
    return dict(id=PROFILE_ID, name='Game Asset · Character Part', builtin=True, experimental=True,
                description='Upload one isolated character part. TRELLIS.2 reconstructs it at 1024, '
                            'then LODTailor targets 4,500 triangles and UltraTex bakes 2K materials. '
                            'Adjust the target for cloth or limbs. Assemble the exported parts in Blender.',
                settings=dict(preset=PRESET, advanced={}, multiview_texture_refinement=False,
                              workflow_options=options, **values),
                workflow=descriptor)
