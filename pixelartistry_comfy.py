"""Studio contracts for the managed PixelArtistry ComfyUI recipes."""
DETAIL = 'high_detail_pixal3d_multiview'
GAME = 'game_asset_pixal3d_multiview'
TURNAROUND = 'high_detail_pixal3d_turnaround'
PART = 'game_asset_character_part'
MULTIVIEW = frozenset((DETAIL, GAME, TURNAROUND))
LEGACY_PRESETS = {DETAIL: 'high_detail_native', TURNAROUND: 'high_detail_native',
                  GAME: 'game_asset_native', PART: 'game_asset_native'}
NAMES = {
    DETAIL: 'High Detail · Pixal3D Multi-view',
    TURNAROUND: 'High Detail · Pixal3D Four-view turnaround',
    PART: 'Game Asset · TRELLIS.2 · Character Part',
    GAME: 'Game Asset · Pixal3D Multi-view',
}
DESCRIPTIONS = {
    DETAIL: 'Build detailed geometry from two to four matching images with Pixal3D and finish with UltraTex.',
    GAME: 'Create a game mesh from two to four matching images with baked normals and UltraTex materials.',
    TURNAROUND: 'Build a detailed mesh from four orthogonal views or a turnaround sheet and texture it with UltraTex.',
    PART: 'Reconstruct one isolated character part with PixelArtistry workflow 08, baked normals and UltraTex materials.',
}


def adapter(profile_id):
    if profile_id == PART:
        import split_comfy
        return split_comfy
    if profile_id in MULTIVIEW:
        import pixal3d_comfy
        return pixal3d_comfy
    raise ValueError('Unknown PixelArtistry workflow.')


def builtin_profiles():
    return [dict(id=key, name=name, builtin=True, description=DESCRIPTIONS[key],
                 experimental=key in (TURNAROUND, GAME), settings=profile_settings(key),
                 workflow=dict(label=name, custom_profiles=True))
            for key, name in NAMES.items() if key == PART]


def profile_settings(key, saved=None):
    engine = adapter(key)
    options = engine.settings(key, saved=saved)
    result = dict(engine.summary(key, options), preset=key, workflow_options=options,
                  advanced={}, multiview_only=key in MULTIVIEW)
    if key == TURNAROUND:
        from pixal3d_runtime import TURNAROUND_RECIPE
        result['pixal3d_recipe'] = TURNAROUND_RECIPE
    return result


def response(profile, availability):
    key = profile['settings']['preset']
    engine = adapter(key)
    settings = profile_settings(key, profile['settings'].get('workflow_options'))
    options = settings['workflow_options']
    if key not in availability:
        availability[key] = engine.runtime_status(key)
    workflow = dict(engine.descriptor(key, options), **availability[key])
    workflow.update(custom_profiles=True, multiview_only=key in MULTIVIEW, engine='ComfyUI',
                    experimental=key in (TURNAROUND, GAME), resolution=settings['resolution'],
                    texture_size=settings['texture_size'], target_faces=settings['triangles'])
    if key == TURNAROUND:
        workflow['pixal3d_recipe'] = settings['pixal3d_recipe']
    return {**profile, 'settings': settings, 'workflow': workflow}


def require_mode(key, view_mode):
    if view_mode != ('multi' if key in MULTIVIEW else 'single'):
        raise ValueError('The references do not match the selected ComfyUI workflow.')


def migrate_copy(profile):
    """Keep the original store intact while exposing an existing multiview copy on ComfyUI."""
    saved = profile['settings']
    if not saved.get('multiview_only') or saved['preset'] not in ('game_asset_native', 'high_detail_native'):
        return profile
    key = GAME if saved['preset'] == 'game_asset_native' else TURNAROUND if saved.get('pixal3d_recipe') else DETAIL
    try:
        options = adapter(key).migrate_options(key, saved.get('workflow_options', {}))
    except ValueError:
        # Preserve incompatible original data for historical reads and collection transfers.
        return profile
    return {**profile, 'settings': profile_settings(key, options)}


def validate_recipe(key, values):
    if set(values) - {'preset', 'workflow_options', 'multiview_only', 'pixal3d_recipe'} or not isinstance(values.get('workflow_options'), dict):
        raise ValueError('Choose the parameters from the ComfyUI workflow graph.')
    if values.get('multiview_only', key in MULTIVIEW) is not (key in MULTIVIEW):
        raise ValueError('The workflow determines its reference inputs.')
    options = adapter(key).settings(key, values['workflow_options'])
    recipe = dict(preset=key, workflow_options=options)
    if key in MULTIVIEW:
        recipe['multiview_only'] = True
    if key == TURNAROUND:
        from pixal3d_runtime import TURNAROUND_RECIPE
        recipe['pixal3d_recipe'] = TURNAROUND_RECIPE
    if 'pixal3d_recipe' in values and values['pixal3d_recipe'] != recipe.get('pixal3d_recipe'):
        raise ValueError('Unknown Pixal3D multiview recipe.')
    return recipe
