"""Build process-isolated phases of the selected Direct3D and UltraTex graph."""

from copy import deepcopy
from pathlib import Path
from direct3d_candidates import one, refiner, visual_nodes


def node(kind, **inputs):
    return {"class_type": kind, "inputs": inputs}


def upstream(graph, outputs):
    found = {}

    def add(key):
        if key in found:
            return
        entry = graph[key]
        for value in entry["inputs"].values():
            if isinstance(value, list):
                add(value[0])
        found[key] = entry

    for key in outputs:
        add(key)
    return found


def build_phase(profile, full, phase, scratch, model_root, files):
    graph = deepcopy(full)
    scratch = Path(scratch).resolve()
    for role, key in visual_nodes(profile)["inputs"].items():
        graph[key]["inputs"]["image"] = files[role]
    ref = refiner(graph)
    graph[ref]["inputs"].update(model=str(model_root / "direct3d-v3"), offline=True)
    graph[one(graph, "VecShapeModelLoader")]["inputs"]["dinov2"] = str(
        model_root / "hi3d/dinov2-large"
    )
    load = one(graph, "UTXLoadMeshV2")
    uv = one(graph, "UTXUnwrapMeshUVV25")
    gen = one(graph, "UTXGenerateTextureViewsV23")
    prep = one(graph, "UTXPrepareTextureV25")
    bake = one(graph, "UTXFastSurfaceTextureBaker")
    clip = graph[gen]["inputs"]
    paths = {
        name: str(scratch / "hi3d-handoff" / name)
        for name in ("geometry", "uv", "reference", "conditioning")
    }
    if phase == "coarse":
        coarse = one(graph, "VecShapeDecode")
        mask = graph[prep]["inputs"]["mask"]
        graph["910"] = node("StudioHi3DSaveMesh", mesh=[coarse, 0], folder=paths["geometry"])
        graph["911"] = node(
            "StudioHi3DSaveReferences",
            image=graph[prep]["inputs"]["reference"],
            mask=mask,
            folder=paths["reference"],
        )
        graph["912"] = node(
            "StudioDirectCaptureMesh", mesh=[coarse, 0], name="workflow-geometry.png", uv=False
        )
        graph["913"] = node(
            "StudioDirectCaptureImage",
            image=[one(graph, "VecShapeSampler"), 1],
            name="workflow-reference-conditioning.png",
        )
        outputs = ["910", "911", "912", "913"]
    elif phase == "refine":
        graph["910"] = node("StudioHi3DLoadMesh", folder=paths["geometry"])
        graph[ref]["inputs"]["coarse_mesh"] = ["910", 0]
        if profile == "direct3d_multiview":
            graph["911"] = node("StudioHi3DLoadReferences", folder=paths["reference"])
            crop = graph[one(graph, "ImageCropToMask")]["inputs"]
            crop["images"], crop["masks"] = ["911", 0], ["911", 1]
        outputs = [ref]
    elif phase == "uv":
        graph[load]["inputs"]["file_path"] = str(scratch / "refined.glb")
        graph["910"] = node("StudioHi3DSaveMesh", mesh=[uv, 0], folder=paths["uv"])
        graph["10"] = node(
            "StudioDirectCaptureMesh", mesh=graph[uv]["inputs"]["mesh"], name="workflow-game-reduced.png", uv=False
        )
        graph["913"] = node(
            "StudioDirectCaptureMesh", mesh=[uv, 0], name="workflow-uv-checker.png", uv=True
        )
        outputs = ["10", "910", "913"]
    elif phase == "prompts":
        graph["910"] = node(
            "StudioHi3DSaveConditioning",
            positive=clip["positive"],
            negative=clip["negative"],
            folder=paths["conditioning"],
        )
        outputs = ["910"]
    elif phase == "materials":
        graph["910"] = node("StudioHi3DLoadMesh", folder=paths["uv"])
        graph["911"] = node("StudioHi3DLoadReferences", folder=paths["reference"])
        graph["912"] = node("StudioHi3DLoadConditioning", folder=paths["conditioning"])
        # Use the pinned UltraTex RuntimePolicy defaults with a short spill path.
        # The default output/.ultratex_cache prefix can exceed MAX_PATH in Server jobs.
        graph["916"] = node(
            "UTXConfigureRuntime",
            spill_directory=str(scratch / "c"),
            ram_cache_mb=256,
            disk_budget_gb=16.0,
            system_headroom_mb=2048,
            gpu_headroom_mb=768,
            token_chunk=4096,
            activation_factor=12.0,
            atlas_tile=512,
            decode_tile=64,
        )
        graph[prep]["inputs"].update(
            mesh=["910", 0], reference=["911", 0], mask=["911", 1], runtime=["916", 0]
        )
        clip.update(positive=["912", 0], negative=["912", 1])
        graph["10"] = node(
            "StudioDirectCaptureImage",
            image=[prep, 3],
            name="workflow-ultratex-reference-conditioning.png",
        )
        graph["11"] = node(
            "StudioDirectCaptureImage", image=[gen, 2], name="workflow-direct3d-albedo-views.png"
        )
        graph["915"] = node(
            "StudioDirectCaptureImage", image=[bake, 2], name="workflow-base-color.png"
        )
        outputs = ["10", "11", one(graph, "SaveGLB"), "915"]
    else:
        raise ValueError("Unknown Direct3D processing phase.")
    return upstream(graph, outputs)


def register_captures(nodes, job, profile):
    from hi3d_stage_previews import capture_image, capture_mesh
    from direct3d_candidates import preview_slots

    allowed = {slot["file"] for slot in preview_slots(profile)}

    class Image:
        RETURN_TYPES = ()
        OUTPUT_NODE = True
        FUNCTION = "execute"

        @classmethod
        def INPUT_TYPES(cls):
            return {"required": {"image": ("IMAGE",), "name": ("STRING",)}}

        def execute(self, image, name):
            if name in allowed:
                capture_image(job, name, image)
            return ()

    class Mesh:
        RETURN_TYPES = ()
        OUTPUT_NODE = True
        FUNCTION = "execute"

        @classmethod
        def INPUT_TYPES(cls):
            return {"required": {"mesh": ("MESH",), "name": ("STRING",), "uv": ("BOOLEAN",)}}

        def execute(self, mesh, name, uv):
            if name in allowed:
                capture_mesh(job, name, mesh, uv=uv)
            return ()

    nodes.NODE_CLASS_MAPPINGS.update(StudioDirectCaptureImage=Image, StudioDirectCaptureMesh=Mesh)
