# Direct3D V3 profiles

Studio runs the Windows Direct3D refiner with a VecShape coarse mesh and finishes the result with UltraTex. The four profiles use the default VecShape branch selected in the source graphs. The generator reads the original front color image for VecShape and for UltraTex. Studio records each additional input by its role.

| Studio profile | Refinement inputs | Geometry and output |
| --- | --- | --- |
| Direct3D V3 · Max Detail | Front color and separately supplied, aligned clay image | Single stage at 1024, 16 steps, FDG scale 9. The texture mesh targets 500,000 triangles before unwrapping. |
| Direct3D V3 · Multiview | Front, subject’s left, back and subject’s right | Cascade through 512 and 1024 with 16 steps per stage and four-view facing weights. VecShape uses the front view. The extra three views condition the refiner. The texture mesh targets 500,000 triangles. |
| Direct3D V3 · Low Poly | Front color and separately supplied, aligned clay image | Cascade to 1024, reduction to 500,000 and then 20,000 triangles before UVs and texturing. This recipe produces static geometry. |
| Direct3D V3 · Low VRAM | Front color and separately supplied, aligned clay image | Cascade to 1024, 16 steps, CFG 4 and a 75,000-token budget with shrink-to-fit. The texture mesh targets 500,000 triangles. |

The pinned source graphs request 1536 for refinement. Studio caps refinement at 1024. Max Detail, Multiview and Low Poly retain the authored 150,000-token budget. Low VRAM halves that budget for smaller GPUs. Shrink-to-fit can reduce fine geometry when a subject exceeds the token budget. All four prepare UVs at 4096 and use UltraTex to generate ten 1024-pixel albedo views in 25 steps for a 2048 base-color atlas. The graph exposes editable controls for sampling, target triangles, text prompts, output atlas and refinement resolution.

A clay input is a neutral render of the same subject in the same position, orientation and framing as the color input. A multiview input set depicts one object under consistent framing. The displayed left and right correspond to the subject. [PixelArtistry’s workflow descriptions and comparisons](https://github.com/pixelartistry/PixelArtistry-Direct3D-V3/tree/d67fb1b7c4e59c46968ae32d13131fe2d48662e8)

## Graphs and previews

Studio derives these graphs from the connected operators that produce the textured GLB. The stored recipes preserve operator IDs, material settings and the selected side of each lazy switch. Each job binds only its uploaded images and managed local resources. On the active path, the raw VecShape mesh enters the refiner directly. The inactive TRELLIS.2, WTiVo and alternate coarse-model branches in the editable upstream canvas need their own operator and resource qualification before they could become Studio choices.

Geometry generation, Direct3D refinement, mesh reduction and UVs, text prompt encoding and material generation run as five isolated processes. The refiner may create its own child worker. Cancellation and the Windows memory limit cover the owned process tree. Intermediate arrays remain private to the job. The resulting GLB must contain a base-color texture before Studio publishes it. The graph can display the actual VecShape reference and mesh, the refined surface, the UV checker, the aligned color reference, the generated albedo contact sheet and the baked atlas when each becomes available.

Workflow 05's canvas contains 78 nodes. Its selected switches connect the VecShape decoder directly to the refiner and use the segmented front mask for UltraTex. Studio adapts the 21 operators on the path to the textured GLB. The saved source recipe records the original file's SHA-256 and the active switch ports. [Pinned Low VRAM workflow](https://github.com/pixelartistry/PixelArtistry-Direct3D-V3/blob/d67fb1b7c4e59c46968ae32d13131fe2d48662e8/workflows/PixelArtistry_Direct3D_05_Low_VRAM.json)

The source author ran workflow 05 in 574 seconds on a small character with TRELLIS.2, WTiVo and a cascade through 1536. A second process limited the free memory of a 16 GB RTX 5080 to about 8 GB. The reported stage peak was 7.2 GB. Studio uses the saved VecShape branch, which the author listed as untested for 05. Local Studio qualification uses a physical 12 GB RTX 4070 Ti. Physical 8 GB cards still require testing with Studio. [Upstream measurements and tested branches](https://github.com/pixelartistry/PixelArtistry-Direct3D-V3/blob/d67fb1b7c4e59c46968ae32d13131fe2d48662e8/README.md#how-much-vram)

The source pack includes three additional recipes. Default 01 uses a 16-step cascade and allows a separate clay image. Your Mesh 06 takes a pre-existing mesh and ends after refinement. Clay Image 07 uses Qwen Image 2.1 to produce a separate clay reference. Studio accepts a supplied clay render directly. The author tested workflow 01 with VecShape and lists the current 02–04 graphs as awaiting end-to-end testing upstream. [Upstream results and qualification scope](https://github.com/pixelartistry/PixelArtistry-Direct3D-V3/blob/d67fb1b7c4e59c46968ae32d13131fe2d48662e8/README.md)

## Installation and terms

Windows Setup can provision the optional Direct3D V3 component. The matching command for a source installation using Studio's managed tools is:

```powershell
python -I -B installer/install_direct3d.py --root . --accept-model-terms
python -I -B installer/install_direct3d.py --root . --verify-only
```

Review the model agreements before installing. The approved DINOv3 ViT-H+ snapshot belongs in `models/direct3d-v3/image_encoder`. The three public INT8 transformers share the parent `models/direct3d-v3` directory. The source VecShape weights are downloaded under `models/direct3d-vecshape-source` and converted on the CPU to `models/VecShape_int8`. The installer retains the verified conversion inputs. Existing BiRefNet, DINOv2 and UltraTex weights are resolved from Studio’s shared model locations. The FLUX base 9B and Qwen3 8B Q6_K checkpoints are distinct assets. [DINOv3 ViT-H+ and Meta terms](https://huggingface.co/facebook/dinov3-vith16plus-pretrain-lvd1689m) · [FLUX.2 Klein base model terms](../licenses/FLUX.2-klein-base-9B-LICENSE.md)

On the Windows qualification machine, the isolated runtime occupied 8.68 GiB, the three Direct3D transformers and DINOv3 encoder 7.05 GiB, and the converted VecShape files 4.62 GiB. The retained VecShape conversion source occupied another 16.24 GiB. These figures exclude shared Studio models, optional download caches and per-job working space. Studio verifies changed weight contents before generation and reuses the recorded hashes of unchanged files, as it does for Hi3D.

The runtime has its own Python 3.12 environment, ComfyUI 0.45.4 and PyTorch 2.8 with CUDA 12.8. Source archives, public weights and Windows dependency wheels have pinned digests. The bundled native voxelizers contain CUDA cubins for SM 7.5, 8.6, 8.9 and 12.0. Verification checks the installed files and native modules. A complete textured inference and visual review on a particular GPU establish separate results. [Direct3D node package](https://github.com/Mstafa-awad/Direct3D-V3_Comfyui_Nodes/tree/bb4cdc9ef50b00e5278b9755cb777c4a46a017ad)

The adapted Studio recipes credit PixelArtistry under its MIT notice. The external source components retain their own terms, including the MIT-licensed Direct3D package, MIT VecShape node fork, GPL UltraTex Modular and Apache-2.0 ComfyUI-GGUF. The optional model components retain their separate agreements. [PixelArtistry notice](../licenses/PIXELARTISTRY_DIRECT3D_LICENSE.txt) · [VecShape node fork](https://github.com/Mstafa-awad/VecShape-ComfyUI-nodes/tree/3afe2c5b9dfb72bb77a5b35ee727d23457c8b9a8) · [UltraTex Modular](https://github.com/Mstafa-awad/UltraTex-ComfyUI-nodes/tree/4dea3ff0c61e0ec0aa82808ffe2299f14089db92) · [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF/tree/4dfc025e4be06ba9c210bd1189546f7af67f445d)
