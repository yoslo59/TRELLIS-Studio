"""Rasterize the actual Direct3D refinement export with fixed-size CPU arrays."""

import struct
from pathlib import Path

import numpy as np

from cpu_raster import _raster
from studio_import import validate_glb
from workflow_previews import REFINED_SURFACE_FILE, SIZE, save_preview, shade_surface, surface_basis


FACE_BLOCK = 65_536
VERTEX_BLOCK = 65_536
INDEX_TYPES = {5121: 'u1', 5123: '<u2', 5125: '<u4'}


def _layout(stream, document):
    # The refiner's trimesh handoff contains one static mesh in local space.
    # Reject future layouts we cannot render faithfully.
    nodes = document['nodes']
    if (len(document['meshes']) != 1 or len(document['meshes'][0]['primitives']) != 1
            or len(nodes) != 1 or nodes[0].get('mesh') != 0
            or any(key in nodes[0] for key in ('matrix', 'translation', 'rotation', 'scale', 'skin', 'children'))):
        raise ValueError('Expected a single, untransformed Direct3D mesh.')
    primitive = document['meshes'][0]['primitives'][0]
    if primitive.get('mode', 4) != 4 or len(document['buffers']) != 1 or 'uri' in document['buffers'][0]:
        raise ValueError('Expected indexed triangles in an embedded Direct3D buffer.')
    stream.seek(12)
    descriptor_size, = struct.unpack('<I', stream.read(4))
    stream.seek(20 + descriptor_size)
    byte_length, kind = struct.unpack('<I4s', stream.read(8))
    binary_start = stream.tell()
    declared = document['buffers'][0]['byteLength']
    if (kind != b'BIN\0' or byte_length < declared or byte_length - declared > 3
            or binary_start + byte_length != stream.seek(0, 2)):
        raise ValueError('Incomplete Direct3D binary buffer.')

    def array_layout(index, types, shape, width):
        entry = document['accessors'][index]
        view = document['bufferViews'][entry['bufferView']]
        dtype = np.dtype(types[entry['componentType']])
        offset, count = entry.get('byteOffset', 0), entry['count']
        start, length = view.get('byteOffset', 0), view['byteLength']
        row_size = width * dtype.itemsize
        if (entry['type'] != shape or 'sparse' in entry or entry.get('normalized') or view['buffer'] != 0
                or view.get('byteStride', row_size) != row_size or min(start, offset) < 0 or count < 1
                or offset + count * row_size > length or start + length > declared):
            raise ValueError('Invalid Direct3D geometry accessor.')
        return binary_start + start + offset, count, dtype

    positions = array_layout(primitive['attributes']['POSITION'], {5126: '<f4'}, 'VEC3', 3)
    indices = array_layout(primitive['indices'], INDEX_TYPES, 'SCALAR', 1)
    if indices[1] % 3:
        raise ValueError('Incomplete triangle in Direct3D geometry.')
    return positions, indices


def _read(stream, start, count, dtype):
    stream.seek(start)
    data = np.fromfile(stream, dtype=dtype, count=count)
    if len(data) != count:
        raise ValueError('Truncated Direct3D geometry.')
    return data


def _selected_vertices(stream, vertex_offset, face_ids):
    # Index locality is common, but uncorrelated indices must stay bounded too.
    # Read each referenced 64k-vertex page once per triangle block.
    ids, inverse = np.unique(face_ids.ravel().astype(np.uint32, copy=False), return_inverse=True)
    vertices = np.empty((len(ids), 3), dtype=np.float32)
    boundaries = np.flatnonzero(np.diff(ids // VERTEX_BLOCK)) + 1
    begin = 0
    for end in (*boundaries, len(ids)):
        subset = ids[begin:end]
        first, last = int(subset[0]), int(subset[-1])
        page = _read(stream, vertex_offset + first * 12, 3 * (last - first + 1), '<f4').reshape(-1, 3)
        vertices[begin:end] = page[subset - first]
        begin = end
    return vertices, inverse.reshape(-1, 3)


def refined_surface(path):
    document = validate_glb(path)
    basis = surface_basis()
    with path.open('rb') as stream:
        (voffset, vertex_count, vdtype), (foffset, index_count, fdtype) = _layout(stream, document)
        low = np.full(2, np.inf, dtype=np.float32)
        high = -low
        for start in range(0, vertex_count, VERTEX_BLOCK):
            count = min(VERTEX_BLOCK, vertex_count - start)
            vertices = _read(stream, voffset + start * 12, count * 3, vdtype).reshape(-1, 3)
            projected = np.einsum('ij,kj->ik', vertices, basis[:2])
            low = np.minimum(low, projected.min(axis=0))
            high = np.maximum(high, projected.max(axis=0))
        extent = (high - low).max()
        if not np.isfinite(extent) or extent <= 0:
            raise ValueError('Empty or non-finite Direct3D surface.')
        scale, center = (SIZE - 38) / extent, (low + high) / 2
        depth = np.full((SIZE, SIZE), -np.inf, dtype=np.float32)
        for start in range(0, index_count, 3 * FACE_BLOCK):
            count = min(3 * FACE_BLOCK, index_count - start)
            ids = _read(stream, foffset + start * fdtype.itemsize, count, fdtype)
            if ids.max() >= vertex_count:
                raise ValueError('Direct3D triangle index outside position buffer.')
            vertices, faces = _selected_vertices(stream, voffset, ids)
            screen = np.einsum('ij,kj->ik', vertices, basis)
            screen[:, :2] = (screen[:, :2] - center) * scale + (SIZE - 1) / 2
            screen[:, 2] *= scale
            attributes = np.empty((len(vertices), 0), dtype=np.float32)
            visible, _ = _raster(screen, faces, attributes, (SIZE, SIZE), False)
            np.maximum(depth, visible, out=depth)
    return shade_surface(depth)


def capture_refined_surface(job, glb):
    job = Path(job)
    if job.is_dir() and not job.is_symlink():
        save_preview(job, REFINED_SURFACE_FILE, refined_surface, Path(glb))
