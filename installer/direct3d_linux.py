"""Install the two Direct3D node packs on Studio's existing Linux Hi3D engine."""

import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
from uuid import uuid4

from hi3d_setup_sources import tree_digest, verify
from installer.native_workflow_install_common import fetch_asset, safe_path
from installer.setup import digest, extract

OVERLAY = "installer/requirements-direct3d-linux311-overlay.lock.txt"
ENGINE_LOCK = "installer/requirements-comfy-hi3d-linux311.lock.txt"
HOST_NODES = {"ComfyUI": "comfy", "comfyui_ultratex_modular": "comfyui_ultratex_modular",
              "ComfyUI-GGUF": "ComfyUI-GGUF"}
REFINER = "ComfyUI-Direct3D-V3"
VECSHAPE = "VecShape-ComfyUI-nodes"
INTERPRETER = "config/comfy-hi3d-runtime.json"


def _host(root, full):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("The Direct3D Linux component requires Linux x86_64 and NVIDIA CUDA.")
    config = root / INTERPRETER
    try:
        settings = json.loads(config.read_text(encoding="utf-8"))
        if settings["managed_sources"] is not True or settings["wheel_lock"] != digest(root / ENGINE_LOCK):
            raise ValueError("Repair Studio’s managed Linux Hi3D component first.")
        host, python = [safe_path(root, os.path.abspath(config.parent / settings[key]))
                        for key in ("comfy", "python")]
        if (host.parent.parent != root / "rt" or python.parents[2] != root / "rt"
                or not python.is_file() or not (host / "main.py").is_file()):
            raise ValueError("The managed Hi3D engine or interpreter is missing.")
        if full:
            sources = json.loads((root / "installer/direct3d-assets.json").read_text(encoding="utf-8"))
            verify(root, host, {HOST_NODES[row["name"]]: row["revision"]
                                for row in sources["sources"] if row["name"] in HOST_NODES})
        return host, python
    except (KeyError, OSError, TypeError) as error:
        raise ValueError("Install the optional Linux Hi3D engine before Direct3D.") from error


def _pins(root):
    return {name: digest(root / name) for name in
            (ENGINE_LOCK, OVERLAY, "installer/direct3d-assets.json", "installer/direct3d_linux.py")}


def layout(root, *, full=False):
    root = Path(root).resolve()
    host, python = _host(root, full)
    home = root / "runtime/direct3d-v3"
    try:
        receipt = json.loads((home / "linux.json").read_text(encoding="utf-8"))
        if (receipt["schema"] != 1 or receipt["pins"] != _pins(root)
                or receipt["python"] != python.relative_to(root).as_posix()
                or not re.fullmatch(r"l-[a-f0-9]{32}", receipt["deployment"])):
            raise ValueError("Repair Direct3D for this installation of the Hi3D engine.")
        deployed = safe_path(root, home / receipt["deployment"])
        nodes, deps = deployed / "nodes", deployed / "deps"
        if not (nodes / REFINER / "worker.py").is_file() or not (nodes / VECSHAPE / "nodes.py").is_file():
            raise ValueError("Repair the Linux Direct3D nodes.")
        if not (deps / "skimage").is_dir():
            raise ValueError("Repair the Linux Direct3D dependencies.")
        if (not any((nodes / REFINER).glob("cudavoxelize.*.so"))
                or not any((nodes / REFINER / "vendor/Direct3D-V3/direct3d/utils").glob("_d3patch_sm120.*.so"))):
            raise ValueError("Rebuild the Linux Direct3D CUDA voxelizers.")
        if full and (tree_digest(nodes) != receipt["nodes_sha256"] or tree_digest(deps) != receipt["deps_sha256"]):
            raise ValueError("Linux Direct3D operators or dependencies have changed. Repair the component.")
        return python, host, nodes, deps
    except (OSError, KeyError, TypeError) as error:
        raise ValueError("Install the optional Linux Direct3D component.") from error


def _run(args, env, *, cwd=None, capture=False):
    return subprocess.run(list(map(str, args)), env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                          capture_output=capture, text=True, timeout=3600, check=True)


def _architecture(python, env):
    probe = ("import sys,torch; assert sys.version_info[:2]==(3,11) and "
             "torch.__version__=='2.11.0+cu130' and torch.cuda.is_available(), "
             "'Direct3D requires the managed CUDA 13 Hi3D engine'; "
             "print('%d.%d' % torch.cuda.get_device_capability())")
    arch = _run([python, "-I", "-B", "-c", probe], env, capture=True).stdout.strip()
    if not re.fullmatch(r"[0-9]{1,2}\.[0-9]", arch):
        raise ValueError("Cannot determine the NVIDIA compute capability for Direct3D.")
    return arch


def _verify_imports(python, nodes, deps, env):
    probe = """import sys
from pathlib import Path
node=Path(sys.argv[1])
sys.path[:0]=[sys.argv[2], str(node), str(node/'vendor/Direct3D-V3')]
import torch, cudavoxelize, transformers
from direct3d.utils import _d3patch_sm120
from direct3d.models.image_encoder import DINOv3FeatureExtractor
from skimage.measure import marching_cubes
import timm
assert transformers.__version__ == '4.57.6' and callable(cudavoxelize.voxelize) and callable(_d3patch_sm120.occupied)
"""
    _run([python, "-I", "-B", "-c", probe, nodes / REFINER, deps], env)


def require_architecture(root, arch):
    receipt = json.loads((root / "runtime/direct3d-v3/linux.json").read_text(encoding="utf-8"))
    if receipt.get("architecture") != arch:
        raise ValueError("The selected NVIDIA GPU changed. Run Direct3D Setup to rebuild its kernels.")


def verify_install(root):
    python, _, nodes, deps = layout(root, full=True)
    env = _environment()
    require_architecture(root, _architecture(python, env))
    _verify_imports(python, nodes, deps, env)
    return python, nodes


def _environment():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("UV_", "PYTHON", "PIP_"))}
    env.update(UV_LINK_MODE="copy", UV_NO_CONFIG="1", PYTHONDONTWRITEBYTECODE="1",
               HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    return env


def _toolkit(env, arch):
    explicit = env.get("TRELLIS_DIRECT3D_CUDA_HOME")
    default = Path("/usr/local/cuda-13.0")
    toolkit = explicit or (default if default.is_dir() else env.get("CUDA_HOME") or "/usr/local/cuda")
    nvcc = Path(toolkit) / "bin/nvcc"
    if not nvcc.is_file():
        if explicit:
            raise ValueError(f"No nvcc in the configured Direct3D toolkit: {nvcc}")
        found = shutil.which("nvcc", path=env.get("PATH"))
        if not found:
            raise ValueError("Install CUDA Toolkit 13.0 with nvcc and set TRELLIS_DIRECT3D_CUDA_HOME.")
        nvcc = Path(found).resolve()
    if "release 13.0," not in _run([nvcc, "--version"], env, capture=True).stdout:
        raise ValueError("Direct3D needs CUDA Toolkit 13.0 to match the managed Linux Hi3D Torch runtime.")
    if not shutil.which(env.get("CXX", "c++"), path=env.get("PATH")):
        raise ValueError("Install a CUDA 13.0-compatible C++ compiler for Direct3D.")
    env.update(CUDA_HOME=str(nvcc.parent.parent), TORCH_CUDA_ARCH_LIST=arch, MAX_JOBS="2")


def _build(python, nodes, env):
    node = nodes / REFINER
    vendor = node / "vendor/Direct3D-V3"
    dense = vendor / "third_party/voxelization"
    with tempfile.TemporaryDirectory(prefix="cuda-", dir=nodes.parent) as temp:
        _run([python, "-I", "-B", "setup.py", "build_ext", "--build-lib", node, "--build-temp", temp],
             env, cwd=dense)
        _run([python, "-I", "-B", node / "sparse_voxel/build_sparse.py"], env, cwd=temp)
    # The pinned fork gates its pread loader on Windows. The same safetensors
    # backend is available in the pinned Linux wheel and enables block streaming.
    worker = node / "worker.py"
    content = worker.read_bytes()
    needle = b'if sys.platform == "win32" and isinstance(pipe.repo, Path) and stage in (512, 1024, 1536):'
    if content.count(needle) != 1:
        raise ValueError("The pinned Direct3D checkpoint loader changed.")
    worker.write_bytes(content.replace(needle, needle.replace(b'== "win32"', b'in ("win32", "linux")')))
    for path in node.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".dll", ".pyd", ".exe", ".bat", ".cmd"}:
            path.unlink()


def ensure(root, pins):
    root = Path(root).resolve()
    home = safe_path(root, "runtime/direct3d-v3")
    if (home / "linux.json").is_file():
        try:
            return verify_install(root)
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            print(f"Preparing a new Linux Direct3D deployment: {error}", flush=True)
    _, python = _host(root, True)
    env = _environment()
    arch = _architecture(python, env)
    _toolkit(env, arch)
    home.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=home) as temporary:
        stage = Path(temporary)
        nodes, deps = stage / "nodes", stage / "deps"
        for item in pins["sources"]:
            name = item["name"]
            if name in HOST_NODES:
                continue
            if name not in {REFINER, VECSHAPE}:
                raise ValueError("Unexpected Linux Direct3D source.")
            archive = fetch_asset(root, item, Path(".downloads/direct3d-v3") / f"{name}-{item['revision']}.zip")
            extract(archive, nodes / name, strip_root=True)
            if tree_digest(nodes / name) != item["tree_sha256"]:
                raise ValueError(f"Unexpected Direct3D source contents for {name}.")
        _run([safe_path(root, ".tools/uv/uv"), "pip", "install", "--python", python,
              "--target", deps, "--no-deps", "--require-hashes", "--link-mode", "copy",
              "-r", root / OVERLAY], env)
        _build(python, nodes, env)
        _verify_imports(python, nodes, deps, env)
        deployed = home / ("l-" + uuid4().hex)
        receipt = dict(schema=1, deployment=deployed.name, architecture=arch,
                       python=python.relative_to(root).as_posix(), pins=_pins(root),
                       nodes_sha256=tree_digest(nodes), deps_sha256=tree_digest(deps))
        pending = stage / "linux.json"
        pending.write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        deployed.mkdir()
        try:
            nodes.rename(deployed / "nodes")
            deps.rename(deployed / "deps")
            os.replace(pending, home / "linux.json")
        except BaseException:
            shutil.rmtree(deployed)
            raise
    return python, deployed / "nodes"
