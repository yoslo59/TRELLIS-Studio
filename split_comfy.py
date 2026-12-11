"""Editable PixelArtistry Character Part 08 and shared ComfyUI game finishing."""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

SOURCE = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path.insert(0, str(SOURCE))
from split_character import PROFILE_ID
from split_comfy_nodes import SLOTS, WTIVO_WRAPPERS
from split_comfy_phases import build_finish_phase

TITLE = "Game Asset · TRELLIS.2 · Character Part"
PROMPT_HASH = "6100c02fd5a560f32f02e4ffcc4f5cb599294be58d5200ff643a9452948237b8"
SOURCE_HASH = "b2544827078bdeb7025ab0c6ed5f5d02c54490be95905f2b11f3c7c1de79d07b"
RECIPE = SOURCE / "comfy_workflows/split-character-08.json"


def _read(path):
    return Path(path).read_text(encoding="utf-8-sig")


@lru_cache(maxsize=1)
def _recipe():
    doc = json.loads(_read(RECIPE))
    payload = json.dumps(doc["prompt"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    if hashlib.sha256(payload.encode()).hexdigest() != PROMPT_HASH or doc["source_sha256"] != SOURCE_HASH:
        raise ValueError("The Character Part ComfyUI graph differs from its pinned workflow 08.")
    return doc["prompt"]


def _check_id(profile_id):
    if profile_id != PROFILE_ID:
        raise ValueError("Unknown Character Part profile.")


@lru_cache(maxsize=1)
def _schema():
    from native_workflow_options import schema
    fields_by_stage = {s["id"]: s for s in schema("game_asset_native")["stages"]}
    graph, stages, links, depth = _recipe(), [], [], {}
    for key, node in graph.items():
        old = fields_by_stage.get(key, {})
        fields = []
        for field in old.get("fields", []):
            name = field["name"]
            values = node["inputs"]
            if name not in values or isinstance(values[name], (list, dict)) or name in ("blender_path", "spill_directory"):
                continue
            field = deepcopy(field)
            if field.get("hint"):
                field["hint"] = field["hint"].replace("The native stage uses this reference value.",
                                                      "This input follows the pinned workflow.")
            default = values[name]
            if isinstance(field["default"], str) and isinstance(default, int):
                default = str(default)
            field["default"] = default
            if (key, name) in (("374", "uv_mode"), ("341", "load_output_images")):
                field["locked"] = True
            fields.append(field)
        section = ("UltraTex" if int(key) >= 353 else
                   "Game mesh" if int(key) >= 324 else "TRELLIS.2")
        title = old.get("title", node["class_type"])
        stages.append(dict(id=key, title=title, phase=section, class_type=node["class_type"],
                           type="texture" if section == "UltraTex" else "geometry", fields=fields))
        dependencies = [(name, value[0]) for name, value in node["inputs"].items() if isinstance(value, list)]
        for name, source in dependencies:
            socket = "mesh" if name in ("mesh","model_3d","high_poly","low_poly","file") else (
                "image" if name in ("image","images","reference","mask","masks") else "condition")
            links.append([source, key, socket])
        depth[key] = max((depth[v] + 1 for _, v in dependencies), default=0)
    columns = [[key for key, level in depth.items() if level == i] for i in range(max(depth.values()) + 1)]
    return stages, dict(columns=columns, stages={}, links=links)


def settings(profile_id, overrides=None, *, saved=None):
    from native_workflow_options import _value, _validate_game_options
    _check_id(profile_id)
    stages, _ = _schema()
    result = {s["id"]: {f["name"]: f["default"] for f in s["fields"]} for s in stages}
    for patch in (saved, overrides):
        if patch is None:
            continue
        if not isinstance(patch, dict) or set(patch) - set(result):
            raise ValueError("Unknown Character Part workflow stage.")
        for stage in stages:
            key = stage["id"]
            entry = patch.get(key, {})
            if not isinstance(entry, dict) or set(entry) - set(result[key]):
                raise ValueError(f"Unknown settings for Character Part node {key}.")
            for field in stage["fields"]:
                name = field["name"]
                if name in entry:
                    result[key][name] = _value(field, entry[name])
    for row in result.values():
        if "start_percent" in row and row["start_percent"] > row["end_percent"]:
            raise ValueError("A ComfyUI guidance interval ends before its start.")
    _validate_game_options(result)
    return result


def summary(profile_id, options=None):
    values = settings(profile_id, options)
    return dict(resolution=int(values["94"]["target_resolution"]), triangles=values["335"]["target_tris"],
                texture_size=values["377"]["texture_size"], texture_method="ultratex",
                seed=int(values["3"]["seed"]), remove_bg=True, multiview_texture_refinement=False)


def preview_slots(profile_id):
    _check_id(profile_id)
    rows = [("312", SLOTS["crop"], "TRELLIS.2 input"), ("92", SLOTS["decoded"], "Decoded surface"),
            ("335", SLOTS["reduced"], "Reduced mesh"), ("337", SLOTS["uv"], "UV checker"),
            ("341", SLOTS["normal"], "Baked normal map"), ("375", SLOTS["aligned"], "Aligned reference"),
            ("375", "workflow-ultratex-reference-cutout.png", "UltraTex cutout")]
    for key, task, label in (("358", "albedo", "Base color"), ("364", "mr", "Metallic / roughness")):
        for view in ("front", "back", "top"):
            rows.append((key, f"workflow-ultratex-{task}-{view}.png", f"{label} · {view}"))
    rows.append(("377", SLOTS["atlas"], "Baked base color atlas"))
    return [dict(stage=key, file=file, label=label, group=label) for key, file, label in rows]


def descriptor(profile_id, options=None):
    values = summary(profile_id, options)
    stages, topology = deepcopy(_schema())
    return dict(label=TITLE, resolution=values["resolution"], target_faces=values["triangles"],
                texture_size=values["texture_size"], advanced=stages, topology=topology, custom_profiles=True,
                visual_nodes=dict(inputs={"front": "122"}, output="386",
                                  previews=list(dict.fromkeys(x["stage"] for x in preview_slots(profile_id)))),
                budget_fields=dict(triangles=["335", "target_tris"], texture_size=["377", "texture_size"],
                                   resolution=["94", "target_resolution"]))


def prompt(options=None):
    graph = deepcopy(_recipe())
    effective = settings(PROFILE_ID, options)
    for key, row in effective.items():
        for name, value in row.items():
            default = graph[key]["inputs"][name]
            graph[key]["inputs"][name] = int(value) if type(default) is int and isinstance(value, str) else value
    return graph


def _runtime(root, *, full=False, cancelled=lambda: False, model_profile=PROFILE_ID):
    from hi3d_comfy import LOW_POLY, _runtime as comfy_runtime, verify_models
    from native_game_finish import _pinned_path, _verified_path, QUAD_WHEEL
    from wtivo_runtime import Runtime, _read_runtime
    if sys.platform != "win32":
        raise ValueError("This Game Asset workflow requires the Windows WTiVo geometry component.")
    cfg = comfy_runtime(LOW_POLY, root / "config/comfy-hi3d-runtime.json", model_profile=model_profile)
    geom_root = root / "runtime/native-game-geometry"
    geom = json.loads(_read(geom_root / "runtime.json"))
    if full:
        wtivo = _read_runtime(root)
    else:
        # Frequent library queries only inspect availability. File integrity is
        # verified before every run, including the native WTiVo DLLs.
        local = json.loads(_read(root / "config/wtivo-runtime.json"))
        wtivo = Runtime(Path(local["python"]).resolve(strict=True), Path(local["source"]).resolve(strict=True))
    toolkit = (geom_root / geom["toolkit"]).resolve(strict=True)
    cumesh = (geom_root / geom["cumesh"]).resolve(strict=True)
    _pinned_path(toolkit, "ComfyUI-Mesh-Quad-Reconstruct/nodes.py")
    for name, digest in WTIVO_WRAPPERS.items():
        _verified_path(wtivo.source / name, digest)
    if full:
        if cfg.get("managed_pins"):
            from hi3d_setup_sources import verify
            verify(root, Path(cfg["comfy"]), cfg["managed_pins"])
        for name, digest in QUAD_WHEEL.items():
            _verified_path(cumesh / name, digest)
        verify_models(cfg, cancelled)
    return {**cfg, "toolkit": str(toolkit), "cumesh": str(cumesh),
            "surface_python": str(wtivo.python), "wtivo": str(wtivo.source)}


def runtime_status(profile_id=PROFILE_ID, *, root=None):
    _check_id(profile_id)
    try:
        _runtime(Path(root or SOURCE).resolve())
        _recipe()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        return {"available": False, "reason": str(error)}
    return {"available": True, "reason": ""}


def _child(task_file):
    from hi3d_comfy import COMFY_VERSION, _execution_failure, _run_inline_prompt
    from split_comfy_nodes import register
    task = json.loads(_read(task_file))
    cfg, stage, phase = task["runtime"], task_file.parent, task["phase"]
    directory = Path(cfg["comfy"])
    sys.path.insert(0, str(directory))
    sys.argv = [str(directory / "main.py"), "--base-directory", str(stage),
                "--input-directory", str(stage / "input"), "--output-directory", str(stage / "output"),
                "--user-directory", str(stage / "user"), "--temp-directory", str(stage / "temp"),
                "--extra-model-paths-config", cfg["model_paths"], "--reserve-vram", "3.0", "--fast-disk",
                "--cache-ram", "8", "8", "--disable-auto-launch", "--offline", "--disable-all-custom-nodes",
                "--whitelist-custom-nodes", *cfg["nodes"]]
    import comfy.options
    import comfyui_version
    if comfyui_version.__version__ != COMFY_VERSION:
        raise ValueError("The Character Part graph requires its pinned ComfyUI version.")
    comfy.options.enable_args_parsing()
    import cuda_malloc
    main = runpy.run_path(str(directory / "main.py"), run_name="studio_comfy_game",
                          init_globals={"cuda_malloc": cuda_malloc})
    loop, server, _listener = main["start_comfyui"]()
    try:
        import nodes
        register(nodes, cfg, Path(task["work"]), Path(task["job"]), phase)
        graph = task["prompt"]
        def announce(event, data, sid=None):
            if event != "executing" or not isinstance(data, dict):
                return
            key = str(data.get("node"))
            if key in graph:
                with (stage / "active.log").open("a", encoding="ascii") as stream:
                    stream.write(key + "\n")
        server.send_sync = announce
        identifier = str(uuid4())
        valid, error, outputs, errors = loop.run_until_complete(main["execution"].validate_prompt(identifier, graph, None))
        if not valid or errors:
            raise ValueError("Invalid ComfyUI game graph: " + json.dumps([error, errors], default=str))
        history = _run_inline_prompt(main["execution"], loop, server, graph, identifier, outputs)
        if history["status"]["status_str"] != "success":
            raise RuntimeError(_execution_failure(history))
    finally:
        server.asset_manager.shutdown()
        loop.close()


def _run_phase(cfg, graph, phase, job, work, progress, cancelled, *, source=None, destination=None):
    import psutil
    from hi3d_comfy import _environment, _preflight_cache
    from native_process import owned_process
    from studio_import import validate_glb
    starts = {"geometry": 4, "surface": 48, "prompts": 68, "materials": 73}
    start = monotonic()
    with TemporaryDirectory(prefix="g-", dir=job, ignore_cleanup_errors=True) as scratch:
        stage = Path(scratch)
        for name in ("input", "output", "user", "temp", "scratch", "custom_nodes"):
            (stage / name).mkdir()
        if source is not None:
            shutil.copyfile(source, stage / "input" / graph["122"]["inputs"]["image"])
        if phase == "materials":
            cache = _preflight_cache(stage, job)
            graph["387"]["inputs"]["spill_directory"] = str(cache)
        task = stage / "task.json"
        task.write_text(json.dumps(dict(phase=phase, runtime=cfg, prompt=graph, job=str(job), work=str(work))), encoding="utf-8")
        (job / f"game-comfy-{phase}-prompt.json").write_text(json.dumps(graph, indent=2), encoding="utf-8")
        limits = dict(memory_limit_bytes=min(24 * 1024**3, int(psutil.virtual_memory().total * .75)), cores=4, below_normal=True)
        with (job / f"game-comfy-{phase}.log").open("wb") as log, owned_process(
            [cfg["python"], "-I", "-B", "-u", "-X", "utf8", str(Path(__file__).resolve()), str(task)],
            cwd=cfg["comfy"], env=_environment(stage), stdout=log, stderr=subprocess.STDOUT, **limits,
        ) as owned:
            offset = 0
            while owned.process.poll() is None:
                if cancelled():
                    raise InterruptedError("ComfyUI game generation cancelled.")
                active = stage / "active.log"
                if active.exists():
                    with active.open("r", encoding="ascii") as stream:
                        stream.seek(offset)
                        for line in stream:
                            key = line.strip()
                            if key in graph and int(key) < 9100:
                                progress(f"ComfyUI · {key} · {graph[key]['class_type']}", starts[phase])
                        offset = stream.tell()
                if monotonic() - start > 7200:
                    raise TimeoutError("ComfyUI game phase exceeded two hours: " + phase)
                try:
                    owned.process.wait(timeout=.5)
                except subprocess.TimeoutExpired:
                    pass
        if owned.process.returncode:
            reason = stage / "failure.txt"
            raise RuntimeError(_read(reason) if reason.exists() else f"ComfyUI game phase failed: {phase}")
        active = stage / "active.log"
        executed = [dict(id=key, class_type=graph[key]["class_type"])
                    for key in (_read(active).splitlines() if active.is_file() else []) if key in graph]
        result = dict(phase=phase, seconds=round(monotonic()-start, 3), process_id=owned.process.pid,
                      executed_nodes=executed)
        if phase == "materials":
            from hi3d_lowpoly import inspect_low_result
            files = list((stage / "output").rglob("*.glb"))
            if len(files) != 1:
                raise ValueError("ComfyUI did not export exactly one textured game GLB.")
            validate_glb(files[0])
            if cancelled():
                raise InterruptedError("ComfyUI game generation cancelled.")
            # Validate the final material and indices before the atomic publish.
            result.update(inspect_low_result(files[0], destination[1], destination[2]))
            os.replace(files[0], destination[0])
        return result


def run_game_finishing(full_prompt, *, root, job, work, destination, progress, cancelled, _config=None,
                       model_profile=PROFILE_ID):
    root, job, work, dest = [Path(p).resolve() for p in (root, job, work, destination)]
    if not dest.is_relative_to(job) or dest.suffix.lower() != ".glb" or dest.exists():
        raise ValueError("Choose a new game GLB inside its job folder.")
    cfg = _config or _runtime(root, full=True, cancelled=cancelled, model_profile=model_profile)
    receipts = []
    for phase in ("surface", "prompts", "materials"):
        if cancelled():
            raise InterruptedError("ComfyUI game generation cancelled.")
        graph = build_finish_phase(full_prompt, phase, work, cfg["blender"])
        receipts.append(_run_phase(cfg, graph, phase, job, work, progress, cancelled,
                                    destination=(dest, full_prompt["335"]["inputs"]["target_tris"],
                                                 full_prompt["341"]["inputs"]["bake_normal_detail"])))
    return dict(engine="ComfyUI", comfy_version="0.45.4", phases=receipts,
                actual_triangles=receipts[-1]["actual_triangles"], normal_map_embedded=receipts[-1]["normal_map_embedded"])


def run_profile(image_path, output_path, job_dir, progress=None, *, root=None, workflow_options=None, cancelled=None):
    source, job, dest = [Path(p).resolve() for p in (image_path, job_dir, output_path)]
    root = Path(root or SOURCE).resolve()
    if not source.is_file() or source.suffix.lower() not in (".png", ".jpeg", ".jpg", ".webp"):
        raise ValueError("Choose an isolated character part image.")
    if not dest.is_relative_to(job) or dest.suffix.lower() != ".glb" or dest.exists():
        raise ValueError("Choose a new Character Part GLB inside its job.")
    cancelled = cancelled or (lambda: False)
    progress = progress or (lambda label, percent: None)
    if cancelled():
        raise InterruptedError("Character Part generation cancelled.")
    full = prompt(workflow_options)
    job.mkdir(parents=True, exist_ok=True)
    progress("Checking the ComfyUI character and UltraTex components", 2)
    cfg = _runtime(root, full=True, cancelled=cancelled)
    with TemporaryDirectory(prefix="part-", dir=job, ignore_cleanup_errors=True) as scratch:
        work = Path(scratch)
        graph = build_finish_phase(full, "geometry", work, cfg["blender"], "reference" + source.suffix.lower())
        geometry = _run_phase(cfg, graph, "geometry", job, work, progress, cancelled, source=source)
        # The complete decoded surface may exceed the in-process thumbnail tensor
        # limit. Render the saved Comfy arrays after the sampler releases memory.
        from workflow_previews import save_preview, decoded_surface
        def clay():
            import numpy as np
            directory = work / "hi3d-handoff/geometry"
            vertices, faces = (np.load(directory / (name + ".npy"), mmap_mode="r", allow_pickle=False)[0]
                               for name in ("vertices", "faces"))
            if not len(vertices) or not len(faces) or faces.min() < 0 or faces.max() >= len(vertices):
                raise ValueError("Invalid decoded Comfy geometry checkpoint.")
            return decoded_surface(vertices, faces)
        save_preview(job, SLOTS["decoded"], clay)
        result = run_game_finishing(full, root=root, job=job, work=work, destination=dest,
                                    progress=progress, cancelled=cancelled, _config=cfg)
    result["phases"].insert(0, geometry)
    result.update(profile=PROFILE_ID, source_workflow_sha256=SOURCE_HASH, recipe_sha256=PROMPT_HASH)
    (job / "game-comfy-receipt.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    path = Path(sys.argv[1]).resolve(strict=True)
    try:
        _child(path)
    except Exception as error:
        (path.parent / "failure.txt").write_text(str(error)[:1600], encoding="utf-8")
        raise
