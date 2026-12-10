import copy, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import direct3d_candidates as d
from direct3d_phases import build_phase
from direct3d_runtime import _images, inspect_output, run_profile, runtime_status
from direct3d_setup import shared_assets


class Direct3DContracts(unittest.TestCase):
    def test_refiner_memory_policy_preserves_authored_controls(self):
        from direct3d_runtime import refiner_memory_policy

        graph = d.prompt(d.MULTIVIEW)
        reference = copy.deepcopy(graph)
        gib = 1024**3
        self.assertEqual(refiner_memory_policy(graph, 12 * gib), "request_block_streaming")
        for size in (8, 9, 16, 24):
            self.assertEqual(refiner_memory_policy(graph, size * gib), "upstream_auto")
        self.assertEqual(graph, reference)
        graph[d.refiner(graph)]["inputs"]["max_tokens"] = 75000
        self.assertEqual(refiner_memory_policy(graph, 12 * gib), "upstream_auto")

    def test_refiner_counters_survive_tqdm_and_duplicate_events(self):
        from direct3d_runtime import RefinerSteps

        steps = RefinerSteps()
        self.assertIsNone(steps.read(b"[Direct3D-V3] INFO Stages=[512, 1024], max_tokens=75000"))
        self.assertEqual(steps.read(b"[Direct3D-V3] PROGRESS 512 1 16"), (1, 32))
        self.assertEqual(steps.read(b"[Direct3D-V3] Diffusion sampling .. 1/16 [00:30]PROGRESS 512 2 16"), (2, 32))
        self.assertIsNone(steps.read(b"[Direct3D-V3] PROGRESS 512 2 16"))
        self.assertEqual(steps.read(b"[Direct3D-V3] PROGRESS 1024 1 16"), (17, 32))
        self.assertIsNone(steps.read(b"[Direct3D-V3] PROGRESS 1536 2 16"))

    def test_only_native_node_step_counts_are_forwarded(self):
        from direct3d_runtime import progress_record
        from generation_timings import _stage_name

        graph = {"407": {}}
        self.assertEqual(progress_record("executing", {"node": "407"}, graph), b"407\n")
        step = {"node": "407", "value": 4, "max": 16}
        self.assertEqual(progress_record("progress", step, graph), b"407 4 16\n")
        self.assertIsNone(progress_record("progress", {**step, "value": 17}, graph))
        self.assertIsNone(progress_record("progress", {**step, "node": "other"}, graph))
        self.assertEqual(_stage_name("Refine (4/16)"), "Refine")

    def test_worker_staging_destination_is_inside_the_job(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as test:
            root = Path(test)
            job = root / "job"
            staging = job / ".workflow-result-example"
            staging.mkdir(parents=True)
            image = job / "front.png"
            image.touch()
            with (
                patch("direct3d_runtime.check", return_value=root),
                patch("direct3d_runtime._launch", return_value={}) as launch,
            ):
                report = run_profile(
                    "direct3d_max_detail",
                    image,
                    staging / "native.glb",
                    job,
                    inputs={"clay": image},
                    root=root,
                    validate_only=True,
                )
                self.assertEqual(launch.call_count, len(d.PHASES))
                self.assertTrue(report["validated_only"])
                with self.assertRaises(ValueError):
                    run_profile(
                        "direct3d_max_detail",
                        image,
                        root / "outside.glb",
                        job,
                        inputs={"clay": image},
                        root=root,
                        validate_only=True,
                    )

    def test_texture_must_be_used_and_match_the_requested_atlas(self):
        import json
        import struct
        from io import BytesIO
        from PIL import Image

        png = BytesIO()
        Image.new("RGB", (16, 16)).save(png, format="PNG")
        binary = png.getvalue()
        material = {"pbrMetallicRoughness": {"baseColorTexture": {"index": 0}}}
        primitive = {"attributes": {"TEXCOORD_0": 1}, "indices": 0, "material": 0}
        document = {
            "meshes": [{"primitives": [primitive]}],
            "materials": [material, {}],
            "accessors": [{"count": 3}],
            "textures": [{"source": 0}],
            "images": [{"bufferView": 0}],
            "bufferViews": [{"buffer": 0, "byteLength": len(binary)}],
            "buffers": [{"byteLength": len(binary)}],
        }
        with tempfile.TemporaryDirectory() as test:
            path = Path(test) / "model.glb"

            def save():
                body = json.dumps(document).encode()
                body += b" " * (-len(body) % 4)
                padded = binary + b"\0" * (-len(binary) % 4)
                path.write_bytes(
                    struct.pack(
                        "<4sIIII", b"glTF", 2, 28 + len(body) + len(padded), len(body), 0x4E4F534A
                    )
                    + body
                    + struct.pack("<II", len(padded), 0x004E4942)
                    + padded
                )

            save()
            self.assertEqual(inspect_output(path, 16)["output_triangles"], 1)
            with self.assertRaises(ValueError):
                inspect_output(path, 32)
            primitive["material"] = 1
            save()
            with self.assertRaises(ValueError):
                inspect_output(path, 16)

    def test_upstream_defaults_and_active_texture_links(self):
        for profile in d.PROFILES:
            with self.subTest(profile=profile):
                graph = d.prompt(profile)
                ref = graph[d.refiner(graph)]["inputs"]
                self.assertEqual(
                    (ref["resolution"], ref["steps"], ref["max_tokens"], ref["seed"]),
                    (1024, 16, 75000 if profile == d.LOW_VRAM else 150000, 42),
                )
                self.assertEqual(
                    ref["stage_mode"],
                    "single_stage" if profile == "direct3d_max_detail" else "cascade",
                )
                if profile == "direct3d_max_detail":
                    self.assertEqual((ref["guidance_mode"], ref["fdg_high_scale"]), ("fdg", 9))
                if profile == d.LOW_VRAM:
                    source = d.recipe(profile)
                    self.assertEqual(source["file"], "PixelArtistry_Direct3D_05_Low_VRAM.json")
                    self.assertEqual(source["sha256"], "a41c513f4a238d14d073cecbea17c8b9e16a6f259298bc0e1204509445ee5f84")
                    self.assertEqual(source["prompt"][d.refiner(graph)]["inputs"]["resolution"], 1536)
                    self.assertEqual((ref["guidance_mode"], ref["guidance"], ref["token_fit"]), ("cfg", 4, "shrink_to_fit"))
                    self.assertEqual(ref["coarse_mesh"], [d.one(graph, "VecShapeDecode"), 0])
                    self.assertEqual(len(d.preview_slots(profile)), 8)
                    with self.assertRaises(ValueError):
                        d.settings(profile, {d.refiner(graph): {"resolution": 1536}})
                reductions = [
                    graph[k]["inputs"]["target_face_count"] for k in d.ids(graph, "DecimateMesh")
                ]
                self.assertEqual(reductions, [500000, 20000] if profile == d.LOW_POLY else [500000])
                self.assertEqual(
                    graph[d.one(graph, "UTXUnwrapMeshUVV25")]["inputs"]["atlas_size"], 4096
                )
                views = d.one(graph, "UTXGenerateTextureViewsV23")
                texture = graph[views]["inputs"]
                self.assertEqual(
                    (
                        texture["task"],
                        texture["view_count"],
                        texture["view_resolution"],
                        texture["steps"],
                    ),
                    ("albedo", 10, 1024, 25),
                )
                bake = graph[d.one(graph, "UTXFastSurfaceTextureBaker")]["inputs"]
                self.assertEqual(
                    (bake["texture_size"], bake["albedo_views"], bake["albedo_setup"]),
                    (2048, [views, 0], [views, 3]),
                )
                self.assertEqual(
                    set(d.visual_nodes(profile)["inputs"]), set(d.input_roles(profile))
                )

    def test_roles_scope_and_edits(self):
        graph = d.prompt(d.MULTIVIEW)
        ref = d.refiner(graph)
        sockets = graph[ref]["inputs"]
        mapping = d.visual_nodes(d.MULTIVIEW)["inputs"]
        crop = d.one(graph, "StudioDirectCropImageAndMask")
        self.assertEqual(sockets["foreground_mask"], [crop, 1])
        self.assertEqual(sockets["image"], [crop, 2])
        self.assertNotIn("foreground_mask", d.recipe(d.MULTIVIEW)["prompt"][ref]["inputs"])
        for view in ("left", "back", "right"):
            self.assertEqual(sockets[view + "_image"], [mapping[view], 0])
            self.assertIn(view + "_mask", sockets)
        self.assertEqual(
            d.summary(d.MULTIVIEW, {ref: {"resolution": 1024, "max_tokens": 120000}})["resolution"],
            1024,
        )
        for obj in ({ref: {"model": "bad"}}, {ref: {"max_tokens": 170001}}, {"wrong": {}}):
            with self.assertRaises(ValueError):
                d.settings(d.MULTIVIEW, obj)
        self.assertEqual(d.settings(d.MULTIVIEW)[ref]["resolution"], 1024)
        self.assertEqual(d.recipe(d.MULTIVIEW)["prompt"][ref]["inputs"]["resolution"], 1536)
        archived = d.recipe(d.MULTIVIEW)["prompt"][ref]["inputs"]["output_prefix"]
        self.assertEqual(archived, "refined_1536_multiview")
        restored = d.settings(d.MULTIVIEW, saved={ref: {"output_prefix": archived}})
        self.assertEqual(restored[ref]["output_prefix"], "refined_multiview")
        low = d.prompt(d.LOW_POLY)
        self.assertEqual(low[d.refiner(low)]["inputs"]["output_prefix"], "refined")
        with self.assertRaises(ValueError):
            d.settings(d.MULTIVIEW, {ref: {"resolution": 1536}})
        with self.assertRaises(ValueError):
            _images("example.png", {"clay": "bad"}, d.MULTIVIEW)

    def test_every_phase_is_closed_and_immutable(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            for profile in d.PROFILES:
                graph = d.prompt(profile)
                expected = copy.deepcopy(graph)
                bindings = {k: k + ".png" for k in d.input_roles(profile)}
                for phase in d.PHASES:
                    part = build_phase(profile, graph, phase, path, path / "models", bindings)
                    for key, node in part.items():
                        for value in node["inputs"].values():
                            if isinstance(value, list):
                                self.assertIn(value[0], part)
                    if phase == "refine":
                        ref = part[d.refiner(graph)]["inputs"]
                        self.assertTrue(ref["offline"])
                        self.assertEqual(ref["model"], str(path / "models/direct3d-v3"))
                        if profile == d.MULTIVIEW:
                            crop = part[d.one(part, "StudioDirectCropImageAndMask")]["inputs"]
                            self.assertEqual((crop["images"], crop["masks"]), (["911", 0], ["911", 1]))
                            for role in ("back", "left", "right"):
                                checked = part[ref[role + "_mask"][0]]
                                source = graph[d.refiner(graph)]["inputs"]
                                self.assertEqual(checked["inputs"], {"role": role, "image": source[role + "_image"],
                                                                     "mask": source[role + "_mask"]})
                    if phase == "materials":
                        self.assertNotIn("CLIPLoaderGGUF", [n["class_type"] for n in part.values()])
                    if phase == "uv":
                        reduced = next(n for n in part.values()
                                       if n["inputs"].get("name") == "workflow-game-reduced.png")
                        native_reduction = d.ids(graph, "DecimateMesh")[-1]
                        actual_mesh = reduced["inputs"]["mesh"]
                        self.assertEqual(part[d.one(graph, "UTXUnwrapMeshUVV25")]["inputs"]["mesh"], actual_mesh)
                        if profile == d.LOW_POLY:
                            guard = part[actual_mesh[0]]
                            self.assertEqual(guard["class_type"], "StudioDirectFitBudget")
                            first = d.ids(graph, "DecimateMesh")[0]
                            self.assertEqual(guard["inputs"], {"mesh": [first, 0], "target_face_count": 20000})
                            self.assertEqual(part[first]["class_type"], "DecimateMesh")
                            old = d.recipe(profile)["prompt"][actual_mesh[0]]["inputs"]
                            old_fixed = {k: v for k, v in old.items() if k.startswith("placement_mode")}
                            self.assertEqual(d.settings(profile, {actual_mesh[0]: old_fixed}), d.settings(profile))
                        else:
                            self.assertEqual(actual_mesh, [native_reduction, 0])
                self.assertEqual(graph, expected)

    def test_only_real_previews_and_no_install_on_status(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            self.assertFalse(runtime_status(d.MULTIVIEW, root=path)["available"])
            self.assertFalse(tuple(path.iterdir()))
            self.assertEqual(d.available_previews(path, d.LOW_POLY), [])
            slot = d.preview_slots(d.LOW_POLY)[0]
            (path / slot["file"]).touch()
            self.assertEqual(d.available_previews(path, d.LOW_POLY), [slot])
            files = list(shared_assets(path))
            self.assertTrue(all("url" in entry and "sha256" in entry for _, entry in files))
            self.assertEqual(sum(f.name == "Qwen3-8B-Q6_K.gguf" for f, e in files), 1)


if __name__ == "__main__":
    unittest.main()
