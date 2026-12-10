"""CPU regression checks for the final Direct3D Low Poly surface budget."""
import os
import importlib.util
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path(os.environ.get("TRELLIS_DIRECT3D_RUNTIME", ROOT / "runtime/direct3d-v3"))
sys.path.insert(0, str(ROOT))
from direct3d_budget import _best_reduction, _geometry, fit_mesh_budget, verify_budget_runtime


class BudgetTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec("numpy"), "Array validation requires NumPy.")
    def test_interchange_rejects_bad_indices_and_positions(self):
        import numpy as np

        with tempfile.TemporaryDirectory() as work:
            directory = Path(work)
            for vertices, faces in [([[0, 0, 0]], [[0, 1, 0]]), ([[0, 0, np.nan]], [[0, 0, 0]])]:
                np.save(directory / "input-vertices.npy", np.array(vertices, dtype=np.float32))
                np.save(directory / "input-faces.npy", np.array(faces, dtype=np.int32))
                with self.assertRaisesRegex(ValueError, "positions or triangle indices"):
                    _geometry(directory, "input")

    @unittest.skipUnless(sys.platform == "win32" and importlib.util.find_spec("pymeshlab"),
                         "Use the Studio Workshop interpreter to check the native filter in a spaced installation path.")
    def test_offline_spaced_workshop_path(self):
        import site
        import venv

        with tempfile.TemporaryDirectory(prefix="Studio installed with spaces ") as parent:
            root = Path(parent)
            isolated = root / ".venv"
            venv.EnvBuilder(with_pip=False, symlinks=False).create(isolated)
            # Reuse the installed Workshop dependencies from a temporary
            # interpreter. This exercises the actual spaced executable path.
            dependencies = next(Path(p) for p in site.getsitepackages() if (Path(p) / "pymeshlab").is_dir())
            (isolated / "Lib/site-packages/workshop-fixture.pth").write_text(str(dependencies) + "\n")
            offline = {"HF_HUB_OFFLINE": "1", "UV_OFFLINE": "1", "HTTPS_PROXY": "http://127.0.0.1:1",
                       "HTTP_PROXY": "http://127.0.0.1:1"}
            with patch.dict(os.environ, offline):
                verify_budget_runtime(root)

    def test_in_budget_keeps_original_object_and_packed_counts(self):
        mesh = SimpleNamespace(face_counts=[18_000], faces=None)
        self.assertIs(fit_mesh_budget(mesh, 20_000, root=None, work=None), mesh)

    def test_at_most_two_measurements_choose_the_closest_valid_mesh(self):
        for measured, returned in [([17_506, 19_409], 19_409), ([17_506, 20_005], 17_506),
                                   ([20_005, 19_450], 19_450), ([19_995], 19_995)]:
            reduce = Mock(side_effect=[(None, range(n), None) for n in measured])
            self.assertEqual(len(_best_reduction(53_052, 20_000, reduce)[1]), returned)
            self.assertEqual(reduce.call_count, len(measured))
        for measured in ([53_052, 51_111], [0]):
            reduce = Mock(side_effect=[(None, range(n), None) for n in measured])
            with self.assertRaisesRegex(ValueError, "20,000-triangle budget"):
                _best_reduction(53_052, 20_000, reduce)

    @unittest.skipUnless((RUNTIME / "ComfyUI").is_dir() and
                         Path(sys.executable).resolve() == (RUNTIME / "venv/Scripts/python.exe").resolve(),
                         "Run with the installed Direct3D interpreter for native surface checks.")
    def test_workshop_reduction_keeps_disconnected_detail_in_a_spaced_path(self):
        with patch.dict(os.environ, CUDA_VISIBLE_DEVICES="-1"), \
                patch.object(sys, "path", [str(RUNTIME / "ComfyUI"), *sys.path]), \
                patch.object(sys, "argv", [sys.argv[0], "--cpu"]):
            import torch
            import trimesh
            import comfy.options
            comfy.options.enable_args_parsing()
            from comfy_api.latest import Types

            body = trimesh.creation.icosphere(subdivisions=3)
            detail = trimesh.creation.box(extents=(.1, .2, .5))
            detail.apply_translation([2, 0, 0])
            source = trimesh.util.concatenate((body, detail))
            vertices = torch.tensor(source.vertices, dtype=torch.float32)[None]
            faces = torch.tensor(source.faces, dtype=torch.int32)[None]
            mesh = Types.MESH(vertices=vertices.clone(), faces=faces.clone())
            with tempfile.TemporaryDirectory(prefix="Studio QEM with spaces ") as work:
                root = RUNTIME.parents[1]
                output = fit_mesh_budget(mesh, 800, root=root, work=work)
                self.assertEqual(list(Path(work).iterdir()), [])
            torch.testing.assert_close(mesh.vertices, vertices)
            torch.testing.assert_close(mesh.faces, faces)
            v, f = output.vertices[0], output.faces[0].long()
            self.assertGreater(len(f), 0)
            self.assertLessEqual(len(f), 800)
            self.assertEqual(int(output.face_counts[0]), len(f))
            self.assertTrue(torch.isfinite(v).all())
            self.assertTrue(0 <= int(f.min()) <= int(f.max()) < len(v))
            tri = v[f]
            area = torch.linalg.vector_norm(torch.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0], dim=-1), dim=-1)
            self.assertGreater(float(area.min()), 0)
            self.assertGreater(float(v[:, 0].max()), 1.9)
            self.assertIs(fit_mesh_budget(output, 800, root=root, work=work), output)


if __name__ == "__main__":
    unittest.main()
