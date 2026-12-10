"""Paths and verification for the optional Direct3D V3 component."""

from functools import lru_cache
import hashlib
import json
from pathlib import Path
import sys
from studio_model_assets import model_asset_path

SOURCE = Path(__file__).resolve().parent


def manifest(name):
    return json.loads((SOURCE / "installer" / name).read_text(encoding="utf-8"))


@lru_cache(maxsize=256)
def _digest(path, size, modified, changed):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified(path, entry, full):
    if not path.is_file() or path.is_symlink() or path.stat().st_size != entry["bytes"]:
        raise ValueError(
            f"Missing or incomplete Direct3D dependency: {path.name}. Repair the Direct3D component."
        )
    stat = path.stat()
    if full and _digest(path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) != entry["sha256"]:
        raise ValueError(f"Checksum mismatch for {path.name}. Repair the Direct3D component.")


def shared_assets(root):
    root = Path(root)
    for entry in manifest("hi3d-manifest.json")["weights"]:
        if entry["path"].startswith("dinov2-large/"):
            yield root / "models/hi3d" / entry["path"], entry
    for entry in manifest("native-game-geometry-manifest.json")["weights"]:
        if entry["path"] == "background_removal/birefnet.safetensors":
            yield model_asset_path(root, "native-pixal3d", entry["path"]), entry
    for entry in manifest("ultratex-manifest.json")["assets"]:
        path = entry["path"]
        if "ultratex_flux2_mr" not in path:
            yield model_asset_path(root, "ultratex", path), entry


def engine_paths(root):
    root = Path(root)
    if sys.platform == "linux":
        from installer.direct3d_linux import layout

        return layout(root)
    if sys.platform != "win32":
        raise ValueError("Direct3D V3 requires an NVIDIA Windows or Linux x64 component.")
    runtime = root / "runtime/direct3d-v3"
    return runtime / "venv/Scripts/python.exe", runtime / "ComfyUI", runtime / "nodes", None


def check(root, *, full=False, reuse_verified_weights=False, cancelled=lambda: False):
    root = Path(root)
    runtime = root / "runtime/direct3d-v3"
    python, _, _, _ = engine_paths(root)
    if not python.is_file():
        raise ValueError("Install the optional Direct3D V3 component.")
    lock = manifest("direct3d-assets.json")
    if sys.platform == "linux" and full:
        from installer.direct3d_linux import layout

        layout(root, full=True)
    for item in lock["sources"] if sys.platform == "win32" else ():
        path = (
            runtime / "ComfyUI" if item["name"] == "ComfyUI" else runtime / "nodes" / item["name"]
        )
        if not path.is_dir():
            raise ValueError("Repair the Direct3D V3 program and node packages.")
        if full:
            from hi3d_setup_sources import tree_digest

            if tree_digest(path) != item["tree_sha256"]:
                raise ValueError(
                    "The pinned Direct3D source differs: "
                    + item["name"]
                    + ". Repair the Direct3D component."
                )
    files = [
        (root / e["path"], e) for e in lock["models"] if e["path"].startswith("models/direct3d-v3/")
    ]
    files.extend((root / e["path"], e) for e in lock["converted"])
    files.extend(shared_assets(root))
    encoder_manifest = manifest("direct3d-dino-manifest.json")
    encoder = root / "models" / encoder_manifest["directory"]
    if not (encoder / "model.safetensors").is_file():
        raise ValueError("Install the Meta DINOv3 ViT-H+ encoder for Direct3D V3.")
    files.extend((encoder / item["name"], item) for item in encoder_manifest["files"])
    stamps = []
    for path, entry in files:
        if cancelled():
            raise InterruptedError("Direct3D generation cancelled.")
        verified(path, entry, full and not reuse_verified_weights)
        if full and reuse_verified_weights:
            stamps.append((str(path), entry["bytes"], path.stat().st_mtime_ns, entry["sha256"]))
    if stamps:
        from hi3d_comfy import verify_models

        # Share the Hi3D size/timestamp/hash policy across separate Studio workers.
        try:
            verify_models(
                {
                    "verification_cache": str(runtime / "verified-models.json"),
                    "verified_weights": stamps,
                },
                cancelled,
            )
        except ValueError as error:
            raise ValueError(str(error).replace("Hi3D", "Direct3D")) from error
    return runtime


def model_paths(root, *, engine=None):
    _, host, nodes, deps = engine or engine_paths(root)
    result = {"studio_direct3d_nodes": {"custom_nodes": str(nodes)}}
    if deps is not None:
        result["studio_hi3d_nodes"] = {"custom_nodes": str(host / "custom_nodes")}
    for path, _ in shared_assets(root):
        group = path.parent.name
        if group in (
            "background_removal",
            "diffusion_models",
            "loras",
            "ultratex",
            "vae",
            "text_encoders",
        ):
            result.setdefault("studio_" + group, {})[group] = str(path.parent)
    return result
