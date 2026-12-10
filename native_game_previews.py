"""Publish thumbnails from the intermediate files produced by native Game Asset."""

from pathlib import Path

from workflow_previews import SIZE, decoded_surface, save_preview, uv_checker


def _mesh(path, *, checker):
    from glb_data import accessor, read

    data, binary = read(path)
    primitive, = [item for mesh in data['meshes'] for item in mesh['primitives']]
    attributes = primitive['attributes']
    vertices = accessor(data, binary, attributes['POSITION'])
    triangles = accessor(data, binary, primitive['indices']).reshape(-1, 3)
    if checker:
        return uv_checker(vertices, triangles, accessor(data, binary, attributes['TEXCOORD_0']))
    return decoded_surface(vertices, triangles)


def _normal(path):
    from PIL import Image
    from glb_data import image, read

    data, binary = read(path)
    primitive, = [item for mesh in data['meshes'] for item in mesh['primitives']]
    normal = data['materials'][primitive['material']]['normalTexture']
    atlas = image(data, binary, data['textures'][normal['index']]['source'])
    atlas.thumbnail((SIZE, SIZE), Image.Resampling.LANCZOS)
    return atlas


def publish_finish_stage(job, work, stage):
    # Paths are fixed by the finishing worker. Only open a file after its writer closed it.
    sources = {
        'reduced': ('lod-game/lodsmith_decimated.glb', 'workflow-game-reduced.png'),
        'uv': ('uv-bake/input_low.glb', 'workflow-game-uv.png'),
        'normal': ('uv-bake/normal-ready.glb', 'workflow-game-normal.png'),
    }
    if stage not in sources:
        return
    relative, name = sources[stage]
    path = Path(work) / relative

    def render():
        if path.stat().st_size > 128 * 1024 * 1024:
            raise ValueError('Surface exceeds the thumbnail memory budget.')
        return _normal(path) if stage == 'normal' else _mesh(path, checker=stage == 'uv')

    save_preview(job, name, render)
