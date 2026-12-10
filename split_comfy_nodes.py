"""ComfyUI operators for the Windows CP312 CuMesh/WTiVo ABI and live thumbnails."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
import ast
import json
import subprocess
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))


WTIVO_WRAPPERS = {
    "__init__.py": "d17daed115ade6a1931a0a81d21fe6c01ab921cdd5db05c403c2e0f5f669c0b0",
    "comfy_node.py": "871bc099296baf626129dc26b91b8cab60fc050d4bb50da6edc8e738d5bb2ecc",
    "inprocess.py": "a28b15182aadaa36234cccefe82e571b7b3149ecfb121b2fadc526dbfbdd9293",
}
SLOTS = {
    "decoded": "workflow-decoded-surface.png", "crop": "workflow-reference-conditioning.png",
    "reduced": "workflow-game-reduced.png", "uv": "workflow-game-uv.png", "normal": "workflow-game-normal.png",
    "aligned": "workflow-ultratex-reference-conditioning.png", "atlas": "workflow-base-color.png",
}
QUAD = "MeshReconstructWithQuad"
WTIVO = "WTiVoNativeMeshToMesh"


def _module(name, path):
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _operators(config, *, child=False):
    from native_game_finish import _pinned_path, _verified_path
    quad = _pinned_path(Path(config["toolkit"]), "ComfyUI-Mesh-Quad-Reconstruct/nodes.py")
    wtivo = Path(config["wtivo"])
    for name, digest in WTIVO_WRAPPERS.items():
        _verified_path(wtivo / name, digest)
    module = _module("studio_wtivo_comfy", wtivo / "__init__.py")
    if child:
        # Import the exact pinned Comfy mesh type using only its torch dependency
        # in CP312. The node references Types.MESH only when packing its result.
        types = _module("studio_comfy_geometry", Path(config["comfy"]) / "comfy_api/latest/_util/geometry_types.py")
        tree = ast.parse(quad.read_bytes(), str(quad))
        imports = [n for n in tree.body if isinstance(n, ast.ImportFrom) and n.module == "comfy_api.latest"]
        if len(imports) != 1 or [(n.name, n.asname) for n in imports[0].names] != [("Types", None)]:
            raise ValueError("Unrecognized Quad reconstruction node ABI.")
        tree.body.remove(imports[0])
        bindings = {"Types": types, "__file__": str(quad), "__name__": "studio_quad_comfy"}
        exec(compile(tree, str(quad), "exec"), bindings)
        return types.MESH, {QUAD: bindings["NODE_CLASS_MAPPINGS"][QUAD], WTIVO: module.NODE_CLASS_MAPPINGS[WTIVO]}
    return {QUAD: _module("studio_quad_comfy", quad).NODE_CLASS_MAPPINGS[QUAD],
            WTIVO: module.NODE_CLASS_MAPPINGS[WTIVO]}


def worker(task_file):
    from hi3d_handoff import load_mesh, save_mesh
    task = json.loads(task_file.read_text(encoding="utf-8"))
    cfg = task["runtime"]
    # Import the torch wheel from the CP312 venv before the pinned CuMesh folder.
    import torch
    sys.path.insert(0, str(Path(cfg["cumesh"]).parent))
    mesh_type, operators = _operators(cfg, child=True)
    mesh = load_mesh(task_file.parent / "input", mesh_type)
    op = operators[task["kind"]]()
    result, = getattr(op, op.FUNCTION)(mesh=mesh, **task["options"])
    save_mesh(result, task_file.parent / "output")


def register(nodes, cfg, work, job, phase):
    from comfy_api.latest import Types
    from hi3d_handoff import load_mesh, save_mesh
    from hi3d_lowpoly import register_low_nodes
    from hi3d_phases import register_nodes
    from hi3d_stage_previews import capture_image, capture_mesh

    register_nodes(nodes, work)
    register_low_nodes(nodes, work)
    if phase == "surface":
        def bind(kind, operator):
            class Isolated(operator):
                FUNCTION = "run_studio_node"

                def run_studio_node(self, mesh, **options):
                    with TemporaryDirectory(prefix="surface-", dir=work, ignore_cleanup_errors=True) as scratch:
                        folder = Path(scratch)
                        save_mesh(mesh, folder / "input")
                        task = folder / "task.json"
                        task.write_text(json.dumps(dict(kind=kind, runtime=cfg, options=options)), encoding="utf-8")
                        subprocess.run([cfg["surface_python"], "-I", "-B", "-u", str(Path(__file__).resolve()), str(task)],
                                       cwd=folder, check=True, timeout=3600)
                        result = load_mesh(folder / "output", Types.MESH)
                        # Detach CPU tensors from Windows' private file mappings.
                        for key, tensor in vars(result).items():
                            if callable(getattr(tensor, "clone", None)):
                                setattr(result, key, tensor.clone())
                        return (result,)
            return Isolated

        for kind, operator in _operators(cfg).items():
            nodes.NODE_CLASS_MAPPINGS[kind] = bind(kind, operator)

    class CaptureMesh:
        RETURN_TYPES = ()
        FUNCTION = "run"
        OUTPUT_NODE = True
        @classmethod
        def INPUT_TYPES(cls):
            return {"required": {"mesh": ("MESH",), "slot": (["decoded", "reduced", "uv"],)}}
        def run(self, mesh, slot):
            capture_mesh(job, SLOTS[slot], mesh, uv=slot == "uv")
            return ()

    class CaptureImage:
        RETURN_TYPES = ()
        FUNCTION = "run"
        OUTPUT_NODE = True
        @classmethod
        def INPUT_TYPES(cls):
            return {"required": {"image": ("IMAGE",), "slot": (["crop", "normal", "atlas", "aligned"],)}}
        def run(self, image, slot):
            capture_image(job, SLOTS[slot], image)
            return ()

    # Hi3D capture nodes normally publish next to their checkpoints. Pixal's
    # checkpoints are private scratch, while its Studio thumbnails are durable.
    from hi3d_stage_previews import capture_views, capture_prepared
    for name, capture in (("StudioHi3DCaptureViews", capture_views), ("StudioHi3DCapturePrepared", capture_prepared)):
        base = nodes.NODE_CLASS_MAPPINGS[name]
        def capture_here(self, _capture=capture, **inputs):
            _capture(job, **inputs)
            return ()
        nodes.NODE_CLASS_MAPPINGS[name] = type(name, (base,), {"execute": capture_here})
    nodes.NODE_CLASS_MAPPINGS.update(StudioGameCaptureMesh=CaptureMesh, StudioGameCaptureImage=CaptureImage)


if __name__ == "__main__":
    worker(Path(sys.argv[1]).resolve(strict=True))
