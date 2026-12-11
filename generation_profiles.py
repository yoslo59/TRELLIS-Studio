"""Persistent user recipes. Built-in recipes never come from the writable store."""
from pathlib import Path
import json
import time
import uuid
from generation_options import (DENSE_MASTER, DENSE_MASTER_NAME, FIGURE_MASTER, GENERATION_PRESETS, HUMANOID_EXPERIMENTAL,
                                PROFILE_ADVANCED, TRIANGLE_MIN, TRIANGLE_MAX, normalize_options,
                                resolve_texture_method, validate_create_master_finishing,
                                validate_post_refinement_texturing, validate_texture_method)
from native_workflow_options import schema as workflow_schema, settings as workflow_settings
from split_character import PROFILE_ID as CHARACTER_PART_PROFILE
from pixal3d_runtime import TURNAROUND_RECIPE, turnaround_description
import direct3d_candidates as direct3d
import pixelartistry_comfy as pixel_comfy

DENSE_MASTER_DESCRIPTION = ('Keeps the complete decoded geometry and materials before finishing. '
                            'Adapts the working copy to the surface, with a default ceiling of 1.2 million triangles.')
DETAIL_STUDY = 'detail_study'
PROPS_PROFILE = 'high_detail'
STARTUP_PROFILE = 'high_detail_native'
CHARACTERS_PROFILE = 'high_detail_characters'
PIXAL_MULTIVIEW_PROFILE = 'high_detail_pixal3d_multiview'
GAME_MULTIVIEW_PROFILE = 'game_asset_pixal3d_multiview'
TURNAROUND_PROFILE = 'high_detail_pixal3d_turnaround'
NATIVE_MULTIVIEW_PROFILES = {PIXAL_MULTIVIEW_PROFILE: 'high_detail_native', GAME_MULTIVIEW_PROFILE: 'game_asset_native',
                            TURNAROUND_PROFILE: 'high_detail_native'}
PIXAL_MULTIVIEW_SAMPLING_FIELDS = {
    'structure_steps', 'shape_steps', 'texture_steps',
    'structure_guidance', 'shape_guidance', 'texture_guidance',
}
MAX_CUSTOM_PROFILES = 100
COMFY_INPUT_FILES = tuple('workflow-input' + extension for extension in ('.png', '.jpg', '.webp'))
HI3D_COMFY_PROFILES = {
    f'hi3d_comfy_{resolution}': dict(
        name=f'High Detail · Hi3D · {resolution}', label=f'Hi3D {resolution} · UltraTex 2K',
        description=('Hi3D workflow with editable graph settings. Defaults: TRELLIS.2 INT8 12/20/12, two surface remeshes, '
                     f'Hi3D INT8 {"512 → 1024" if resolution == 1024 else "512 → 1024 → 1536"}, '
                     'UVs and UltraTex 2K. Keeps the high-detail surface without triangle reduction. '
                     'Edit seeds, sampling and materials in the graph; save a personal recipe.'
                     + (' Experimental: higher memory use; review the result.' if resolution == 1536 else '')),
        resolution=resolution, target_faces=0, texture_size=2048, seed=None, texture_method='ultratex',
        fixed_recipe=False, experimental=resolution == 1536,
    ) for resolution in (1024, 1536)
}
HI3D_COMFY_PROFILES['hi3d_comfy_lowpoly_1024'] = dict(
    name='Low Poly · Hi3D · 1024', label='PixelArtistry 04 - Low Poly',
    description='Experimental Hi3D 1024, adjustable triangle target, normal bake and UltraTex on the reduced mesh.',
    resolution=1024, target_faces=12000, texture_size=2048, seed=None,
    texture_method='ultratex', fixed_recipe=False, experimental=True)
COMFY_PROFILES = {
    'game_asset_comfy': dict(name='Game Asset · ComfyUI', label='PixelArtistry Character 05',
        description='Pixal3D 1536, a 12,000 triangle target, and UltraTex 2K with baked normals.',
        resolution=1536, target_faces=12_000, texture_size=2048, seed=56, texture_method='ultratex'),
    'high_detail_comfy': dict(name='High Detail · ComfyUI', label='High Quality GGUF',
        description='TRELLIS.2 1024 cascade with two geometry passes, QuadDC and MeshLib, and TRELLIS.2 textures at 4K.',
        resolution=1024, target_faces=2_000_000, texture_size=4096, seed=12345, texture_method='trellis'),
    **HI3D_COMFY_PROFILES,
}
STANDALONE_PROFILES = {
    'game_asset_native': dict(name='Game Asset', label='Character workflow',
        description='A 12,000 triangle target with baked normals and multiview UltraTex materials.',
        resolution=1536, target_faces=12_000, texture_size=2048, seed=56, texture_method='ultratex'),
    'high_detail_native': dict(name='High Detail · TRELLIS.2', label='High Quality GGUF',
        description='Two geometry passes with QuadDC and MeshLib. Uses UltraTex materials when available.',
        resolution=1024, target_faces=2_000_000, texture_size=4096, seed=12345, texture_method='trellis'),
}
WORKFLOW_PROFILES = {**COMFY_PROFILES, **STANDALONE_PROFILES,
                     **{key: {'name': name} for key, name in pixel_comfy.NAMES.items()},
                     **{key: {'name': name} for key, name in direct3d.PROFILES.items()}}


# Historical workflow IDs are still used when reading stored graphs and their files.
ACTIVE_WORKFLOW_IDS = frozenset({STARTUP_PROFILE, 'game_asset_native', *HI3D_COMFY_PROFILES,
                                 pixel_comfy.PART, *direct3d.PROFILES})
MULTIVIEW_WORKFLOW_IDS = frozenset(NATIVE_MULTIVIEW_PROFILES.values()) | {direct3d.MULTIVIEW}
RETIRED_RETRY_REASON = 'This generation profile has been retired. Choose a current profile for a new generation.'


def generation_retry_issue(saved):
    # Derived jobs have separate retry contracts and may inherit an old parent's preset.
    if (saved.get('source_kind') not in (None, '', 'generation', 'generate')
            or saved.get('asset_type') == 'terrain_unity'):
        return None
    workflow = saved.get('workflow_id')
    if workflow not in ACTIVE_WORKFLOW_IDS:
        return RETIRED_RETRY_REASON
    if workflow == 'game_asset_native' and saved.get('view_mode') != 'multi':
        return RETIRED_RETRY_REASON
    profile = saved.get('profile') or {}
    identifier = profile.get('id') if isinstance(profile, dict) else profile
    if (identifier and identifier not in ACTIVE_WORKFLOW_IDS and identifier not in NATIVE_MULTIVIEW_PROFILES
            and not str(identifier).startswith('user_')):
        return RETIRED_RETRY_REASON
    if saved.get('view_mode') == 'multi' and workflow not in MULTIVIEW_WORKFLOW_IDS:
        return 'This job used an older multiview engine. Choose a current multiview profile for a new generation.'
    return None


def hi3d_workflow_settings(profile_id, overrides=None, *, saved=None):
    from hi3d_workflow_options import settings
    return settings(profile_id, overrides, saved=saved)


def hi3d_workflow_summary(profile_id, options=None):
    from hi3d_workflow_options import summary
    return {**summary(profile_id, hi3d_workflow_settings(profile_id, saved=options)), 'fixed_recipe': False}


def hi3d_workflow_descriptor(profile_id):
    from copy import deepcopy
    from hi3d_workflow_options import schema

    recipe = HI3D_COMFY_PROFILES[profile_id]
    graph = deepcopy(schema(profile_id))
    return dict(label=recipe['label'], resolution=recipe['resolution'], texture_size=2048,
                target_faces=recipe['target_faces'], advanced=graph['stages'], topology=graph['topology'],
                custom_profiles=True, fixed_recipe=False,
                preserve_full_geometry=not recipe['target_faces'], experimental=recipe['experimental'],
                recipe_note=('Adjust the LODTailor target before UVs and texturing.' if recipe['target_faces']
                             else 'Edit the graph settings and save a personal recipe. No triangle reduction.'))


# Internal compatibility for callers introduced with the first fixed presets.
fixed_workflow_options = hi3d_workflow_settings
fixed_workflow_summary = hi3d_workflow_summary
fixed_workflow_descriptor = hi3d_workflow_descriptor


def profile_options(overrides, steps):
    options = normalize_options(overrides, steps)
    options.pop('texture_seed')  # Every seed belongs to the object, not its recipe.
    return options


def workflow_descriptor(preset, *, view_mode='single'):
    recipe = STANDALONE_PROFILES[preset]
    return {**{field: recipe[field] for field in ('label', 'resolution', 'texture_size', 'target_faces')},
            'advanced': workflow_schema(preset, view_mode=view_mode)['stages'],
            **({'resolution': 1024} if view_mode == 'multi' else {})}


def native_multiview_profiles():
    """Keep the pre-Comfy Pixal3D recipes and their native finishing paths."""
    from copy import deepcopy
    options = workflow_settings('high_detail_native', {
        '44': {'geometry_backend': 'pixal3d'},
        '25': {'texture_method': 'ultratex', 'ultratex_size': 2048},
    })
    for stage in options.values():
        stage.pop('seed', None)
    high = dict(id=PIXAL_MULTIVIEW_PROFILE, name='High Detail · Pixal3D · Multi-view', builtin=True,
                settings=dict(preset='high_detail_native', resolution=1024, triangles=2_000_000,
                              texture_size=2048, remove_bg=True, advanced={}, texture_method='ultratex',
                              multiview_texture_refinement=False, workflow_options=options, multiview_only=True),
                description='Pixal3D geometry from matching views, native High Detail refinement and UltraTex 2K materials.',
                workflow=workflow_descriptor('high_detail_native'))
    turnaround = deepcopy(high)
    turnaround.update(id=TURNAROUND_PROFILE, name='High Detail · Pixal3D · Four-view turnaround', experimental=True,
                      description=turnaround_description(1536, turnaround['settings']['triangles'], 4096))
    turnaround['settings'].update(resolution=1536, geometry_resolution=1536, texture_size=4096,
                                 pixal3d_recipe=TURNAROUND_RECIPE)
    turnaround['settings']['workflow_options']['25']['ultratex_size'] = 4096
    turnaround['workflow'].update(resolution=1536, texture_size=4096)
    options = workflow_settings('game_asset_native', {'316': {'value': False}}, view_mode='multi')
    for stage in options.values():
        stage.pop('seed', None)
    game = dict(id=GAME_MULTIVIEW_PROFILE, name='Game Asset · Pixal3D · Multi-view', builtin=True,
                settings=dict(preset='game_asset_native', resolution=1024, triangles=12_000,
                              texture_size=2048, remove_bg=True, advanced={}, texture_method='ultratex',
                              multiview_texture_refinement=False, workflow_options=options, multiview_only=True),
                description='Experimental: native Pixal3D geometry from 2–4 views, baked normals and UltraTex 2K materials.',
                workflow=workflow_descriptor('game_asset_native', view_mode='multi'))
    return [high, turnaround, game]


def builtin_profiles():
    key = STARTUP_PROFILE
    recipe = STANDALONE_PROFILES[key]
    settings = dict(preset=key, resolution=recipe['resolution'], triangles=recipe['target_faces'],
                    texture_size=recipe['texture_size'], remove_bg=True, advanced={},
                    texture_method=recipe['texture_method'], multiview_texture_refinement=False)
    profiles = [dict(id=key, name=recipe['name'], builtin=True, settings=settings,
                     description=recipe['description'], workflow=workflow_descriptor(key))]
    for key, recipe in HI3D_COMFY_PROFILES.items():
        options = hi3d_workflow_settings(key)
        profiles.append(dict(id=key, name=recipe['name'], builtin=True,
                             experimental=recipe['experimental'], description=recipe['description'],
                             settings=dict(preset=key, advanced={},
                                           multiview_texture_refinement=False, workflow_options=options,
                                           **hi3d_workflow_summary(key, options)),
                             workflow=hi3d_workflow_descriptor(key)))
    return profiles + native_multiview_profiles() + pixel_comfy.builtin_profiles() + direct3d.candidate_profiles()


def validate_recipe(data, *, historical=False):
    if not isinstance(data, dict) or set(data) != {'name', 'settings'}:
        raise ValueError('Profile name and settings are required.')
    name = data['name']
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60 or any(ord(c) < 32 for c in name):
        raise ValueError('Choose a single-line name of 1–60 characters.')
    s = data['settings']
    if not isinstance(s, dict):
        raise ValueError('Incomplete or unknown profile settings.')
    preset = s.get('preset')
    if not historical and (not isinstance(preset, str) or preset not in ACTIVE_WORKFLOW_IDS
                           or (s.get('multiview_only') and preset not in MULTIVIEW_WORKFLOW_IDS)
                           or (preset == 'game_asset_native' and s.get('multiview_only') is not True)):
        raise ValueError('Choose a current generation profile before saving a recipe.')
    if isinstance(preset, str) and preset in pixel_comfy.NAMES:
        return dict(name=name.strip(), settings=pixel_comfy.validate_recipe(preset, s))
    if isinstance(preset, str) and preset in direct3d.PROFILES:
        if set(s) - {'preset', 'workflow_options', 'multiview_only'} or not isinstance(s.get('workflow_options'), dict):
            raise ValueError('Choose the parameters from the Direct3D workflow graph.')
        if 'multiview_only' in s and s['multiview_only'] is not (preset == direct3d.MULTIVIEW):
            raise ValueError('The Direct3D recipe determines the required views.')
        recipe = dict(preset=preset, workflow_options=direct3d.settings(preset, s['workflow_options']))
        if preset == direct3d.MULTIVIEW:
            recipe['multiview_only'] = True
        return dict(name=name.strip(), settings=recipe)
    if isinstance(preset, str) and preset in HI3D_COMFY_PROFILES:
        if set(s) != {'preset', 'workflow_options'} or not isinstance(s['workflow_options'], dict):
            raise ValueError('Choose only the settings from the Hi3D workflow graph.')
        return dict(name=name.strip(), settings=dict(preset=preset,
                    workflow_options=hi3d_workflow_settings(preset, s['workflow_options'])))
    if isinstance(preset, str) and preset in STANDALONE_PROFILES:
        if not {'preset', 'workflow_options'} <= set(s) <= {'preset', 'workflow_options', 'multiview_only', 'pixal3d_recipe'} or not isinstance(s['workflow_options'], dict):
            raise ValueError('Choose only the settings from the workflow graph.')
        multiview_only = s.get('multiview_only', False)
        if type(multiview_only) is not bool:
            raise ValueError('Multi-view mode must be true or false.')
        options = workflow_settings(preset, s['workflow_options'], view_mode='multi' if multiview_only else 'single')
        if multiview_only:
            from native_workflow_options import validate_multiview_options
            validate_multiview_options(preset, options)
        # Like standard profiles, native presets leave seeds to each generation.
        for stage in options.values():
            stage.pop('seed', None)
        recipe = dict(preset=preset, workflow_options=options)
        if 'pixal3d_recipe' in s:
            from pixal3d_runtime import validate_turnaround_profile
            if s['pixal3d_recipe'] != TURNAROUND_RECIPE:
                raise ValueError('Unknown Pixal3D multi-view recipe.')
            validate_turnaround_profile(TURNAROUND_RECIPE, preset, options, multiview_only)
            recipe['pixal3d_recipe'] = TURNAROUND_RECIPE
        if multiview_only:
            recipe['multiview_only'] = True
        return dict(name=name.strip(), settings=recipe)
    keys = {'preset', 'resolution', 'triangles', 'texture_size', 'remove_bg', 'advanced'}
    optional = {'master_finishing', 'retexture_after_refinement', 'multiview_texture_refinement', 'texture_method',
                'pixal3d_multiview_sampling'}
    if not keys <= set(s) <= keys | optional:
        raise ValueError('Incomplete or unknown profile settings.')
    if not isinstance(s['preset'], str) or s['preset'] not in GENERATION_PRESETS:
        raise ValueError('Unknown base preset.')
    for key, choices in [('resolution', (512, 1024, 1536)), ('texture_size', (1024, 2048, 4096))]:
        if type(s[key]) is not int or s[key] not in choices:
            raise ValueError('Invalid resolution or texture size.')
    if type(s['triangles']) is not int or not TRIANGLE_MIN <= s['triangles'] <= TRIANGLE_MAX:
        raise ValueError(f'Target must be between {TRIANGLE_MIN:,} and {TRIANGLE_MAX:,} triangles.')
    if type(s['remove_bg']) is not bool:
        raise ValueError('Background removal must be true or false.')
    multiview_texture_refinement = s.get('multiview_texture_refinement', False)
    if type(multiview_texture_refinement) is not bool:
        raise ValueError('Multiview texture refinement must be true or false.')
    texture_method = resolve_texture_method(s.get('texture_method'),
        s.get('multiview_texture_refinement'))
    validate_texture_method(texture_method, texture_size=s['texture_size'])
    finishing = s.get('master_finishing')
    if finishing is not None and not isinstance(finishing, str):
        raise ValueError('Choose a supported master finishing method.')
    validate_create_master_finishing(finishing, preset=s['preset'], resolution=s['resolution'], triangles=s['triangles'])
    validate_post_refinement_texturing(s.get('retexture_after_refinement', False), preset=s['preset'],
                                       resolution=s['resolution'], master_finishing=finishing)
    s = dict(s, multiview_texture_refinement=multiview_texture_refinement,
             advanced=profile_options(s['advanced'], GENERATION_PRESETS[s['preset']][0]))
    if 'pixal3d_multiview_sampling' in s:
        sampling = s['pixal3d_multiview_sampling']
        if s['preset'] != PROPS_PROFILE or s['resolution'] != 1024:
            raise ValueError('Pixal3D Multi-view sampling requires a 1024 High Detail (Props) copy.')
        if not isinstance(sampling, dict) or set(sampling) - PIXAL_MULTIVIEW_SAMPLING_FIELDS:
            raise ValueError('Choose supported Pixal3D Multi-view sampling settings.')
        normalized = normalize_options(sampling)
        if any(key.endswith('_steps') and value == 0 for key, value in sampling.items()):
            raise ValueError('Choose at least one step for each customized Pixal3D sampling pass.')
        s['pixal3d_multiview_sampling'] = {key: normalized[key] for key in sampling}
    if 'texture_method' in s:
        s.update(texture_method=texture_method, multiview_texture_refinement=texture_method == 'multiview')
    return dict(name=name.strip(), settings=s)


class ProfileStore:
    def __init__(self, path):
        self.path = Path(path)

    def _read(self):
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('profiles'), list):
                raise ValueError()
            seen = set()
            for p in data['profiles']:
                if not isinstance(p, dict) or not isinstance(p.get('id'), str) or not p['id'].startswith('user_') or p['id'] in seen:
                    raise ValueError()
                seen.add(p['id'])
                validate_recipe({k: p[k] for k in ('name', 'settings')}, historical=True)
            return data['profiles']
        except (OSError, ValueError, KeyError, TypeError, OverflowError):
            raise ValueError('The profile file is unreadable and has been preserved. Restore its backup before trying again.')

    def list(self):
        # Native copies stay native. Paused Comfy copies remain in the store
        # and collection archives, without silently changing their parameters.
        copies = self._read()
        return builtin_profiles() + [profile for profile in copies
                                     if profile['settings']['preset'] in ACTIVE_WORKFLOW_IDS
                                     and (profile['settings']['preset'] != 'game_asset_native'
                                          or profile['settings'].get('multiview_only') is True)
                                     and (not profile['settings'].get('multiview_only')
                                          or profile['settings']['preset'] in MULTIVIEW_WORKFLOW_IDS)]

    def archive_profiles(self):
        # Keep original custom recipes intact when exporting or restoring an older collection.
        return builtin_profiles() + self._read()

    def save(self, data, identifier=None, *, historical=False):
        recipe = validate_recipe(data, historical=historical)
        profiles = self._read()
        if identifier and not any(p['id'] == identifier for p in profiles):
            raise KeyError(identifier)
        if any(p['name'].casefold() == recipe['name'].casefold() and p['id'] != identifier
               for p in builtin_profiles() + profiles):
            raise ValueError('This profile name already exists.')
        if not identifier and len(profiles) >= MAX_CUSTOM_PROFILES:
            raise ValueError(f'The limit of {MAX_CUSTOM_PROFILES} custom profiles has been reached.')
        record = dict(recipe, id=identifier or 'user_' + uuid.uuid4().hex,
                      builtin=False, updated=time.time())
        profiles = [record if p['id'] == identifier else p for p in profiles] if identifier else profiles + [record]
        self._write(profiles)
        return record

    def delete(self, identifier):
        profiles = self._read()
        remaining = [profile for profile in profiles if profile['id'] != identifier]
        if len(remaining) == len(profiles):
            raise KeyError(identifier)
        self._write(remaining)

    def _write(self, profiles):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Keep one last-good store, and replace atomically. Never touch generations.
        if self.path.exists():
            self.path.with_suffix('.previous.json').write_bytes(self.path.read_bytes())
        temp = self.path.with_name(self.path.name + '.' + uuid.uuid4().hex + '.tmp')
        temp.write_text(json.dumps(dict(version=1, profiles=profiles), indent=2, ensure_ascii=False), encoding='utf-8')
        temp.replace(self.path)
