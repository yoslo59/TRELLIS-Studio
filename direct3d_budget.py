"""Reduce the first Direct3D Low Poly surface in Studio's pinned CPU Workshop."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile


VERSION = "2025.7.post1"
# The interchange contains only positions and triangular indices. Bound each
# array independently before loading it or handing it to the native filter.
MAX_ROWS = 50_000_000


def workshop_python(root):
    executable = Path(root).resolve() / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not executable.is_file():
        raise ValueError("Repair the Studio Workshop before using Direct3D V3.")
    return executable


def _call_workshop(root, *args, cwd=None):
    result = subprocess.run(
        [str(workshop_python(root)), "-I", "-B", str(Path(__file__).resolve()), *map(str, args)],
        cwd=cwd, env={**os.environ, "CUDA_VISIBLE_DEVICES": "-1"},
        capture_output=True, text=True, errors="replace", timeout=900,
    )
    if result.returncode:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("Direct3D Workshop reduction failed. " + detail[-1600:])


def verify_budget_runtime(root):
    _call_workshop(root, "--verify")


def _library():
    from importlib.metadata import version
    try:
        import pymeshlab
    except ImportError as error:
        raise ValueError(f"Repair the Studio Workshop to load PyMeshLab {VERSION}.") from error

    if version("pymeshlab") != VERSION or "meshing_decimation_quadric_edge_collapse" not in pymeshlab.filter_list():
        raise ValueError(f"Repair the Studio Workshop to install PyMeshLab {VERSION} and its QEM filter.")
    return pymeshlab


def _best_reduction(count, target, reduce):
    # A constrained reduction can stop above its request or remove duplicate
    # faces as it collapses edges. Recalibrate once from the same donor.
    requested = target
    best = None
    for _ in range(2):
        candidate = reduce(requested)
        actual = len(candidate[1])
        if 0 < actual <= target and (best is None or actual > len(best[1])):
            best = candidate
        if actual == 0 or target * .98 <= actual <= target:
            break
        gap = target - actual
        requested = min(count - 1, max(4, target + (gap // 2 if gap > 0 else gap)))
        if requested == target:
            break
    if best is None:
        raise ValueError(f"Direct3D could not reduce {count:,} triangles to the {target:,}-triangle budget.")
    return best


def _geometry(directory, prefix):
    import numpy as np

    arrays = []
    for field, types in (("vertices", ("float32", "float64")), ("faces", ("int32", "int64"))):
        path = directory / f"{prefix}-{field}.npy"
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ROWS * 24 + 8192:
            raise ValueError(f"Invalid Direct3D {field} file.")
        data = np.load(path, mmap_mode="r", allow_pickle=False)
        if (data.ndim != 2 or data.shape[1] != 3 or not 0 < len(data) <= MAX_ROWS or
                data.dtype.name not in types):
            raise ValueError(f"Invalid Direct3D {field} array.")
        arrays.append(data)
    vertices, faces = arrays
    if not np.isfinite(vertices).all() or faces.min() < 0 or faces.max() >= len(vertices):
        raise ValueError("Invalid Direct3D positions or triangle indices.")
    return vertices, faces


def _worker(directory, target):
    import numpy as np

    if not 4 <= target <= MAX_ROWS:
        raise ValueError("Invalid Direct3D triangle budget.")
    library = _library()
    vertices, faces = _geometry(directory, "input")

    def reduce(requested):
        surface = library.MeshSet()
        surface.add_mesh(library.Mesh(vertex_matrix=np.asarray(vertices, dtype=np.float64),
                                     face_matrix=np.asarray(faces, dtype=np.int32)))
        surface.meshing_decimation_quadric_edge_collapse(
            targetfacenum=requested, qualitythr=.3, preserveboundary=True, boundaryweight=5.,
            preservenormal=True, preservetopology=False, optimalplacement=True,
            planarquadric=False, autoclean=True,
        )
        item = surface.current_mesh()
        return item.vertex_matrix().astype(np.float32), item.face_matrix().astype(np.int32)

    out_vertices, out_faces = _best_reduction(len(faces), target, reduce)
    np.save(directory / "output-vertices.npy", out_vertices, allow_pickle=False)
    np.save(directory / "output-faces.npy", out_faces, allow_pickle=False)


def fit_mesh_budget(mesh, target, *, root, work):
    """Run on a pre-UV surface. The root and scratch path come from the Studio job."""
    counts = mesh.face_counts
    if counts is None:
        counts = [len(item) for item in mesh.faces] if isinstance(mesh.faces, list) else [mesh.faces.shape[-2]]
    if max(map(int, counts), default=0) <= target:
        return mesh

    import numpy as np
    import torch
    from comfy_extras.nodes_mesh_postprocess import _process_mesh_batch

    def finish_item(vertices, faces, colors):
        if len(faces) <= target:
            return vertices, faces, colors
        with tempfile.TemporaryDirectory(prefix="low-poly-", dir=Path(work).resolve(strict=True)) as temp:
            directory = Path(temp)
            np.save(directory / "input-vertices.npy", vertices.detach().cpu().numpy(), allow_pickle=False)
            np.save(directory / "input-faces.npy", faces.detach().cpu().numpy(), allow_pickle=False)
            _call_workshop(root, "--worker", directory, target, cwd=directory)
            xyz, indices = _geometry(directory, "output")
            if len(indices) > target:
                raise ValueError("The reduced Direct3D mesh exceeds the triangle budget.")
            out_vertices, out_faces = torch.from_numpy(xyz.copy()).to(vertices), torch.from_numpy(indices.copy()).to(faces)
            # Release Windows file mappings before removing the private directory.
            del xyz, indices
        print(f"Direct3D Low Poly QEM: {len(faces):,} -> {len(out_faces):,} triangles (target {target:,})", flush=True)
        return out_vertices, out_faces, None

    result = _process_mesh_batch(mesh, finish_item)[0]
    result.uvs = result.normals = result.tangents = result.vertex_colors = None
    return result


if __name__ == "__main__":
    if sys.argv[1:] == ["--verify"]:
        _library()
    elif len(sys.argv) == 4 and sys.argv[1] == "--worker":
        _worker(Path(sys.argv[2]).resolve(strict=True), int(sys.argv[3]))
    else:
        sys.exit("Expected --verify or --worker DIRECTORY TRIANGLES.")
