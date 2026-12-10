"""Execute a pinned, named Direct3D V3 graph in five disposable offline processes."""

import argparse
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from direct3d_candidates import PHASES, PHASE_TITLES, PROFILES, input_roles, prompt, recipe
from direct3d_phases import build_phase
from direct3d_setup import SOURCE, check, model_paths


def runtime_status(profile_id, *, root=None):
    if profile_id not in PROFILES:
        return dict(available=False, reason="Unknown Direct3D V3 profile.")
    try:
        check(Path(root or SOURCE))
    except (OSError, ValueError) as error:
        return dict(available=False, reason=str(error))
    return dict(available=True, reason="")


def _launch(task, work, runtime, job, cancelled, progress):
    import psutil
    from hi3d_comfy import _environment
    from native_process import owned_process

    phase = task["phase"]
    task_file = work / "task.json"
    task_file.write_text(json.dumps(task), encoding="utf-8")
    args = [
        str(runtime / "venv/Scripts/python.exe"),
        "-I",
        "-B",
        "-u",
        "-X",
        "utf8",
        str(Path(__file__).resolve()),
        str(task_file),
    ]
    env = _environment(work)
    env.update(
        PYTHONDONTWRITEBYTECODE="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        NUMBA_CACHE_DIR=str(work / "scratch/numba"),
    )
    floor = 2 * 1024**3
    with (job / ("direct3d-" + phase + ".log")).open("wb") as log:
        limits = dict(
            memory_limit_bytes=min(24 * 1024**3, int(psutil.virtual_memory().total * 0.75)),
            cores=4,
            below_normal=True,
        )
        with owned_process(
            args, cwd=runtime / "ComfyUI", env=env, stdout=log, stderr=subprocess.STDOUT, **limits
        ) as owned:
            proc = owned.process
            started = monotonic()
            offset = 0
            while proc.poll() is None:
                if cancelled():
                    raise InterruptedError("Direct3D generation cancelled.")
                if monotonic() - started > 7200:
                    raise TimeoutError("Direct3D phase timed out: " + phase)
                if psutil.virtual_memory().available < floor:
                    raise RuntimeError("Direct3D stopped to preserve available system memory.")
                status = work / "active-nodes.log"
                if status.is_file():
                    with status.open("rb") as stream:
                        stream.seek(offset)
                        for line in stream:
                            if not line.endswith(b"\n"):
                                break
                            offset += len(line)
                            key = line.decode("ascii").strip()
                            if key in task["prompt"]:
                                progress(key, task["prompt"][key]["class_type"])
                try:
                    proc.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass
    result = (
        json.loads((work / "result.json").read_text(encoding="utf-8"))
        if (work / "result.json").is_file()
        else {}
    )
    if proc.returncode or not result.get("success"):
        raise RuntimeError(
            f"Direct3D {phase} failed: " + str(result.get("error") or "See the phase log.")
        )
    return result


def _images(image_path, inputs, profile):
    refs = {"front": Path(image_path)}
    if not isinstance(inputs, dict) or set(inputs) != (set(input_roles(profile)) - {"front"}):
        raise ValueError(
            "Supply the named "
            + ", ".join(input_roles(profile))
            + " references for this Direct3D workflow."
        )
    refs.update({k: Path(p) for k, p in inputs.items()})
    if any(
        not p.is_file() or p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp")
        for p in refs.values()
    ):
        raise ValueError("Direct3D references must be PNG, JPEG or WebP files.")
    return refs


def inspect_output(path, texture_size):
    """Verify that the exported primitives use their embedded UltraTex atlas."""
    import struct
    from io import BytesIO
    from PIL import Image
    from studio_import import validate_glb

    doc = validate_glb(path)
    triangles = 0
    textures = set()
    try:
        for mesh in doc["meshes"]:
            for primitive in mesh["primitives"]:
                if primitive.get("mode", 4) != 4 or "TEXCOORD_0" not in primitive["attributes"]:
                    raise ValueError("The Direct3D surface requires textured triangles with UVs.")
                count = doc["accessors"][primitive["indices"]]["count"]
                if count < 3 or count % 3:
                    raise ValueError("Invalid Direct3D triangle indices.")
                triangles += count // 3
                pbr = doc["materials"][primitive["material"]]["pbrMetallicRoughness"]
                textures.add(doc["textures"][pbr["baseColorTexture"]["index"]]["source"])
        if not triangles or not textures:
            raise ValueError("Missing textured Direct3D geometry.")
        with path.open("rb") as stream:
            stream.seek(12)
            json_length = struct.unpack("<I", stream.read(4))[0]
            stream.seek(20 + json_length)
            length, kind = struct.unpack("<II", stream.read(8))
            if kind != 0x004E4942:
                raise ValueError("Missing embedded Direct3D binary data.")
            binary_offset = stream.tell()
            for index in textures:
                view = doc["bufferViews"][doc["images"][index]["bufferView"]]
                begin, size = view.get("byteOffset", 0), view["byteLength"]
                if (
                    view["buffer"] != 0
                    or begin < 0
                    or size <= 0
                    or size > 128 * 1024**2
                    or begin + size > length
                ):
                    raise ValueError("Invalid embedded Direct3D texture.")
                stream.seek(binary_offset + begin)
                with Image.open(BytesIO(stream.read(size))) as image:
                    if image.size != (texture_size, texture_size):
                        raise ValueError("The baked atlas has the wrong resolution.")
                    image.verify()
    except (KeyError, IndexError, TypeError, OSError, struct.error) as error:
        raise ValueError(
            "The Direct3D GLB could not verify its triangles, UVs and embedded UltraTex texture."
        ) from error
    return dict(
        output_triangles=triangles, output_atlas_size=texture_size, output_bytes=path.stat().st_size
    )


def run_profile(
    profile_id,
    image_path,
    output_path,
    job_dir,
    progress=None,
    *,
    inputs,
    workflow_options=None,
    cancelled=None,
    root=None,
    validate_only=False,
):
    from comfy_profiles import _validate_glb
    from direct3d_candidates import schema, summary

    root = Path(root or SOURCE).resolve()
    cancelled = cancelled or (lambda: False)
    progress = progress or (lambda label, percent: None)
    refs = _images(image_path, inputs, profile_id)
    full = prompt(profile_id, workflow_options)
    report = summary(profile_id, workflow_options)
    stage_labels = {stage["id"]: stage["title"] for stage in schema(profile_id)["stages"]}
    phase_seconds = {}
    output = Path(output_path).resolve()
    job = Path(job_dir).resolve()
    if not output.is_relative_to(job) or output.suffix.lower() != ".glb" or output.exists():
        raise ValueError("Direct3D needs a new GLB destination inside its job folder.")
    job.mkdir(parents=True, exist_ok=True)
    progress("Checking Direct3D V3 and UltraTex dependencies", 2)
    runtime = check(root, full=True, cancelled=cancelled)
    started = monotonic()
    stage_starts = (4, 27, 60, 70, 78)
    with TemporaryDirectory(prefix="d3-", dir=job, ignore_cleanup_errors=True) as scratch:
        scratch = Path(scratch)
        for directory in ("input", "output", "temp", "scratch", "user", "custom_nodes"):
            (scratch / directory).mkdir()
        from hi3d_comfy import _preflight_cache

        _preflight_cache(scratch, job)
        files = {}
        for role, src in refs.items():
            name = role + src.suffix.lower()
            shutil.copyfile(src, scratch / "input" / name)
            files[role] = name
        (scratch / "paths.yaml").write_text(json.dumps(model_paths(root)), encoding="utf-8")
        for index, (phase, title) in enumerate(zip(PHASES, PHASE_TITLES)):
            if cancelled():
                raise InterruptedError("Direct3D generation cancelled.")
            progress(title, stage_starts[index])
            graph = build_phase(profile_id, full, phase, scratch, root / "models", files)
            task = dict(
                profile=profile_id,
                phase=phase,
                prompt=graph,
                root=str(root),
                job=str(job),
                validate_only=validate_only,
            )
            for name in ("result.json", "active-nodes.log"):
                (scratch / name).unlink(missing_ok=True)

            def progress_node(key, _operator):
                if key in stage_labels:
                    progress(f"Direct3D · {key} · {stage_labels[key]}", stage_starts[index])

            phase_started = monotonic()
            _launch(
                task,
                scratch,
                runtime,
                job,
                cancelled,
                progress_node,
            )
            phase_seconds[phase] = round(monotonic() - phase_started, 2)
            if validate_only:
                continue
            if phase == "refine":
                outputs = list((scratch / "output" / "Direct3D-V3").glob("*.glb"))
                if len(outputs) != 1:
                    raise RuntimeError(
                        "Direct3D produced an unexpected number of refined surfaces."
                    )
                _validate_glb(outputs[0])
                outputs[0].replace(scratch / "refined.glb")
        if not validate_only:
            outputs = list((scratch / "output" / "UltraTex").glob("direct3d_textured*.glb"))
            if len(outputs) != 1:
                raise RuntimeError("UltraTex did not produce the final Direct3D GLB.")
            report.update(inspect_output(outputs[0], report["texture_size"]))
            if cancelled():
                raise InterruptedError("Direct3D generation cancelled.")
            outputs[0].replace(output)
    return dict(
        engine="Direct3D V3",
        profile=profile_id,
        workflow_sha256=recipe(profile_id)["sha256"],
        validated_only=validate_only,
        elapsed_seconds=round(monotonic() - started, 2),
        phase_seconds=phase_seconds,
        **report,
    )


def child(task_file):
    task = json.loads(task_file.read_text(encoding="utf-8"))
    work = task_file.parent
    root = Path(task["root"])
    host = root / "runtime/direct3d-v3/ComfyUI"
    sys.path.insert(0, str(host))
    sys.argv = [
        str(host / "main.py"),
        "--base-directory",
        str(work),
        "--models-directory",
        str(root / "models"),
        "--input-directory",
        str(work / "input"),
        "--output-directory",
        str(work / "output"),
        "--temp-directory",
        str(work / "temp"),
        "--user-directory",
        str(work / "user"),
        "--extra-model-paths-config",
        str(work / "paths.yaml"),
        "--disable-auto-launch",
        "--offline",
        "--reserve-vram",
        "2.0",
        "--disable-all-custom-nodes",
        "--whitelist-custom-nodes",
        "ComfyUI-Direct3D-V3",
        "VecShape-ComfyUI-nodes",
        "ComfyUI-GGUF",
        "comfyui_ultratex_modular",
    ]
    if task["validate_only"]:
        sys.argv.append("--cpu")
    import comfy.options

    comfy.options.enable_args_parsing()
    import cuda_malloc
    import comfyui_version

    if comfyui_version.__version__ != "0.45.4":
        raise RuntimeError("The Direct3D profiles require ComfyUI 0.45.4.")
    main = runpy.run_path(
        str(host / "main.py"), run_name="studio_direct3d", init_globals={"cuda_malloc": cuda_malloc}
    )
    loop, server, _ = main["start_comfyui"]()
    try:
        from hi3d_phases import register_nodes
        from direct3d_phases import register_captures
        import nodes

        register_nodes(nodes, work)
        register_captures(nodes, Path(task["job"]), task["profile"])
        graph = task["prompt"]
        key = str(uuid4())

        def announce(event, data, sid=None):
            if event == "executing" and data.get("node") in graph:
                with (work / "active-nodes.log").open("ab") as stream:
                    stream.write(data["node"].encode("ascii") + b"\n")

        server.send_sync = announce
        ok, error, outputs, issues = loop.run_until_complete(
            main["execution"].validate_prompt(key, graph, None)
        )
        if not ok or issues:
            print(json.dumps({"error": error, "nodes": issues}, default=str))
            raise ValueError(
                "The installed operators rejected this graph. See the Direct3D phase log."
            )
        if not task["validate_only"]:
            from hi3d_comfy import _run_inline_prompt, _execution_failure

            history = _run_inline_prompt(main["execution"], loop, server, graph, key, outputs)
            if history["status"]["status_str"] != "success":
                raise RuntimeError(_execution_failure(history).replace("Hi3D", "Direct3D"))
        return dict(success=True, nodes=len(graph))
    finally:
        server.asset_manager.shutdown()
        loop.close()


if __name__ == "__main__":
    args = argparse.ArgumentParser()
    args.add_argument("task", type=Path)
    path = args.parse_args().task
    try:
        result = child(path)
    except Exception as error:
        (path.parent / "result.json").write_text(
            json.dumps(dict(success=False, error=str(error)[:800])), encoding="utf-8"
        )
        raise
    (path.parent / "result.json").write_text(json.dumps(result), encoding="utf-8")
