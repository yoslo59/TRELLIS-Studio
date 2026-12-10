"""Install or verify the pinned Direct3D V3 component on a Windows or Linux x64 Studio host."""

import argparse
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from direct3d_setup import check, manifest, shared_assets, verified
from direct3d_budget import verify_budget_runtime
from hi3d_setup_sources import tree_digest
from installer.kimodo_install_common import lock
from installer.native_workflow_install_common import fetch_asset, safe_path
from installer.setup import extract


def run(command, env):
    subprocess.run([str(x) for x in command], env=env, check=True, timeout=7200)


def hardware(runtime):
    python = runtime / "venv/Scripts/python.exe"
    probe = """import sys, pathlib, torch, torchvision, transformers, triton
assert sys.version_info[:2]==(3,12) and sys.maxsize>2**32
assert torch.__version__=='2.8.0+cu128' and torchvision.__version__=='0.23.0+cu128'
assert transformers.__version__=='4.57.6' and triton.__version__=='3.8.0'
if not torch.cuda.is_available(): raise ValueError('Direct3D V3 requires an available NVIDIA CUDA GPU')
arch=torch.cuda.get_device_capability()
if not any(arch[0]==major and arch[1]>=minor for major,minor in ((7,5),(8,6),(8,9),(12,0))):
    raise ValueError(f'The pinned Direct3D CUDA extensions have no matching cubin for {arch}')
node=pathlib.Path(sys.argv[1])
sys.path.insert(0,str(node));import cudavoxelize
sys.path.insert(0,str(node/'vendor/Direct3D-V3/direct3d/utils'));import _d3patch_sm120
print('Direct3D CUDA modules imported on', torch.cuda.get_device_name(), arch)"""
    run([python, "-I", "-B", "-c", probe, runtime / "nodes/ComfyUI-Direct3D-V3"], os.environ.copy())


def missing_converted(root, entries):
    missing = []
    for entry in entries:
        target = safe_path(root, entry["path"])
        if not target.exists():
            missing.append(entry)
            continue
        try:
            verified(target, entry, True)
        except ValueError as error:
            raise ValueError(
                f"The existing VecShape file differs from its pinned output. "
                f"Move it aside and run component repair again: {target}"
            ) from error
    return missing


def ensure_windows(root, runtime, pins, env, uv):
    for src in pins["sources"]:
        name = src["name"]
        folder = safe_path(
            root, runtime / ("ComfyUI" if name == "ComfyUI" else "nodes/" + name)
        )
        if folder.exists() and tree_digest(folder) == src["tree_sha256"]:
            continue
        archive = fetch_asset(
            root, src, Path(".downloads/direct3d-v3") / (name + "-" + src["revision"] + ".zip")
        )
        extract(archive, folder, strip_root=True)
        if tree_digest(folder) != src["tree_sha256"]:
            raise ValueError("Unexpected Direct3D node source: " + name)
    exe = runtime / "venv/Scripts/python.exe"
    if not exe.is_file():
        run([uv, "python", "install", "3.12.16"], env)
        run([uv, "venv", "--managed-python", "--python", "3.12.16", runtime / "venv"], env)
    wheels = SOURCE / "installer/requirements-direct3d-windows312.lock.txt"
    run([uv, "pip", "sync", "--python", exe, "--require-hashes", "--strict", wheels], env)
    run([uv, "pip", "check", "--python", exe], env)
    hardware(runtime)
    return exe, runtime / "nodes"


def ensure(root, *, accept_model_terms=False, verify_only=False):
    from installer.direct3d_dino import ensure_direct3d_dino, verify_direct3d_dino

    if sys.platform not in ("win32", "linux") or platform.machine().lower() not in ("amd64", "x86_64"):
        raise ValueError("The pinned Direct3D V3 component requires Windows x64 or Linux x86_64.")
    root = Path(root).resolve()
    runtime = safe_path(root, "runtime/direct3d-v3")
    if verify_only:
        verify_budget_runtime(root)
        check(root, full=True)
        verify_direct3d_dino(root)
        if sys.platform == "linux":
            from installer.direct3d_linux import verify_install

            verify_install(root)
        else:
            hardware(runtime)
        return
    if not accept_model_terms:
        raise ValueError(
            "Review and accept the DINOv3 and FLUX Klein base model terms before installing Direct3D."
        )
    verify_budget_runtime(root)
    uv = safe_path(root, ".tools/uv/uv.exe" if os.name == "nt" else ".tools/uv/uv")
    if not uv.is_file():
        raise ValueError("Install the Studio setup tools before installing Direct3D.")
    runtime.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "UV_LINK_MODE": "copy",
        "UV_PYTHON_INSTALL_DIR": str(runtime / "python"),
        "UV_CACHE_DIR": str(root / ".downloads/direct3d-v3/wheel-cache"),
        "UV_NO_CONFIG": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    with lock(safe_path(root, runtime / "install.lock")):
        pins = manifest("direct3d-assets.json")
        if sys.platform == "linux":
            from installer.direct3d_linux import ensure as ensure_linux

            exe, nodes = ensure_linux(root, pins)
        else:
            exe, nodes = ensure_windows(root, runtime, pins, env, uv)
        ensure_direct3d_dino(root, accept_license=True)
        for path, entry in shared_assets(root):
            fetch_asset(root, entry, path)
        missing = missing_converted(root, pins["converted"])
        converted = safe_path(root, "models/VecShape_int8")
        for entry in pins["models"]:
            if not missing and entry["path"].startswith("models/direct3d-vecshape-source/"):
                continue
            fetch_asset(root, entry, entry["path"])
        if missing:
            with tempfile.TemporaryDirectory(
                prefix="direct3d-vec-", dir=root / "models"
            ) as temporary:
                stage = Path(temporary) / "VecShape_int8"
                # The converter runs tensor-by-tensor on CPU. This keeps inference GPUs available.
                run(
                    [
                        exe,
                        "-I",
                        "-B",
                        nodes / "VecShape-ComfyUI-nodes/tools/quantize_vecshape.py",
                        root / "models/direct3d-vecshape-source",
                        stage,
                    ],
                    {
                        **env,
                        "CUDA_VISIBLE_DEVICES": "-1",
                        "OMP_NUM_THREADS": "4",
                        "MKL_NUM_THREADS": "4",
                    },
                )
                if sys.platform == "linux":
                    # The upstream converter writes this metadata using the host
                    # newline. Match our pinned byte-for-byte cross-platform file.
                    metadata = stage / "quantization.json"
                    metadata.write_bytes(metadata.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
                for entry in pins["converted"]:
                    verified(
                        stage / Path(entry["path"]).relative_to("models/VecShape_int8"), entry, True
                    )
                if not converted.exists():
                    stage.replace(converted)
                else:
                    for entry in missing:
                        target = safe_path(root, entry["path"])
                        target.parent.mkdir(parents=True, exist_ok=True)
                        (stage / target.relative_to(converted)).rename(target)
        check(root, full=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=SOURCE)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--accept-model-terms", action="store_true")
    args = parser.parse_args()
    ensure(args.root, accept_model_terms=args.accept_model_terms, verify_only=args.verify_only)
    print("Direct3D V3 component verified.")
