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
        if profile == "direct3d_multiview":
            # VecShape consumes only the original RGB crop in this process.
            graph[one(graph, "StudioDirectCropImageAndMask")]["class_type"] = "ImageCropToMask"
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
            crop = graph[one(graph, "StudioDirectCropImageAndMask")]["inputs"]
            crop["images"], crop["masks"] = ["911", 0], ["911", 1]
            views = graph[ref]["inputs"]
            for index, role in enumerate(("left", "back", "right"), start=912):
                key = str(index)
                graph[key] = node(
                    "StudioDirectViewMask",
                    image=views[role + "_image"],
                    mask=views[role + "_mask"],
                    role=role,
                )
                views[role + "_mask"] = [key, 0]
        outputs = [ref]
    elif phase == "uv":
        graph[load]["inputs"]["file_path"] = str(scratch / "refined.glb")
        if profile == "direct3d_low_poly":
            reduced = graph[uv]["inputs"]["mesh"]
            budget = graph[reduced[0]]["inputs"]["target_face_count"]
            graph["917"] = node("StudioDirectFitBudget", mesh=reduced, target=budget)
            graph[uv]["inputs"]["mesh"] = ["917", 0]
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


class ViewMask:
    RETURN_TYPES = ("MASK",)
    FUNCTION = "execute"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("IMAGE",), "mask": ("MASK",), "role": ("STRING",)}}

    def execute(self, image, mask, role):
        import torch

        if mask.shape != image.shape[:3]:
            raise ValueError(f"{role.capitalize()} foreground mask and image dimensions differ.")
        dark, light = torch.aminmax(mask)
        if not (0 <= float(dark) < 0.5 <= float(light) <= 1):
            raise ValueError(f"The {role} view needs a visible subject and a clear background.")
        return (mask,)


class FitBudget:
    RETURN_TYPES = ("MESH",)
    FUNCTION = "execute"

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"mesh": ("MESH",), "target": ("INT",)}}

    def execute(self, mesh, target):
        from direct3d_budget import fit_mesh_budget

        return (fit_mesh_budget(mesh, target),)


class CropImageAndMask:
    RETURN_TYPES = ("IMAGE", "MASK", "IMAGE")
    FUNCTION = "execute"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE",),
                "masks": ("MASK",),
                "width": ("INT",),
                "height": ("INT",),
                "pad_factor": ("FLOAT",),
                "grow_mask": ("INT",),
                "background": ("STRING",),
            }
        }

    def execute(self, images, masks, width, height, pad_factor, grow_mask, background):
        from comfy_extras.nodes_images import ImageCropToMask

        crop = ImageCropToMask.execute
        args = (masks, width, height, pad_factor, grow_mask)
        rgb = crop(images, *args, background)[0]
        # A white source over black reproduces the segmented, padded and resized alpha,
        # including its soft boundary, with the exact transform used for the RGB pixels.
        white = images.new_ones((1, 1, 1, 1)).expand(*images.shape[:3], 3)
        alpha = crop(white, *args, "#000000")[0][..., 0].contiguous()
        ViewMask().execute(rgb, alpha, "front")
        # VecShape uses the upstream composited crop. The refiner's RGBA reader
        # composites straight RGB over gray; remove the crop background exactly once.
        color = background.lstrip("#")
        bg = rgb.new_tensor([int(color[i:i + 2], 16) / 255 for i in (0, 2, 4)])
        opacity = alpha.unsqueeze(-1)
        straight = ((rgb - bg * (1 - opacity)) / opacity.clamp_min(1 / 255)).clamp(0, 1)
        return rgb, alpha, straight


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

    nodes.NODE_CLASS_MAPPINGS.update(
        StudioDirectCaptureImage=Image,
        StudioDirectCaptureMesh=Mesh,
        StudioDirectViewMask=ViewMask,
        StudioDirectCropImageAndMask=CropImageAndMask,
        StudioDirectFitBudget=FitBudget,
    )
