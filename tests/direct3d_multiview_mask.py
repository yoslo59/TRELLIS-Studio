"""CPU integration test for an installed Direct3D component.

Run with runtime/direct3d-v3/venv/Scripts/python.exe -B tests/direct3d_multiview_mask.py.
Set TRELLIS_DIRECT3D_RUNTIME to the component directory for an external installation.
tests/direct3d_profiles.py also verifies the four mask connections without the runtime.
"""
import ast
from contextlib import nullcontext
import importlib.util
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path(os.environ.get("TRELLIS_DIRECT3D_RUNTIME", ROOT / "runtime/direct3d-v3"))
OPERATORS = RUNTIME / "nodes/ComfyUI-Direct3D-V3"
sys.path.insert(0, str(ROOT))


def image_preparation_blocks():
    # The pinned worker owns these two branches inside its GPU-only entry point.
    # Run the actual blocks with a sentinel replacing its internal segmenter.
    tree = ast.parse((OPERATORS / "worker.py").read_bytes())
    run = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_run")
    blocks = {}
    for node in ast.walk(run):
        if not isinstance(node, ast.With):
            continue
        call = node.items[0].context_expr
        if isinstance(call, ast.Call) and getattr(call.func, "id", None) == "phase":
            name = call.args[0]
            if isinstance(name, ast.Constant) and name.value in ("prepare_image", "prepare_views"):
                blocks[name.value] = compile(ast.Module([node], []), str(OPERATORS / "worker.py"), "exec")
    return blocks["prepare_image"], blocks["prepare_views"]


@unittest.skipUnless((OPERATORS / "worker.py").is_file() and
                     Path(sys.executable).resolve() == (RUNTIME / "venv/Scripts/python.exe").resolve(),
                     "Use the installed Direct3D component interpreter for the CPU mask test.")
class Direct3DMultiviewMask(unittest.TestCase):
    def test_front_crop_and_each_original_side_reach_the_worker_without_resegmentation(self):
        import numpy as np
        from PIL import Image
        from direct3d_phases import CropImageAndMask, ViewMask

        with patch.dict(os.environ, CUDA_VISIBLE_DEVICES="-1", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1"), \
                patch.object(sys, "path", [str(RUNTIME / "ComfyUI"), *sys.path]), \
                patch.object(sys, "argv", [sys.argv[0], "--cpu"]):
            import torch
            import comfy.options
            comfy.options.enable_args_parsing()
            from comfy_extras.nodes_images import ImageCropToMask
            spec = importlib.util.spec_from_file_location("pinned_direct3d_nodes", OPERATORS / "nodes.py")
            writer = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(writer)

            # Off-centre L, soft edge and a black opaque patch inside the subject.
            mask = torch.zeros(1, 89, 173)
            mask[:, 10:69, :15] = mask[:, 57:70, :42] = 1
            mask[:, 10:69, 15:17] = mask[:, 55:57, 15:42] = .5
            image = torch.ones(1, 89, 173, 3)
            image[..., 1], image[..., 2] = .5, .25
            image[:, 28:47, 3:9] = 0
            args = (mask, 1024, 1024, 1.1, 0, "#000000")
            composite, alpha, straight = CropImageAndMask().execute(image, *args)
            expected = ImageCropToMask.execute(torch.ones_like(image), *args)[0][..., 0]
            torch.testing.assert_close(alpha, expected)
            self.assertTrue(((composite.amax(dim=-1) == 0) & (alpha > .99)).any())
            soft = (alpha > .46) & (alpha < .54)
            self.assertTrue(soft.any())
            self.assertLess(float((straight * alpha[..., None] - composite).abs().mean()), .001)

            with TemporaryDirectory() as work:
                root = Path(work)
                views, expected_alphas = [], []
                for index, role in enumerate(("front", "left", "back", "right")):
                    rgb, fg = (straight, alpha) if role == "front" else (image, torch.roll(mask, 27 * index, 2))
                    path = root / (role + ".png")
                    checked, = ViewMask().execute(rgb, fg, role)
                    self.assertTrue(writer._write_image(rgb, path, checked))
                    expected_alphas.append(np.rint(fg[0].numpy() * 255).astype(np.uint8))
                    if role != "front":
                        views.append(dict(name=role, image=str(path), alpha=True, azimuth=90 * index, elevation=0, weight=1))
                config = dict(image=str(root / "front.png"), offline=True, use_alpha=True)
                pipe = Mock()
                pipe.remove_background.side_effect = AssertionError("Unexpected internal segmentation")
                env = dict(config=config, pipe=pipe, Image=Image, Path=Path, phase=lambda *_: nullcontext(),
                           emit=lambda *_: None, prepare_image=lambda im: np.asarray(im.getchannel("A")),
                           view_specs=views, view_pixels=[], torch=torch)
                front, sides = image_preparation_blocks()
                exec(front, env)
                exec(sides, env)
                pipe.remove_background.assert_not_called()
                for actual, expected in zip([env["pixels"], *env["view_pixels"]], expected_alphas, strict=True):
                    np.testing.assert_array_equal(actual, expected)
                writer._write_image(composite, root / "rgb.png")
                config["image"] = str(root / "rgb.png")
                with self.assertRaisesRegex(AssertionError, "Unexpected internal segmentation"):
                    exec(front, env)
                pipe.remove_background.assert_called_once()


if __name__ == "__main__":
    unittest.main()
