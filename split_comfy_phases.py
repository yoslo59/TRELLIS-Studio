"""ComfyUI graph partitions shared by Character Part and the Pixal3D game profile."""
from copy import deepcopy
from pathlib import Path

from hi3d_phases import _node


def _branch(prompt, outputs, replacements=None):
    """Retain the actual upstream dependency closure in topological order."""
    nodes = {}
    substitutions = replacements or {}

    def collect(key):
        if key in nodes:
            return
        node = deepcopy(prompt[key])
        for field, value in node["inputs"].items():
            if isinstance(value, list):
                source = substitutions.get((key, field), value)
                node["inputs"][field] = source
                collect(source[0])
        nodes[key] = node

    for key in outputs:
        collect(key)
    return nodes


def build_finish_phase(full_prompt, phase, work, blender, filename=None):
    full = deepcopy(full_prompt)
    handoff = Path(work).resolve() / "hi3d-handoff"
    low = str(handoff / "low.glb")
    refs = str(handoff / "reference")
    geo = str(handoff / "geometry")
    conditioning = str(handoff / "conditioning")
    if phase == "geometry":
        full["122"]["inputs"]["image"] = filename
        full["9100"] = _node("StudioHi3DSaveMesh", mesh=["92", 0], folder=geo)
        full["9101"] = _node("StudioHi3DSaveReferences", image=["122", 0], mask=["369", 0], folder=refs)
        full["9103"] = _node("StudioGameCaptureImage", image=["312", 0], slot="crop")
        return _branch(full, ("9100", "9101", "9103"))
    if phase == "surface":
        full["324"]["inputs"]["value"] = str(blender)
        full["9100"] = _node("StudioHi3DLoadMesh", folder=geo)
        full["9101"] = _node("StudioHi3DSaveLowGLB", file=["342", 0], path=low)
        full["9102"] = _node("StudioGameCaptureMesh", mesh=["335", 0], slot="reduced")
        full["9103"] = _node("StudioGameCaptureMesh", mesh=["337", 0], slot="uv")
        outputs = ["9101", "9102", "9103"]
        if full["341"]["inputs"]["bake_normal_detail"] and full["341"]["inputs"]["load_output_images"]:
            full["9104"] = _node("StudioGameCaptureImage", image=["341", 2], slot="normal")
            outputs.append("9104")
        return _branch(full, outputs, {("325", "mesh"): ["9100", 0]})
    if phase == "prompts":
        full["9100"] = _node("StudioHi3DSaveConditioning", positive=["357", 0], negative=["376", 0],
                             folder=conditioning)
        return _branch(full, ("9100",))
    if phase != "materials":
        raise ValueError("Unknown Character Part graph phase.")
    full["9100"] = _node("StudioHi3DLoadLowGLB", path=low)
    full["9101"] = _node("StudioHi3DLoadReferences", folder=refs)
    full["9102"] = _node("StudioHi3DLoadConditioning", folder=conditioning)
    full["9103"] = _node("StudioGameCaptureImage", image=["375", 3], slot="aligned")
    full["9104"] = _node("StudioHi3DCaptureViews", views=["358", 0], task="albedo")
    full["9105"] = _node("StudioHi3DCaptureViews", views=["364", 0], task="mr")
    full["9106"] = _node("StudioGameCaptureImage", image=["377", 2], slot="atlas")
    full["9107"] = _node("StudioHi3DCapturePrepared", source=["358", 3])
    replacements = {("383", "input_1"): ["9100", 0], ("375", "reference"): ["9101", 0],
                    ("375", "mask"): ["9101", 1]}
    for key in ("358", "364"):
        replacements[key, "positive"] = ["9102", 0]
        replacements[key, "negative"] = ["9102", 1]
    return _branch(full, ("386", "9103", "9104", "9105", "9106", "9107"), replacements)
