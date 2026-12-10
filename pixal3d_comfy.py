"""Profile catalog and dispatch for the calibrated Pixal3D ComfyUI workflows."""
from copy import deepcopy
from functools import lru_cache

from native_workflow_options import _value
from pixal3d_comfy_graph import GAME, HD, TURN, LABELS, ROOT, VIEWS, full_graph, preview_slots

TITLES = {'7324': 'Pixal3D · calibrated multiview conditioning', '7003': 'Sample sparse structure',
          '7004': 'Structural voxel surface', '7018': 'Sample geometry · 512',
          '7023': 'Sample high-resolution geometry', '92': 'Decode Pixal3D geometry',
          '7094': 'Upsample shape latent', '7091': 'Prepare the 512 shape latent',
          '241': 'Reconstruct the surface · narrow-band UDF', '186': 'Decimate the reconstructed mesh',
          '196': 'PEC UV unwrap', '224': 'Bake tangent-space normals from the dense mesh',
          '233': 'Bake ambient occlusion', '7810': 'Convert Pixal3D coordinates to TRELLIS.2',
          '7811': 'Refined TRELLIS.2 mesh', '386': 'Export textured GLB'}
for role, (load, mask, crop) in VIEWS.items():
    TITLES.update({load: role.capitalize() + ' reference', mask: role.capitalize() + ' foreground mask',
                   crop: role.capitalize() + ' · square conditioning image'})


def _numeric(name, label, default, low, high):
    return dict(name=name, label=label, default=default, min=low, max=high,
                kind='integer' if type(default) is int else 'number')


@lru_cache(maxsize=3)
def _stages(profile):
    from hi3d_workflow_options import schema as hi_schema
    from native_workflow_options import schema as native_schema
    from pixal_game_comfy import finish_schema
    graph = full_graph(profile)
    hi = {s['id']: s for s in hi_schema('hi3d_comfy_1024')['stages']}
    hd = {s['id']: s for s in native_schema('high_detail_native', view_mode='multi')['stages']}
    game = {s['id']: s for s in finish_schema()} if profile == GAME else {}
    stages = []
    for key, node in graph.items():
        kind, inputs = node['class_type'], node['inputs']
        template = game.get(key)
        if template is None and (key in {'337','338'} and profile == HD or 354 <= int(key) <= 388):
            template = hi.get(key)
        if template is None and profile == HD and key in {'44','12','41','11','14','20','42','22','23'}:
            template = hd.get(key)
        fields = []
        if template:
            for field in template['fields']:
                name = field['name']
                if name in inputs and not isinstance(inputs[name], list):
                    field = deepcopy(field)
                    if key in ('20','41','42') and name in ('resolution','downsampling'):
                        field['default'] = int(inputs[name])
                    else:
                        field['default'] = str(inputs[name]) if field['kind'] == 'large_integer' else inputs[name]
                    fields.append(field)
        if key in ('7003','7018','7023'):
            fields = [_numeric('steps', 'Sampling steps', inputs['steps'], 1, 100),
                      _numeric('cfg', 'Guidance strength', float(inputs['cfg']), 0., 30.)]
        if key == '186':
            fields = [_numeric('target_face_count', 'Target triangles', inputs['target_face_count'], 20000, 2000000)]
        if key == '7094':
            value = inputs['target_resolution']
            fields = [dict(name='target_resolution', label='Geometry resolution', default=value, kind='choice',
                           locked=True, choices=[dict(label=str(value),value=value)])]
        if not template:
            existing = {field['name'] for field in fields}
            for name, value in inputs.items():
                if name in existing or name in ('image','seed') or isinstance(value,list):
                    continue
                fields.append(dict(name=name, label=name.replace('_',' ').capitalize(), default=value,
                                   kind='choice', locked=True, choices=[dict(label=str(value),value=value)]))
        title = TITLES.get(key) or (template.get('title') if template else None) or kind
        phase = ('Pixal3D references' if key in {x for ids in VIEWS.values() for x in ids} | {'7193'}
                 else 'Pixal3D geometry' if int(key) >= 7000 and key not in ('7810','7811') or key == '92'
                 else 'Surface finishing' if int(key) < 354 or key in ('7810','7811') else 'UltraTex')
        stages.append(dict(id=key, title=title, phase=(template or {}).get('phase') or phase,
                           type=(template or {}).get('type') or ('reference' if phase.endswith('references')
                           else 'output' if key == '386' else 'texture' if phase == 'UltraTex' else 'geometry'),
                           fields=fields))
    return stages


def settings(profile_id, overrides=None, *, saved=None):
    stages = _stages(profile_id)
    allowed = {s['id'] for s in stages}
    packets = [p for p in (saved, overrides) if p is not None]
    if any(not isinstance(p, dict) or p.keys() - allowed for p in packets):
        raise ValueError('Unknown Pixal3D workflow stage.')
    result = {}
    for stage in stages:
        key = stage['id']
        fields = {f['name']: f for f in stage['fields']}
        values = {name: field['default'] for name, field in fields.items()}
        for p in packets:
            edit = p.get(key, {})
            if not isinstance(edit, dict) or edit.keys() - fields.keys():
                raise ValueError('Unknown option in ' + stage['title'] + '.')
            values.update(edit)
        result[key] = {name: _value(field, values[name]) for name, field in fields.items()}
    if profile_id == GAME:
        from pixal_game_comfy import OPTION_IDS, finish_settings
        finish_settings({k:v for k,v in result.items() if k in OPTION_IDS})
    else:
        from native_ultratex.options import validate_texture_options
        validate_texture_options(result)
        if result['374']['atlas_size'] != result['377']['texture_size']:
            raise ValueError('Choose the same UV atlas and texture bake size.')
        if len({result['375']['normal_view_resolution'],result['358']['view_resolution'],result['364']['view_resolution']}) != 1:
            raise ValueError('Use the same resolution for all UltraTex views.')
    return result


def migrate_options(profile_id, saved):
    if not isinstance(saved, dict):
        raise ValueError('Invalid saved Pixal3D options.')
    allowed = {s['id']:{f['name'] for f in s['fields']} for s in _stages(profile_id)}
    if '7094' in saved:
        return settings(profile_id, saved)
    migrated = {k:{name:value for name,value in packet.items() if name in allowed[k]}
                for k,packet in saved.items() if k in allowed and isinstance(packet, dict)}
    if profile_id != GAME and isinstance(saved.get('25'), dict) and 'ultratex_size' in saved['25']:
        size = saved['25']['ultratex_size']
        migrated.setdefault('377', {})['texture_size'] = size
        migrated.setdefault('374', {})['atlas_size'] = size
    return settings(profile_id, migrated)


def summary(profile_id, options):
    opts = settings(profile_id, options)
    target_key, target_field = {HD: ('22','target_face_num'), GAME: ('335','target_tris'),
                                TURN: ('186','target_face_count')}[profile_id]
    resolution = opts['7094']['target_resolution']
    return dict(resolution=resolution, geometry_resolution=resolution, triangles=opts[target_key][target_field],
                texture_size=opts['377']['texture_size'], texture_method='ultratex', seed=42,
                remove_bg=True, geometry_backend='pixal3d', multiview_texture_refinement=False)


def descriptor(profile_id, options=None):
    effective = settings(profile_id, options)
    graph = full_graph(profile_id, options=effective)
    levels, links = {}, []
    def visit(identifier):
        if identifier in levels:
            return levels[identifier]
        depth = 0
        for name, value in graph[identifier]['inputs'].items():
            if isinstance(value, list):
                source = value[0]
                depth = max(depth, visit(source) + 1)
                kind = 'image' if name in {'image','images','mask','masks','reference','front','left','right','back',
                    'base_color','metallic','roughness','normal','occlusion'} else (
                    'mesh' if name in {'mesh','trimesh','high_poly','low_poly','model_3d'} else 'condition')
                links.append([source, identifier, kind])
        levels[identifier] = depth
        return depth
    for key in graph:
        visit(key)
    columns = [[key for key, level in levels.items() if level == i] for i in range(max(levels.values()) + 1)]
    targets = {HD: ['22','target_face_num'], GAME: ['335','target_tris'], TURN:['186','target_face_count']}
    return dict(label=LABELS[profile_id], advanced=deepcopy(_stages(profile_id)),
                topology=dict(columns=columns, links=links, stages={}),
                visual_nodes=dict(inputs={r:v[0] for r,v in VIEWS.items()},output='386',
                                  previews=list(dict.fromkeys(s['stage'] for s in preview_slots(profile_id)))),
                budget_fields=dict(resolution=['7094','target_resolution'], triangles=targets[profile_id],
                                   texture_size=['377','texture_size']), multiview_only=True, custom_profiles=True)


def runtime_status(profile_id, *, root=None):
    import subprocess
    from pixal3d_comfy_run import runtime
    try:
        runtime(profile_id, root or ROOT)
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        return dict(available=False, reason=str(error))
    return dict(available=True,reason='')


def run_profile(profile_id,image_path,output_path,job_dir,options,progress=None,*,views,seed,
                reference_edits=None,cancelled=None):
    from pixal3d_comfy_run import run
    return run(profile_id,image_path,output_path,job_dir,settings(profile_id,options),progress,
               views=views,seed=seed,reference_edits=reference_edits,cancelled=cancelled)

