# Direct3D V3 profiles

All four profiles build a coarse mesh with VecShape, refine its geometry with Direct3D V3 and texture the finished mesh with UltraTex. Names follow **usage or quality · engine · variant**; the existing profile IDs and generation settings are unchanged. The profiles differ in the images that guide refinement.

| Studio profile | Required uploads | Geometry and output |
| --- | --- | --- |
| High Detail · Direct3D V3 | Front color and separately supplied, aligned clay image | Single stage at 1024, 16 steps, FDG scale 9. The texture mesh targets 500,000 triangles before unwrapping. |
| High Detail · Direct3D V3 · Multi-view | Front, subject’s left, back and subject’s right | Cascade through 512 and 1024 with 16 steps per stage and four-view facing weights. VecShape uses the front view. The extra three views condition the refiner. The texture mesh targets 500,000 triangles. |
| Low Poly · Direct3D V3 | Front color and separately supplied, aligned clay image | Cascade to 1024, initial QEM reduction to 500,000, then PyMeshLab reduction to a 20,000-triangle budget before UVs and texturing. This recipe produces static geometry. |
| High Detail · Direct3D V3 · Low VRAM | Front color and separately supplied, aligned clay image | Cascade to 1024, 16 steps, CFG 4 and a 75,000-token budget with shrink-to-fit. The texture mesh targets 500,000 triangles. |

The pinned source graphs request 1536 for refinement. Studio caps refinement at 1024. Max Detail, Multiview and Low Poly retain the authored 150,000-token budget. Low VRAM halves that budget for smaller GPUs. Shrink-to-fit can reduce fine geometry when a subject exceeds the token budget. All four prepare UVs at 4096 and use UltraTex to generate ten 1024-pixel albedo views in 25 steps for a 2048 base-color atlas. The graph exposes editable controls for sampling, target triangles, text prompts, output atlas and refinement resolution.

## Color and clay references

**High Detail · Direct3D V3, its Low VRAM variant and Low Poly · Direct3D V3 require two front images.** VecShape reads the original color image and its BiRefNet foreground mask to build the coarse mesh. Direct3D then receives that mesh, the separate clay image and a second mask computed from the clay image. UltraTex returns to the original color image and its mask for the final texture. The smaller triangle budget in Low Poly and the smaller token budget in Low VRAM use the same pair of references.

For the clay image, render the same object with a plain matte material. Keep the camera, pose, scale and framing aligned with the color view. A painted stripe belongs in the color image. A raised ridge should still be visible through light and shadow in the clay render. Simply desaturating a photograph preserves painted markings and reflections. [How to prepare a clay reference in Studio](../web/studio-guide.html#clay-reference)

You can also load the color front and choose **Generate clay** in its source-image section. Studio fills the clay slot and keeps the original. Use **View clay** to compare the pair before submitting the 3D job. The edit reuses installed FLUX.2 Klein Base 9B texture weights; it can alter small parts, surface relief or openings, so inspect it as a candidate reference. Manual clay uploads remain available. [Clay workflow and limits](IMAGE_CLAY.md)

**Multiview requires four color views** spaced 90° apart in front, subject’s left, back and subject’s right order. It has no clay input. VecShape still builds the coarse mesh from the front image and its mask alone. Direct3D refines that mesh using all four views, each with its own foreground mask. UltraTex takes the original front color image as its sole image reference. A marking visible only on the back therefore has no direct image input to the texture bake. [PixelArtistry’s workflow descriptions and comparisons](https://github.com/pixelartistry/PixelArtistry-Direct3D-V3/tree/d67fb1b7c4e59c46968ae32d13131fe2d48662e8)

For **High Detail · Direct3D V3 · Multi-view**, **Generate views** makes left, back and right candidates from the original front. Review all four images together, enlarge asymmetric details and select the candidates to apply. None is selected automatically. All three complementary slots are still required before 3D generation. Requested angles are instructions to an image model, not measured cameras; the model can invent hidden surfaces or move attachments. [Generate and review views](IMAGE_VIEWS.md)

Both image tools share Studio's compute queue, support cancellation and start no 3D generation themselves. They reuse the native FLUX backbone, Qwen3 text encoder and base VAE without a separate Qwen Image checkpoint or texture LoRAs. The FLUX model agreement also applies to these edits.

## Graphs and previews

The Studio graph displays the full source workflow, including its optional branches, as expandable Studio cards. The stored recipe records which operators produce the textured GLB. Follow the colour reference to VecShape for the initial mesh, then inspect the Direct3D refiner’s image input to see where the clay or multiview references enter. Previews appear on the corresponding cards as the job produces them.

Geometry generation, Direct3D refinement, mesh reduction and UVs, text prompt encoding and material generation run as five isolated processes. The refiner may create its own child worker. Cancellation and the Windows memory limit cover the owned process tree. Intermediate arrays remain private to the job. The resulting GLB must contain a base-color texture before Studio publishes it. The graph displays the VecShape reference and mesh, the refined surface, the final reduced surface before unwrapping, the UV checker, the aligned color reference, the generated albedo contact sheet and the baked atlas as each becomes available.

The published multiview graph sends its cropped front reference to Direct3D as an RGB image. Studio also passes the BiRefNet foreground mask through the same crop and resize and supplies straight-alpha RGBA to the refiner. The left, back and right images each use their own BiRefNet mask. This allows all four views to run offline with Studio’s installed segmentation model.

The original Low Poly graph uses two QEM reductions. On the radio, its second pass stopped at about 53,000 triangles and folded large areas of the chair, lamp and cabinets. Studio retains the first reduction and sends its output directly to the CPU quadric decimator in Studio’s bundled PyMeshLab package. UV unwrapping, the reduced-surface preview and the UltraTex bake all use the revised mesh. Studio also checks the exported triangle count against the requested budget.

Workflow 05's canvas contains 78 nodes. Its selected switches connect the VecShape decoder directly to the refiner and use the segmented front mask for UltraTex. Studio adapts the 21 operators on the path to the textured GLB. The saved source recipe records the original file's SHA-256 and the active switch ports. [Pinned Low VRAM workflow](https://github.com/pixelartistry/PixelArtistry-Direct3D-V3/blob/d67fb1b7c4e59c46968ae32d13131fe2d48662e8/workflows/PixelArtistry_Direct3D_05_Low_VRAM.json)

The source author ran workflow 05 in 574 seconds on a small character with TRELLIS.2, WTiVo and a cascade through 1536. A second process limited the free memory of a 16 GB RTX 5080 to about 8 GB. The reported stage peak was 7.2 GB. Studio uses the saved VecShape branch, which the author listed as untested for 05. Local Studio qualification uses a physical 12 GB RTX 4070 Ti. Physical 8 GB cards still require testing with Studio. [Upstream measurements and tested branches](https://github.com/pixelartistry/PixelArtistry-Direct3D-V3/blob/d67fb1b7c4e59c46968ae32d13131fe2d48662e8/README.md#how-much-vram)

The source pack includes three additional recipes. Default 01 uses a 16-step cascade and allows a separate clay image. Your Mesh 06 takes a pre-existing mesh and ends after refinement. The upstream Clay Image 07 uses Qwen Image 2.1; Studio's **Generate clay** uses the existing FLUX weights instead. The author tested workflow 01 with VecShape and lists the current 02–04 graphs as awaiting end-to-end testing upstream. [Upstream results and qualification scope](https://github.com/pixelartistry/PixelArtistry-Direct3D-V3/blob/d67fb1b7c4e59c46968ae32d13131fe2d48662e8/README.md)

## Windows qualification

A radio workstation rendered from known front, left, back and right cameras served as the reference. The clay input used the same camera and geometry as the front color reference. Each finished GLB was rendered again with the original cameras and with neutral clay for geometry inspection.

| Profile at 1024 | Refined triangles before reduction | Triangles in GLB | Embedded color atlas | Processing time |
| --- | ---: | ---: | --- | ---: |
| Max Detail | 24,995,610 | 494,996 | 2048 × 2048 | 17 min 54 s |
| Multiview | 23,589,533 | 493,300 | 2048 × 2048 | 31 min 57 s |
| Low Poly | 22,573,968 | 19,996 | 2048 × 2048 | 18 min 33 s |
| Low VRAM | 12,949,414 | 491,678 | 2048 × 2048 | 14 min 52 s |

These are measurements from a single RTX 4070 Ti with 12 GiB of VRAM. Max Detail reused the verified VecShape output of the 1536 trial. Multiview resumed its own VecShape checkpoint after the front-mask correction. Low Poly reused its original refined surface and text conditioning when the corrected reduction, UVs and UltraTex bake were rerun. The times count each real processing phase once and exclude queue waits and superseded attempts.

At 1536, the initial Max Detail trial completed six of sixteen steps in roughly fifteen minutes of refinement with about 6.1 GiB of shared GPU memory. A second trial using native block streaming reached three steps before the 1024 trial took priority. Neither 1536 trial produced a final GLB.

The Low VRAM cascade used 27,648 tokens at 512 and fitted 131,561 candidate tokens into 73,725 at 1024. The resulting mesh scale for this stage was 0.778. Windows process-tree samples for this complete Low VRAM job gave the following peak dedicated and shared allocations, in GiB.

| Memory | VecShape | Direct3D | Reduction and UV | Text encoding | UltraTex |
| --- | ---: | ---: | ---: | ---: | ---: |
| Dedicated | 5.32 | 7.83 | 5.16 | 7.06 | 8.96 |
| Shared | 0.49 | 3.16 | 0.08 | 0.08 | 0.61 |

Sampling every few seconds can miss short allocation peaks. The material pass used the most dedicated memory. A complete run also succeeded with the 1536 transformer physically absent from the model directory. Physical 8 GiB cards have not been tested with these Studio profiles.

On this subject, Max Detail and Low VRAM retained the lamp, desk and chair most clearly in the front clay render. All three high-density results misplaced parts of the chair in the side views, and UltraTex added lettering to the back. Multiview consumed all four input masks and increased processing time without a measurable overall silhouette improvement over Max Detail. Their left-side silhouette overlaps with the reference were 0.549 and 0.548 respectively, and their right-side overlaps were 0.522 and 0.527.

The original Low Poly second reduction left 53,052 triangles and large folded facets across the chair, lamp and cabinets. A further reduction of that surface to 19,332 retained those defects, including when rendered with new flat normals. Using PyMeshLab directly on the first reduction kept the chair, lamp and drawer handles distinct. Against the dense refined mesh at four matched cameras, average silhouette overlap improved from 0.853 to 0.985, the 95th-percentile depth error fell from 24.40% to 0.42% of the mesh diagonal, and median normal error fell from 34.33° to 6.27°. The corrected mesh still has visible facets. These figures compare decimation accuracy on the radio. The earlier side-view and texturing limitations concern reconstruction of the original object.

The final Studio worker reduced 494,030 triangles to 19,997. UV unwrapping retained 19,996 for the new UltraTex bake. The exported GLB had 19,680 stored vertices, finite UVs and zero degenerate triangles. Exact-position welding found 3,803 boundary edges and 780 edges shared by more than two faces. Assets that need watertight topology require a separate check.

## Installation and terms

Low Poly runs its final CPU reduction in the shared Workshop interpreter at `.venv/Scripts/python.exe` on Windows and `.venv/bin/python` on Linux. Both Windows editions install Workshop before the selected components, including when Direct3D V3 is the only generation component selected. The Workshop installs PyMeshLab 2025.7.post1 from its published wheel under the GPL. Direct3D Setup verifies the installed version and the quadric edge-collapse filter locally. At generation time the two interpreters exchange positions and triangle indices in the job's temporary directory. [Workshop dependencies](../docs/DEPENDENCIES.json) · [PyMeshLab source and license](https://github.com/cnr-isti-vclab/PyMeshLab)

Windows Setup provisions the selected Direct3D V3 profiles and the native reference-image runtime used by **Generate clay** and **Generate views**. It reuses the FLUX backbone and VAE. Direct3D's material pass uses Qwen3 Q6_K; the image tools use the pinned Q4_K_M encoder, which Setup adds if absent (5,027,784,512 bytes, or 4.68 GiB). Installations with native UltraTex already reuse all three checkpoints. On an existing installation, use **Components** or **Repair or resume components** for the selected profile if its image tools are unavailable. The image buttons do not install dependencies or download weights themselves.

The matching command for the Direct3D 3D component in a source installation using Studio's managed tools is:

```powershell
python -I -B installer/install_direct3d.py --root . --accept-model-terms
python -I -B installer/install_direct3d.py --root . --verify-only
```

The standalone command above checks the Direct3D component. Windows Setup's selected-profile path also prepares the separate native image-editing runtime. [Windows profile installation](WINDOWS_SETUP.md#standalone-generation-profiles)

Review the model agreements before installing. The approved DINOv3 ViT-H+ snapshot belongs in `models/direct3d-v3/image_encoder`. The public INT8 transformers for 512 and 1024 share the parent `models/direct3d-v3` directory. The source VecShape weights are downloaded under `models/direct3d-vecshape-source` and converted on the CPU to `models/VecShape_int8`. The installer retains the verified conversion inputs. Existing BiRefNet, DINOv2 and UltraTex weights are resolved from Studio’s shared model locations. The FLUX base 9B and Qwen3 8B Q6_K checkpoints are distinct assets. [DINOv3 ViT-H+ and Meta terms](https://huggingface.co/facebook/dinov3-vith16plus-pretrain-lvd1689m) · [FLUX.2 Klein base model terms](../licenses/FLUX.2-klein-base-9B-LICENSE.md)

On the Windows qualification machine, the isolated runtime occupied 8.68 GiB, the two required Direct3D transformers and DINOv3 encoder 5.75 GiB, and the converted VecShape files 4.62 GiB. The retained VecShape conversion source occupied another 16.24 GiB. These figures exclude shared Studio models, optional download caches and per-job working space. Studio verifies changed weight contents before generation and reuses the recorded hashes of unchanged files, as it does for Hi3D.

The Windows runtime has its own Python 3.12 environment, ComfyUI 0.45.4 and PyTorch 2.8 with CUDA 12.8. Source archives, public weights and Windows dependency wheels have pinned digests. The bundled native voxelizers contain CUDA cubins for SM 7.5, 8.6, 8.9 and 12.0. Verification checks the installed files and native modules. A complete textured inference and visual review on a particular GPU establish separate results. [Direct3D node package](https://github.com/Mstafa-awad/Direct3D-V3_Comfyui_Nodes/tree/bb4cdc9ef50b00e5278b9755cb777c4a46a017ad)

The adapted Studio recipes credit PixelArtistry under its MIT notice. The external source components retain their own terms, including the MIT-licensed Direct3D package, MIT VecShape node fork, GPL UltraTex Modular and Apache-2.0 ComfyUI-GGUF. The optional model components retain their separate agreements. [PixelArtistry notice](../licenses/PIXELARTISTRY_DIRECT3D_LICENSE.txt) · [VecShape node fork](https://github.com/Mstafa-awad/VecShape-ComfyUI-nodes/tree/3afe2c5b9dfb72bb77a5b35ee727d23457c8b9a8) · [UltraTex Modular](https://github.com/Mstafa-awad/UltraTex-ComfyUI-nodes/tree/4dea3ff0c61e0ec0aa82808ffe2299f14089db92) · [ComfyUI-GGUF](https://github.com/city96/ComfyUI-GGUF/tree/4dfc025e4be06ba9c210bd1189546f7af67f445d)

## Linux component

On Linux x86_64 the four recipes use the ComfyUI 0.45.4 engine, Python 3.11 and PyTorch 2.11.0+cu130 already managed by Hi3D. They reuse its UltraTex Modular and GGUF nodes. The runner executes the graphs directly inside each worker, with a private empty web root. No web application or listening service is started. The Studio Workshop supplies the CPU Low Poly decimator.

Use `./install-studio.sh --with-direct3d --no-launch` to prepare Hi3D and Direct3D together. The Direct3D installer checks the managed Hi3D revision, compiles the two dense and sparse voxelizers from the pinned CUDA sources for the selected GPU, and installs the pinned Python dependencies into a private directory. The Direct3D worker enables the fork’s checkpoint streaming path using the Linux safetensors `pread` backend. Set `TRELLIS_DIRECT3D_CUDA_HOME` if the CUDA 13.0 toolkit is installed outside `/usr/local/cuda-13.0`. Keep the same `CUDA_VISIBLE_DEVICES` selection when installing and running Studio. Rerun setup when changing GPU architecture or the Hi3D Python environment.

The Linux installer reuses the same model paths and SHA-256 values listed above. The eight Direct3D-specific wheels, the two compiled operators and their local receipt belong under `runtime/direct3d-v3/`. An offline component check is available with `.venv/bin/python -I -B installer/install_direct3d.py --root . --verify-only`. The output and timing measurements in this guide come from Windows. Installation, inference, memory consumption and the textured result still require qualification on a Linux NVIDIA host. [Linux installation](../INSTALLATION.md#direct3d-v3-on-linux) · [Pinned Direct3D sources](https://github.com/Mstafa-awad/Direct3D-V3_Comfyui_Nodes/tree/bb4cdc9ef50b00e5278b9755cb777c4a46a017ad)
