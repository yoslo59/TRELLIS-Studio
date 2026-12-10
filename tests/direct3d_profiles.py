import copy, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import direct3d_candidates as d
from direct3d_phases import build_phase
from direct3d_runtime import _images, inspect_output, run_profile, runtime_status
from direct3d_setup import shared_assets


class Direct3DContracts(unittest.TestCase):
    def test_worker_staging_destination_is_inside_the_job(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as test:
            root=Path(test)
            job=root/'job'
            staging=job/'.workflow-result-example'
            staging.mkdir(parents=True)
            image=job/'front.png'
            image.touch()
            with patch('direct3d_runtime.check',return_value=root),patch('direct3d_runtime._launch',return_value={}) as launch:
                report=run_profile('direct3d_max_detail',image,staging/'native.glb',job,
                                   inputs={'clay':image},root=root,validate_only=True)
                self.assertEqual(launch.call_count,len(d.PHASES))
                self.assertTrue(report['validated_only'])
                with self.assertRaises(ValueError):
                    run_profile('direct3d_max_detail',image,root/'outside.glb',job,
                                inputs={'clay':image},root=root,validate_only=True)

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
                    (1536, 16, 150000, 42),
                )
                self.assertEqual(
                    ref["stage_mode"],
                    "single_stage" if profile == "direct3d_max_detail" else "cascade",
                )
                if profile == "direct3d_max_detail":
                    self.assertEqual((ref["guidance_mode"], ref["fdg_high_scale"]), ("fdg", 9))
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
        self.assertEqual(d.settings(d.MULTIVIEW)[ref]["resolution"], 1536)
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
                    if phase == "materials":
                        self.assertNotIn("CLIPLoaderGGUF", [n["class_type"] for n in part.values()])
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
