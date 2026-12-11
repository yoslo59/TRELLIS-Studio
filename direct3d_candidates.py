"""Studio graph controls for the pinned PixelArtistry Direct3D V3 recipes."""

from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path

from native_workflow_options import _value

ROOT = Path(__file__).resolve().parent
PROFILES = {
    "direct3d_max_detail": "High Detail · Direct3D V3",
    "direct3d_multiview": "High Detail · Direct3D V3 · Multi-view",
    "direct3d_low_poly": "Low Poly · Direct3D V3",
    "direct3d_low_vram": "High Detail · Direct3D V3 · Low VRAM",
}
MULTIVIEW = "direct3d_multiview"
LOW_POLY = "direct3d_low_poly"
LOW_VRAM = "direct3d_low_vram"
PHASES = ("coarse", "refine", "uv", "prompts", "materials")
PHASE_TITLES = (
    "Coarse geometry",
    "Direct3D refinement",
    "Surface and UVs",
    "Texture prompts",
    "UltraTex",
)
NODE_NAMES = {
    "LoadBackgroundRemovalModel": "BiRefNet · load segmentation model",
    "RemoveBackground": "BiRefNet · isolate reference",
    "ImageCropToMask": "Crop front reference to subject",
    "StudioDirectCropImageAndMask": "Crop front reference and foreground mask",
    "MaskPreview": "Foreground mask",
    "VecShapeModelLoader": "VecShape · load INT8 model",
    "VecShapeSampler": "VecShape · sample coarse shape",
    "VecShapeDecode": "VecShape · decode coarse surface",
    "Direct3DRefineConnectedClean": "Direct3D V3 · refine from clay",
    "Direct3DRefineMultiviewClean": "Direct3D V3 · refine from four views",
    "UTXLoadMeshV2": "UltraTex · load refined surface",
    "UTXUnwrapMeshUVV25": "UltraTex · unwrap UVs",
    "UTXPrepareTextureV25": "UltraTex · align front reference",
    "UnetLoaderGGUF": "FLUX.2 Klein · load texture model",
    "CLIPLoaderGGUF": "Qwen3 · load texture text encoder",
    "VAELoader": "FLUX.2 · load texture VAE",
    "UTXGenerateTextureViewsV23": "UltraTex · generate albedo views",
    "UTXFastSurfaceTextureBaker": "UltraTex · bake base color atlas",
    "SaveGLB": "Export textured GLB",
}
OUTPUT_PREFIXES = {"refined_1536": "refined", "refined_1536_multiview": "refined_multiview"}


@lru_cache(maxsize=1)
def _data():
    graphs = json.loads((ROOT / "comfy_workflows/direct3d-v3.json").read_text(encoding="utf-8"))
    # Hash the canonical data so packaged Git line endings do not affect the recipe.
    encoded = json.dumps(graphs, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
        "ascii"
    )
    if (
        hashlib.sha256(encoded).hexdigest()
        != "41d9a88d4d2bf37f1a616e650c47eadad4a6038d16a56c30bf9203144d63f532"
    ):
        raise ValueError("The installed Direct3D V3 recipes differ from the pinned workflows.")
    return graphs


def recipe(profile):
    if profile not in PROFILES:
        raise ValueError("Unknown Direct3D V3 profile.")
    return deepcopy(_data()["profiles"][profile])


def studio_graph(profile):
    graph = recipe(profile)["prompt"]
    if profile == MULTIVIEW:
        crop = one(graph, "ImageCropToMask")
        graph[crop]["class_type"] = "StudioDirectCropImageAndMask"
        graph[refiner(graph)]["inputs"].update(image=[crop, 2], foreground_mask=[crop, 1])
    elif profile == LOW_POLY:
        final = ids(graph, "DecimateMesh")[-1]
        inputs = graph[final]["inputs"]
        graph[final] = {
            "class_type": "StudioDirectFitBudget",
            "inputs": {"mesh": inputs["mesh"], "target_face_count": inputs["target_face_count"]},
        }
    return graph


def input_roles(profile):
    if profile not in PROFILES:
        raise ValueError("Unknown Direct3D V3 profile.")
    return ("front", "left", "back", "right") if profile == MULTIVIEW else ("front", "clay")


def ids(graph, kind):
    kinds = ("DecimateMesh", "StudioDirectFitBudget") if kind == "DecimateMesh" else (kind,)
    return [key for key, node in graph.items() if node["class_type"] in kinds]


def one(graph, kind):
    (result,) = ids(graph, kind)
    return result


def refiner(graph):
    return next(key for key, n in graph.items() if n["class_type"].startswith("Direct3DRefine"))


def controls(kind, name, default):
    if kind.startswith("Direct3DRefine") and name == "output_prefix":
        default = OUTPUT_PREFIXES.get(default, default)
    label = name.replace("_", " ").replace(".", " · ").capitalize()
    common = dict(name=name, label=label, default=default)
    if kind.startswith("Direct3DRefine"):
        if name == "resolution":
            # The pinned source remains reproducible; Studio's supported graph ends at 1024.
            common["default"] = min(default, 1024)
            return dict(
                **common,
                kind="choice",
                choices=[dict(value=n, label=str(n)) for n in (512, 1024)],
            )
        if name == "max_tokens":
            return dict(**common, kind="integer", min=1000, max=170000, step=1000)
        if name == "guidance":
            return dict(**common, kind="number", min=0, max=20, step=0.25)
        if name == "fdg_high_scale":
            return dict(**common, kind="number", min=0, max=20, step=0.25)
        if name in ("left_weight", "right_weight", "back_weight", "front_weight"):
            return dict(
                **common,
                kind="number",
                min=0.01 if name == "front_weight" else 0,
                max=10,
                step=0.05,
            )
    if kind == "VecShapeSampler":
        if name == "guidance_scale":
            return dict(**common, kind="number", min=0, max=20, step=0.1)
        if name == "steps":
            return dict(**common, kind="integer", min=2, max=200, step=1)
    if kind == "UTXGenerateTextureViewsV23":
        if name == "guidance":
            return dict(**common, kind="number", min=0, max=20, step=0.1)
        if name == "sparse_retention":
            return dict(**common, kind="number", min=0.01, max=1, step=0.01)
        if name == "view_count":
            return dict(
                **common, kind="choice", choices=[dict(value=n, label=str(n)) for n in (6, 10, 12)]
            )
    if name == "steps":
        return dict(**common, kind="integer", min=1, max=100, step=1)
    if name == "seed":
        return dict(
            name=name,
            label=label,
            kind="large_integer",
            default=str(default),
            min="0",
            max=str(2**63 - 1),
        )
    if kind in ("DecimateMesh", "StudioDirectFitBudget") and name == "target_face_count":
        return dict(**common, kind="integer", min=4, max=5000000, step=1)
    if kind == "UTXTextEncode" and name == "text":
        return dict(**common, kind="text")
    if kind == "UTXFastSurfaceTextureBaker" and name == "texture_size":
        return dict(
            **common,
            kind="choice",
            choices=[dict(value=n, label=str(n)) for n in (1024, 2048, 4096)],
        )
    return dict(
        **common,
        kind="choice",
        locked=True,
        choices=[dict(value=default, label=str(default) or "(empty)")],
    )


def _section(kind):
    if kind in (
        "LoadImage",
        "RemoveBackground",
        "LoadBackgroundRemovalModel",
        "ImageCropToMask",
        "StudioDirectCropImageAndMask",
        "MaskPreview",
    ):
        return "Reference", "reference"
    if (
        kind.startswith("VecShape")
        or kind.startswith("Direct3D")
        or kind in ("UTXLoadMeshV2", "DecimateMesh", "StudioDirectFitBudget")
    ):
        return "Geometry", "geometry"
    if kind == "UTXUnwrapMeshUVV25":
        return "UV layout", "geometry"
    if kind == "SaveGLB":
        return "Export", "output"
    return "UltraTex", "texture"


def schema(profile):
    graph = studio_graph(profile)
    depth, stages, links = {}, [], []
    for key, node in graph.items():
        kind, inputs = node["class_type"], node["inputs"]
        fields = []
        incoming = []
        for name, value in inputs.items():
            if isinstance(value, list):
                source = value[0]
                incoming.append(source)
                links.append(
                    [
                        source,
                        key,
                        "image"
                        if name in ("image", "reference", "mask") or "_image" in name
                        else "mesh"
                        if name in ("coarse_mesh", "mesh", "file_path")
                        else "condition",
                    ]
                )
            else:
                fields.append(controls(kind, name, value))
        depth[key] = max((depth[v] + 1 for v in incoming), default=0)
        section, stage_type = _section(kind)
        title = NODE_NAMES.get(kind, kind)
        if kind == "LoadImage":
            title = inputs["image"].capitalize() + " reference"
        if kind == "RemoveBackground":
            role = graph[inputs["image"][0]]["inputs"]["image"]
            title = f"BiRefNet · isolate {role} reference"
        if kind == "UTXTextEncode":
            generate = graph[one(graph, "UTXGenerateTextureViewsV23")]["inputs"]
            polarity = "positive" if generate["positive"][0] == key else "negative"
            title = f"UltraTex · encode {polarity} prompt"
        if kind in ("DecimateMesh", "StudioDirectFitBudget"):
            title = f"Decimate to {inputs['target_face_count']:,} triangles"
            if kind == "StudioDirectFitBudget":
                title += " · PyMeshLab"
        stages.append(dict(id=key, title=title, phase=section, type=stage_type, fields=fields))
    columns = [
        [key for key in depth if depth[key] == level] for level in range(max(depth.values()) + 1)
    ]
    return dict(stages=stages, topology=dict(columns=columns, stages={}, links=links))


def settings(profile, overrides=None, *, saved=None):
    stages = schema(profile)["stages"]
    known = {stage["id"] for stage in stages}
    old_placement = {}
    if profile == LOW_POLY:
        archived = recipe(profile)["prompt"]
        final = ids(archived, "DecimateMesh")[-1]
        old_placement[final] = {
            field: value for field, value in archived[final]["inputs"].items()
            if field.startswith("placement_mode")
        }
    for values in (saved, overrides):
        if values is not None and (not isinstance(values, dict) or values.keys() - known):
            raise ValueError("Unknown Direct3D workflow stage.")
    result = {}
    for stage in stages:
        key = stage["id"]
        fields = stage["fields"]
        names = {f["name"] for f in fields}
        values = {}
        for obj in (saved, overrides):
            given = (obj or {}).get(key, {})
            if key in old_placement and isinstance(given, dict):
                # Previously saved profiles contain the original operator's fixed placement controls.
                locked = old_placement[key]
                given = {k: v for k, v in given.items() if k not in locked or v != locked[k]}
            if not isinstance(given, dict) or given.keys() - names:
                raise ValueError("Unknown option in " + stage["title"] + ".")
            values.update(given)
        prefix = values.get("output_prefix")
        if isinstance(prefix, str):
            values["output_prefix"] = OUTPUT_PREFIXES.get(prefix, prefix)
        result[key] = {f["name"]: _value(f, values.get(f["name"], f["default"])) for f in fields}
    if profile == LOW_POLY:
        limits = [
            result[stage["id"]]["target_face_count"]
            for stage in stages
            if stage["title"].startswith("Decimate to")
        ]
        if limits[1] > limits[0]:
            raise ValueError("The final triangle target must fit the first reduction.")
    return result


def prompt(profile, values=None):
    graph = studio_graph(profile)
    for key, fields in settings(profile, values).items():
        graph[key]["inputs"].update(
            {name: int(value) if name == "seed" else value for name, value in fields.items()}
        )
    return graph


def summary(profile, values=None):
    graph = prompt(profile, values)
    shape = graph[refiner(graph)]["inputs"]
    return dict(
        resolution=shape["resolution"],
        triangles=graph[ids(graph, "DecimateMesh")[-1]]["inputs"]["target_face_count"],
        seed=shape["seed"],
        texture_method="ultratex",
        texture_size=graph[one(graph, "UTXFastSurfaceTextureBaker")]["inputs"]["texture_size"],
        remove_bg=True,
        multiview_texture_refinement=False,
        fixed_recipe=False,
    )


def candidate_profiles():
    results = []
    for profile, title in PROFILES.items():
        graph = schema(profile)
        description = {
            "direct3d_max_detail": "VecShape and clay-guided single-stage refinement, with 16 steps and FDG 9.",
            MULTIVIEW: "VecShape from the front reference and a Direct3D cascade conditioned on four labeled views.",
            LOW_POLY: "VecShape and clay-guided cascade refinement, followed by two reductions to 500,000 and 20,000 triangles.",
            LOW_VRAM: "VecShape builds the coarse mesh from the front view. An aligned clay image guides the two refinement stages.",
        }[
            profile
        ] + " UltraTex uses the front color reference to generate ten albedo views and a 2K atlas."
        values = summary(profile)
        results.append(
            dict(
                id=profile,
                name=title,
                builtin=True,
                experimental=True,
                description=description,
                direct3d_inputs=list(input_roles(profile)),
                settings=dict(
                    preset=profile, advanced={}, workflow_options=settings(profile), **values
                ),
                workflow=dict(
                    label=title,
                    resolution=values["resolution"],
                    target_faces=values["triangles"],
                    texture_size=values["texture_size"],
                    advanced=graph["stages"],
                    topology=graph["topology"],
                    visual_nodes=visual_nodes(profile),
                    custom_profiles=True,
                    fixed_recipe=False,
                    experimental=True,
                    recipe_note=description,
                ),
            )
        )
    return results


def preview_slots(profile):
    graph = recipe(profile)["prompt"]
    names = [
        (
            one(graph, "VecShapeSampler"),
            "workflow-reference-conditioning.png",
            "VecShape reference",
        ),
        (one(graph, "VecShapeDecode"), "workflow-geometry.png", "Coarse surface"),
        (refiner(graph), "workflow-refined-surface.png", "Direct3D refined surface"),
        (ids(graph, "DecimateMesh")[-1], "workflow-game-reduced.png", "Reduced surface"),
        (one(graph, "UTXUnwrapMeshUVV25"), "workflow-uv-checker.png", "UV checker"),
        (
            one(graph, "UTXPrepareTextureV25"),
            "workflow-ultratex-reference-conditioning.png",
            "Aligned color reference",
        ),
        (
            one(graph, "UTXGenerateTextureViewsV23"),
            "workflow-direct3d-albedo-views.png",
            "Generated albedo views · contact sheet",
        ),
        (
            one(graph, "UTXFastSurfaceTextureBaker"),
            "workflow-base-color.png",
            "Baked base color atlas",
        ),
    ]
    return [dict(stage=key, file=name, label=label, group=label) for key, name, label in names]


def available_previews(job, profile_id):
    return [
        slot
        for slot in preview_slots(profile_id)
        if (path := Path(job) / slot["file"]).is_file() and not path.is_symlink()
    ]


def visual_nodes(profile):
    graph = recipe(profile)["prompt"]
    return dict(
        inputs={
            node["inputs"]["image"]: key
            for key, node in graph.items()
            if node["class_type"] == "LoadImage"
        },
        output=one(graph, "SaveGLB"),
        previews=[slot["stage"] for slot in preview_slots(profile)],
        budget={
            "resolution": refiner(graph),
            "triangles": ids(graph, "DecimateMesh")[-1],
            "texture_size": one(graph, "UTXFastSurfaceTextureBaker"),
        },
    )
