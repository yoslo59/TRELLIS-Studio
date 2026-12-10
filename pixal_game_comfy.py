"""ComfyUI Character 05 finishing for Studio's 1024 Pixal3D multiview recipe."""

from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path

from native_workflow_options import GAME_ASSET_FINISHING, schema, settings
from workflow_previews import GAME_PREVIEWS


SOURCE = Path(__file__).resolve().parent / 'comfy_workflows' / 'game-asset-character-05.json'
PROFILE = 'game_asset_pixal3d_multiview'
MESH = '92'
FRONT = '7338'
MASK = '7192'
OUTPUT = '386'
TEXTURE_SETTINGS = {'354', '355', '356', '357', '358', '364', '374', '375', '376',
                    '377', '384', '387'}
OPTION_IDS = GAME_ASSET_FINISHING | TEXTURE_SETTINGS
UTILITY_NAMES = {
    '324': 'Blender executable', '326': 'Release QuadDC memory',
    '333': 'Dense donor for normal baking', '339': 'UV mesh for normal baking',
    '340': 'Release reconstruction memory', '353': 'Read baked game mesh',
    '383': 'Release baking memory', '385': 'Package game mesh and materials',
    '386': 'Export textured GLB', '388': 'Release UltraTex cache',
}


@lru_cache(maxsize=1)
def _finish_graph():
    """Keep only ancestors of the real GLB output and attach the positive front mask."""
    raw = json.loads(SOURCE.read_text(encoding='utf-8'))['payload']['prompt']
    raw['375']['inputs'].update(reference=[FRONT, 0], mask=[MASK, 0])
    graph = {}

    def visit(identifier):
        if identifier in graph or identifier in {MESH, FRONT, MASK}:
            return
        node = raw[identifier]
        for value in node['inputs'].values():
            if isinstance(value, list):
                visit(value[0])
        graph[identifier] = {'class_type': node['class_type'], 'inputs': node['inputs']}

    visit(OUTPUT)
    return graph


def finish_schema():
    """Ordered Studio stages for the active Character 05 branch, including its file handoffs."""
    source_stages = {stage['id']: stage for stage in schema('game_asset_native', view_mode='multi')['stages']}
    stages = []
    for identifier in _finish_graph():
        upstream = source_stages.get(identifier)
        if identifier in GAME_ASSET_FINISHING or identifier in {'324', '326', '333', '339', '340'}:
            phase, stage_type = 'Mesh finishing', 'geometry'
        elif identifier in {'385', '386', '388'}:
            phase, stage_type = 'Export', 'output'
        else:
            phase, stage_type = 'UltraTex', 'texture'
        title = upstream['title'] if upstream else UTILITY_NAMES[identifier]
        fields = deepcopy(upstream['fields']) if upstream and identifier in OPTION_IDS else []
        stages.append(dict(id=identifier, title=title, phase=phase, type=stage_type, fields=fields))
    return stages


def finish_settings(overrides=None, *, saved=None, seed=None):
    """Reuse the original multiview limits, including bounded WTiVo and donor controls.

    Material seeds retain their own editable Character 05 values. The object seed
    selects the Pixal geometry sampling sequence in the preceding Comfy graph.
    """
    known = _finish_graph().keys()
    for packet in (saved, overrides):
        if packet is None:
            continue
        if not isinstance(packet, dict) or packet.keys() - known:
            raise ValueError('Unknown Pixal3D Game Asset finishing stage.')
        for identifier, fields in packet.items():
            if not isinstance(fields, dict) or (fields and identifier not in OPTION_IDS):
                raise ValueError('Only stage settings can change in Pixal3D Game Asset finishing.')
    merged = {}
    for packet in (saved, overrides):
        for key, value in (packet or {}).items():
            if key in OPTION_IDS:
                merged.setdefault(key, {}).update(value)
    validated = settings('game_asset_native', merged, view_mode='multi')
    return {identifier: validated[identifier] for identifier in _finish_graph() if identifier in OPTION_IDS}


def finish_descriptor():
    """Suffix topology with real cross-edges to the Pixal decode, front image and foreground."""
    graph = _finish_graph()
    depths, links = {}, []
    for identifier, node in graph.items():
        parents = []
        for name, value in node['inputs'].items():
            if isinstance(value, list):
                origin = value[0]
                parents.append(depths.get(origin, -1))
                kind = 'image' if name in {'image', 'reference', 'mask', 'base_color', 'roughness', 'metallic'} else (
                    'mesh' if name in {'mesh', 'model_3d', 'file', 'low_poly', 'high_poly', 'model'} else 'condition')
                links.append([origin, identifier, kind])
        depths[identifier] = max(parents, default=-1) + 1
    columns = [[key for key, level in depths.items() if level == number]
               for number in range(max(depths.values()) + 1)]
    slots = [dict(item) for item in GAME_PREVIEWS if item['stage'] != 'decode']
    return dict(advanced=finish_schema(), topology=dict(columns=columns, links=links, stages={}),
                preview_slots=slots, output=OUTPUT, target_faces=12000, texture_size=2048)


def build_game_prompt(geometry_prompt, workflow_options=None, *, seed=42, blender=None):
    """Join the real Comfy MESH and reference outputs to the active Character 05 operators."""
    if not isinstance(geometry_prompt, dict) or not {MESH, FRONT, MASK} <= geometry_prompt.keys():
        raise ValueError('Game Asset finishing requires the Pixal mesh, colored front image and positive mask.')
    suffix = deepcopy(_finish_graph())
    if geometry_prompt.keys() & suffix.keys():
        raise ValueError('The Pixal and Game Asset operations must have distinct graph IDs.')
    values = finish_settings(workflow_options)
    for identifier, fields in values.items():
        suffix[identifier]['inputs'].update(
            {name: int(value) if name == 'seed' else value for name, value in fields.items()})
    if blender is not None:
        suffix['324']['inputs']['value'] = str(blender)
    return {**deepcopy(geometry_prompt), **suffix}


def run_game_finishing(full_prompt, *, root, job, work, destination, progress, cancelled):
    """Execute the shared Comfy surface, normal bake and UltraTex phases on the Pixal donor."""
    from split_comfy import run_game_finishing as run_phases

    target = full_prompt['335']['inputs']['target_tris']
    receipt = run_phases(full_prompt, root=root, job=job, work=work, destination=destination, model_profile=PROFILE,
                         progress=progress, cancelled=cancelled)
    finish = dict(target_triangles=target, actual_triangles=receipt['actual_triangles'],
                  normal_map_embedded=receipt['normal_map_embedded'])
    return dict(receipt, finishing=finish, geometry_backend='pixal3d', geometry_resolution=1024,
                texture_method='ultratex', texture_size=full_prompt['377']['inputs']['texture_size'],
                materials_reference='front', engine='Pixal3D · ComfyUI')
