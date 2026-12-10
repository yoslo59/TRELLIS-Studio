"""Execute a pinned, named Direct3D V3 graph in five disposable offline processes."""

import argparse
import json
import os
import re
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

from direct3d_candidates import PHASES, PHASE_TITLES, PROFILES, input_roles, prompt, recipe, refiner
from direct3d_phases import build_phase
from direct3d_setup import SOURCE, check, engine_paths, model_paths


def runtime_status(profile_id, *, root=None):
    if profile_id not in PROFILES:
        return dict(available=False, reason="Unknown Direct3D V3 profile.")
    try:
        check(Path(root or SOURCE))
    except (OSError, ValueError) as error:
        return dict(available=False, reason=str(error))
    return dict(available=True, reason="")


class RefinerSteps:
    """Track only the stage list and completed steps emitted by the pinned Direct3D worker."""

    def __init__(self):
        self.stages = ()
        self.completed = 0

    def read(self, line):
        if b"[Direct3D-V3] " not in line:
            return None
        stage_list = re.search(rb"INFO Stages=\[([0-9, ]+)\]", line)
        if stage_list:
            self.stages = tuple(int(value) for value in stage_list[1].split(b","))
        # tqdm can prefix PROGRESS with the previous step's elapsed-time display.
        match = re.search(rb"\bPROGRESS (\d+) (\d+) (\d+)\b", line)
        if not match:
            return None
        stage, value, total = map(int, match.groups())
        if stage not in self.stages or not 0 < value <= total:
            return None
        completed = self.stages.index(stage) * total + value
        if completed <= self.completed:
            return None
        self.completed = completed
        return completed, len(self.stages) * total


def complete_lines(stream):
    while True:
        offset = stream.tell()
        line = stream.readline()
        if not line.endswith(b"\n"):
            stream.seek(offset)
            return
        yield line


def _launch(task, work, runtime, job, cancelled, progress):
    import psutil
    from hi3d_comfy import _environment
    from native_process import owned_process

    phase = task["phase"]
    root = Path(task["root"])
    engine = engine_paths(root)
    python, host, _, _ = engine
    (work / "paths.yaml").write_text(json.dumps(model_paths(root, engine=engine)), encoding="utf-8")
    task_file = work / "task.json"
    task_file.write_text(json.dumps(task), encoding="utf-8")
    args = [
        str(python),
        "-I",
        "-B",
        "-u",
        "-X",
        "utf8",
        str(Path(__file__).resolve()),
        str(task_file),
    ]
    env = {k: v for k, v in _environment(work).items() if not k.startswith("DIRECT3D_V3_")}
    env.update(
        PYTHONDONTWRITEBYTECODE="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        NUMBA_CACHE_DIR=str(work / "scratch/numba"),
    )
    if os.name != "nt":
        env["TMPDIR"] = str(work / "scratch")
    floor = 2 * 1024**3
    log_path = job / ("direct3d-" + phase + ".log")
    ref = refiner(task["prompt"]) if phase == "refine" else None
    refiner_steps = RefinerSteps()
    with log_path.open("wb") as log, log_path.open("rb") as native_log:
        limits = dict(
            memory_limit_bytes=min(24 * 1024**3, int(psutil.virtual_memory().total * 0.75)),
            cores=4,
            below_normal=True,
        ) if os.name == "nt" else {}
        with owned_process(
            args, cwd=host, env=env, stdout=log, stderr=subprocess.STDOUT, **limits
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
                            fields = line.decode("ascii").split()
                            if fields and fields[0] in task["prompt"]:
                                if len(fields) == 1 or fields[0] != ref:
                                    progress(fields[0], fields[1:])
                if ref:
                    for line in complete_lines(native_log):
                        counts = refiner_steps.read(line)
                        if counts:
                            progress(ref, counts)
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
    runtime = check(root, full=True, reuse_verified_weights=True, cancelled=cancelled)
    started = monotonic()
    stage_starts = (4, 27, 60, 70, 78)
    with TemporaryDirectory(prefix="d3-", dir=job, ignore_cleanup_errors=True) as scratch:
        scratch = Path(scratch)
        for directory in ("input", "output", "temp", "scratch", "user", "custom_nodes", "headless-web"):
            (scratch / directory).mkdir()
        from hi3d_comfy import _preflight_cache

        _preflight_cache(scratch, job)
        files = {}
        for role, src in refs.items():
            name = role + src.suffix.lower()
            shutil.copyfile(src, scratch / "input" / name)
            files[role] = name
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

            def progress_node(key, counts):
                if key in stage_labels:
                    suffix = f" ({counts[0]}/{counts[1]})" if len(counts) == 2 else ""
                    progress(f"Direct3D · {key} · {stage_labels[key]}{suffix}", stage_starts[index])

            phase_started = monotonic()
            result = _launch(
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
                report["refiner_memory_policy"] = result["refiner_memory_policy"]
                outputs = list((scratch / "output" / "Direct3D-V3").glob("*.glb"))
                if len(outputs) != 1:
                    raise RuntimeError(
                        "Direct3D produced an unexpected number of refined surfaces."
                    )
                _validate_glb(outputs[0])
                outputs[0].replace(scratch / "refined.glb")
                from direct3d_preview import capture_refined_surface

                capture_refined_surface(job, scratch / "refined.glb")
        if not validate_only:
            outputs = list((scratch / "output" / "UltraTex").glob("direct3d_textured*.glb"))
            if len(outputs) != 1:
                raise RuntimeError("UltraTex did not produce the final Direct3D GLB.")
            report.update(inspect_output(outputs[0], report["texture_size"]))
            if profile_id == "direct3d_low_poly" and report["output_triangles"] > report["triangles"]:
                raise ValueError("The exported Direct3D mesh exceeds the requested Low Poly triangle budget.")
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


def progress_record(event, data, graph):
    """Forward only an executing node or the integer counts reported by its Comfy ProgressBar."""
    if event not in ("executing", "progress") or not isinstance(data, dict):
        return None
    key = str(data.get("node"))
    if key not in graph:
        return None
    fields = [key]
    if event == "progress":
        value, total = data.get("value"), data.get("max")
        if type(value) is not int or type(total) is not int or not (0 <= value <= total and total > 0):
            return None
        fields.extend((str(value), str(total)))
    return (" ".join(fields) + "\n").encode("ascii")


def refiner_memory_policy(graph, device_bytes):
    # The upstream worker selects block streaming automatically up to 9 GiB.
    # A 12 GiB WDDM run with the full token cap spilled over 6 GiB into system memory.
    budget = graph[refiner(graph)]["inputs"]["max_tokens"]
    if 9 * 1024**3 < device_bytes <= 12 * 1024**3 and budget > 80_000:
        return "request_block_streaming"
    return "upstream_auto"


def child(task_file):
    task = json.loads(task_file.read_text(encoding="utf-8"))
    work = task_file.parent
    root = Path(task["root"])
    _, host, _, deps = engine_paths(root)
    if deps is not None:
        sys.path.insert(0, str(deps))
        # The fork launches a second interpreter for the refiner. Scope its
        # transformer/meshing overlay to this job and its subprocesses.
        os.environ["PYTHONPATH"] = str(deps)
    (work / "headless-web").mkdir(exist_ok=True)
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
        "--front-end-root",
        str(work / "headless-web"),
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
    # Comfy replaces stdout on startup. Flush each nested worker progress line to the job log.
    sys.stdout.reconfigure(line_buffering=True)
    try:
        from hi3d_phases import register_nodes
        from direct3d_phases import register_captures
        import nodes

        register_nodes(nodes, work)
        register_captures(nodes, Path(task["job"]), task["profile"], root=root, work=work)
        graph = task["prompt"]
        metrics = {}
        if task["phase"] == "refine" and not task["validate_only"]:
            import torch

            if deps is not None:
                from installer.direct3d_linux import require_architecture

                require_architecture(root, "%d.%d" % torch.cuda.get_device_capability())

            policy = refiner_memory_policy(graph, torch.cuda.get_device_properties(0).total_memory)
            metrics["refiner_memory_policy"] = policy
            if policy == "request_block_streaming":
                os.environ["DIRECT3D_V3_STREAM_BLOCKS"] = "1"
            print("Studio Direct3D refiner memory policy:", policy, flush=True)
        key = str(uuid4())

        def announce(event, data, sid=None):
            record = progress_record(event, data, graph)
            if record:
                with (work / "active-nodes.log").open("ab") as stream:
                    stream.write(record)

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
        return dict(success=True, nodes=len(graph), **metrics)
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
