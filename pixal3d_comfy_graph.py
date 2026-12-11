"""Studio's executable API graphs for the published Pixal3D calibrated multiview branch."""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path

from hi3d_phases import _node
from pixal3d_runtime import VIEW_FILES

ROOT = Path(__file__).resolve().parent
HD = 'high_detail_pixal3d_multiview'
GAME = 'game_asset_pixal3d_multiview'
TURN = 'high_detail_pixal3d_turnaround'
LABELS = {HD: 'High Detail · Pixal3D Multi-view', GAME: 'Game Asset · Pixal3D Multi-view',
          TURN: 'High Detail · Pixal3D Four-view turnaround'}
VIEWS = {'front': ('7338', '7192', '7312'), 'left': ('7341', '7348', '7349'),
         'back': ('7342', '7351', '7350'), 'right': ('7345', '7353', '7352')}
CARDINAL = dict(front=0, left=90, back=180, right=-90)
BASE_VIEWS = [dict(role=role, azimuth=angle, file=VIEW_FILES[role]) for role, angle in CARDINAL.items()]
HD_NODES = ('44', '12', '41', '11', '36', '14', '20', '42', '22', '37', '23')


@lru_cache(maxsize=3)
def source(name):
    return json.loads((ROOT / 'comfy_workflows' / (name + '.json')).read_text(encoding='utf-8'))


def geometry(profile, views, *, edited=(), seed=42):
    graph = deepcopy(source('pixal3d-multiview')['geometry'])
    active = {v['role']: v for v in views}
    camera = graph['7324']['inputs']
    for role, (load, mask, crop) in VIEWS.items():
        if role not in active:
            for identifier in (load, mask, crop):
                del graph[identifier]
            del camera[role]
            continue
        graph[load]['inputs']['image'] = active[role]['file']
        if role in edited:
            graph[mask] = _node('InvertMask', mask=[load, 1])
    if set(active) <= set(edited):
        del graph['7193']
    if any(v['role'] in ('left', 'right') and v['azimuth'] != CARDINAL[v['role']] for v in views):
        graph['7324']['class_type'] = 'StudioPixalCalibratedConditioning'
        camera.update(left_azimuth=active.get('left', {}).get('azimuth', 90),
                      right_azimuth=active.get('right', {}).get('azimuth', -90))
    graph['7004'] = _node('VoxelToMesh', voxel=['7119', 0], algorithm='basic', threshold=.6)
    if profile != TURN:
        from generation_options import GAME_D_ADVANCED as defaults
        graph['7108']['inputs'].update(model=['7319', 0], shift=defaults['structure_rescale_t'])
        graph['7125']['inputs'].update(model=['7108', 0], multiplier=defaults['structure_rescale'])
        graph['7199']['inputs']['model'] = ['7125', 0]
        graph['7003']['inputs']['model'] = ['7199', 0]
        graph['7801'] = _node('ModelSamplingSD3', model=['7319', 0], shift=defaults['shape_rescale_t'])
        graph['7126']['inputs'].update(model=['7801', 0], multiplier=defaults['shape_rescale'])
        graph['7279']['inputs']['model'] = ['7126', 0]
        for identifier in ('7018', '7023'):
            graph[identifier]['inputs']['model'] = ['7279', 0]
        graph['7023']['inputs']['steps'] = 20
        graph['7094']['inputs']['target_resolution'] = 1024
    offsets = (18, 5, 2) if profile == TURN else (14, 0, 0)
    for identifier, offset in zip(('7003', '7018', '7023'), offsets):
        graph[identifier]['inputs']['seed'] = (seed + offset) % 2**31
    return graph


def high_detail_middle():
    original = source('high-detail-gguf')['payload']['prompt']
    graph = {key: deepcopy(original[key]) for key in HD_NODES}
    for key, node in graph.items():
        if not node['class_type'].endswith('_GGUF'):
            node['class_type'] += '_GGUF'
    graph['7810'] = _node('StudioPixalToTrellisFrame', mesh=['92', 0])
    graph['41']['inputs']['mesh'] = ['7810', 0]
    graph['12']['inputs'] = dict(image=['7338', 0], padding=25, remove_background=True)
    for unsupported in ('sampler', 'verbose', 'dino_lock', 'dino_substeps', 'dino_foundation_cap'):
        graph['20']['inputs'].pop(unsupported, None)
    graph['20']['inputs']['trimesh'] = ['14', 0]
    # The pinned decoder implements upsample(), not _tiled_upsample(). The
    # Comfy node defaults to the latter; use the supported native pipeline path.
    graph['20']['inputs']['use_tiled_upsample'] = False
    for key in ('41', '42', '20'):
        graph[key]['inputs']['resolution'] = str(graph[key]['inputs']['resolution'])
    graph['20']['inputs']['downsampling'] = str(graph['20']['inputs']['downsampling'])
    for key in ('14', '23'):
        graph[key]['inputs'].update(rotate_x=0., rotate_y=0., rotate_z=0.)
    graph['7811'] = _node('StudioPixalFromTrimesh', trimesh=['23', 0])
    return graph


def high_finish(profile):
    hi = source('hi3d-ultratex-1024')['prompt']
    suffix = {key: deepcopy(node) for key, node in hi.items() if int(key) >= 354}
    if profile == TURN:
        middle = deepcopy(source('pixal3d-multiview')['postprocess'])
        endpoint = ['196', 0]
        suffix['374']['inputs']['atlas_size'] = 4096
        suffix['377']['inputs']['texture_size'] = 4096
        suffix['384']['inputs'].update(normal=['224', 0], occlusion=['233', 0])
    else:
        middle = high_detail_middle()
        middle['337'] = deepcopy(hi['337'])
        middle['337']['inputs']['mesh'] = ['7811', 0]
        middle['338'] = deepcopy(hi['338'])
        endpoint = ['338', 0]
    suffix['383']['inputs']['input_1'] = endpoint
    suffix['375']['inputs'].update(reference=['7338', 0], mask=['7192', 0])
    suffix['386']['inputs']['filename_prefix'] = '3d/Studio_Pixal3D_UltraTex'
    return {**middle, **suffix}


def full_graph(profile, views=None, *, edited=(), seed=42, options=None, blender=None):
    if profile not in LABELS:
        raise ValueError('Choose an installed Pixal3D multiview profile.')
    graph = geometry(profile, BASE_VIEWS if views is None else views, edited=edited, seed=seed)
    if profile == GAME:
        import pixal_game_comfy as game
        fields = {k: v for k, v in (options or {}).items() if k in game.OPTION_IDS}
        graph = game.build_game_prompt(graph, fields, seed=seed, blender=blender)
    else:
        graph.update(high_finish(profile))
    for key, fields in (options or {}).items():
        if key in graph:
            for name, value in fields.items():
                if name in graph[key]['inputs'] and not isinstance(graph[key]['inputs'][name], list):
                    if name == 'seed':
                        value = int(value)
                    if key in ('20', '41', '42') and name in ('resolution', 'downsampling'):
                        value = str(value)
                    graph[key]['inputs'][name] = value
    return graph


def preview_slots(profile):
    from workflow_previews import HI3D_PREVIEWS
    def slot(key, name, label, group):
        return dict(stage=key, file='workflow-' + name + '.png', label=label, group=group)
    slots = [slot(ids[2], 'pixal-' + role, role.capitalize() + ' · conditioned crop', 'Pixal3D inputs')
             for role, ids in VIEWS.items()]
    slots.extend([slot('7004','pixal-structure','Decoded structural voxels','Geometry'),
                  slot('92','geometry','Decoded Pixal3D surface','Geometry')])
    if profile == GAME:
        from pixal_game_comfy import finish_descriptor
        return slots + finish_descriptor()['preview_slots']
    if profile == TURN:
        slots.extend([slot('241','refined-surface','UDF reconstruction','Geometry'),
                      slot('186','game-reduced','Decimated mesh','Geometry'),
                      slot('196','uv-checker','PEC unwrap','UV checker'),
                      slot('224','game-normal','Baked tangent-space normal map','Baked normals'),
                      slot('233','pixal-ao','Baked ambient occlusion','Occlusion')])
    else:
        slots.extend([slot('7811','refined-surface','Repaired and refined geometry','Geometry'),
                      slot('337','uv-checker','PEC unwrap','UV checker')])
    return slots + [dict(row) for row in HI3D_PREVIEWS if row['stage'] in {'375', '358', '364', '377'}]

