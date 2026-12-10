"""Verify the bounded Direct3D renderer against the in-memory Studio raster."""

import json
import struct
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import cpu_raster
import direct3d_preview as preview
import workflow_previews as studio


def export_mesh(path, vertices, faces, component=5125):
    indices = faces.astype(preview.INDEX_TYPES[component]).tobytes()
    indices += bytes(-len(indices) % 4)
    positions = vertices.astype('<f4').tobytes()
    binary = indices + positions
    data = {
        'asset': {'version': '2.0'}, 'nodes': [{'mesh': 0}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 1}, 'indices': 0}]}],
        'buffers': [{'byteLength': len(binary)}],
        'bufferViews': [{'buffer': 0, 'byteLength': len(indices)},
                        {'buffer': 0, 'byteOffset': len(indices), 'byteLength': len(positions)}],
        'accessors': [{'bufferView': 0, 'componentType': component, 'type': 'SCALAR', 'count': faces.size},
                      {'bufferView': 1, 'componentType': 5126, 'type': 'VEC3', 'count': len(vertices)}],
    }
    descriptor = json.dumps(data).encode()
    descriptor += b' ' * (-len(descriptor) % 4)
    path.write_bytes(struct.pack('<4sIIII', b'glTF', 2, 28 + len(descriptor) + len(binary),
                                 len(descriptor), 0x4e4f534a) + descriptor
                     + struct.pack('<I4s', len(binary), b'BIN\0') + binary)


class DirectPreviewTests(unittest.TestCase):
    def test_triangles_cross_vertex_pages_and_occlude_across_blocks(self):
        # Alternate front/back vertices in storage to scatter each triangle over pages.
        vertices = np.array([[-1,-1,0],[-.7,-.7,.3],[.8,-1,0],[.8,-.4,.5],
                             [0,1.1,0],[.1,.9,.9],[.9,1,0]], dtype=np.float32)
        faces = np.array([[0,2,4],[1,3,5],[2,6,4]], dtype=np.uint32)
        with TemporaryDirectory() as temporary, patch.object(preview, 'FACE_BLOCK', 1), \
                patch.object(preview, 'VERTEX_BLOCK', 2), patch.object(preview, 'SIZE', 88), \
                patch.object(studio, 'SIZE', 88), patch.object(cpu_raster, '_raster_compiled', cpu_raster._raster_impl):
            root = Path(temporary)
            expected = np.asarray(studio.decoded_surface(vertices, faces))
            self.assertGreater(np.count_nonzero(expected[:, :, 3]), 100)
            self.assertFalse(np.array_equal(expected, np.asarray(studio.decoded_surface(vertices, faces[[0,2]]))))
            self.assertFalse(np.array_equal(expected, np.asarray(studio.decoded_surface(vertices, faces[[1]]))))
            for component in (5121, 5123, 5125):
                with self.subTest(component=component):
                    source = root / 'refined.glb'
                    export_mesh(source, vertices, faces, component)
                    actual = np.asarray(preview.refined_surface(source))
                    np.testing.assert_array_equal(actual, expected)

    def test_unusable_surface_never_publishes_partial_image(self):
        vertices = np.array([[0,0,0],[1,0,0],[0,1,0]], dtype=np.float32)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'refined.glb'
            export_mesh(source, vertices, np.array([[0,1,3]]))
            with self.assertRaisesRegex(ValueError, 'index outside position buffer'):
                preview.refined_surface(source)
            preview.capture_refined_surface(root, source)
            self.assertFalse((root / studio.REFINED_SURFACE_FILE).exists())
            source.write_bytes(source.read_bytes()[:-4])
            with self.assertRaises(ValueError):
                preview.refined_surface(source)


if __name__ == '__main__':
    unittest.main()
