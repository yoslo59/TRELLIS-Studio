# Standalone generation profiles

In **Create**, open **Start with a goal** and choose a game asset, a detailed model, a model from multiple views, or a character to animate. **Profile for this goal** lists the matching built-in profiles available to your account and installation. **Model from multiple views** includes both Pixal3D Multi-view profiles, High Detail · Pixal3D Four-view turnaround and Direct3D Multiview when ready. Each choice shows the inputs it needs. Press **Use profile** to apply your choice and close the guide. Character Part produces one piece for assembly before rigging. For a whole character, review the mesh and rig it in **Animate**.

**Improve an existing model** opens the same import dialog as the collection, or takes you to models already in your collection. Component readiness and missing-component explanations come from Studio's current catalogue. Native UltraTex recipes link to the existing component notices and distinguish the separate **UltraTex · 2K (local preview)** compatibility option.

Select a profile in **Create → Generation profile**. Studio organises **Advanced Settings** into Reference, Geometry, Mesh finishing and Texturing. Each stage has its own settings and contextual help. **Reset workflow settings** restores the tested recipe. The batch and retry editors use the same groups.

Create starts with **High Detail · Hi3D 1024** when it is available. If Hi3D is unavailable, the form uses the server's available startup profile. **Use at startup** saves a browser-specific choice. REST and MCP require an explicit profile ID for every new generation.

**Direct3D V3** offers Max Detail, Low Poly and Low VRAM for a colored front image and an aligned clay render, plus Multiview for four references. Low Poly targets 20,000 output triangles. Low VRAM uses a 75,000-token refinement budget for smaller GPUs. These profiles use a VecShape coarse mesh, Direct3D refinement and an UltraTex base-color atlas. [Direct3D inputs, graphs and installation](DIRECT3D_V3.md)

**Game Asset · Character Part** generates one low-poly piece from an isolated image, with baked normals and UltraTex materials. Its editable target starts at 4,500 triangles. Export the pieces individually for assembly in Blender. [Character Part workflow and example](SPLIT_CHARACTER.md)

**High Detail · Pixal3D Multi-view** accepts a front image and one to three matching side or back views. Choose 40° or 90° for the side views. The Pixal3D ComfyUI nodes build the 1024 geometry. The High Detail GGUF nodes refine that mesh using the front reference, with a default target of 2,000,000 triangles. UltraTex bakes the 2K materials. **Save a copy** keeps your graph settings as a personal profile.

**High Detail · Pixal3D Four-view turnaround** is an experimental four-view profile. Supply front, left, back and right images of the same subject at 90-degree intervals. Studio accepts a four-panel horizontal sheet or individual images. Check the four previews before starting. The sheet importer expects one subject per panel. Swap the sides if the source uses the opposite convention.

The Pixal3D ComfyUI nodes use the multiview INT8 checkpoint, a 20° field of view, a 512-to-1536 shape cascade and 12/20/12 Euler steps. Studio seed 42 reproduces the upstream geometry sampler seeds of 60, 47 and 44. PixelArtistry's 768 UDF reconstruction, 700,000-triangle decimation and PEC unwrap prepare the surface. The graph bakes tangent-space normals and ambient occlusion and uses UltraTex for the 4K materials. The graph displays the conditioned inputs, decoded geometry, reconstructed mesh, UVs and material previews.

The source workflow can generate a front view from text and a four-view sheet from that front using Qwen-Image 2.1. Studio starts from the supplied images. UltraTex provides the color and metallic/roughness materials in place of the upstream voxel-material bake. [PixelArtistry source graph](https://github.com/pixelartistry/PixelArtistry-Pixal3D-Multiview/blob/130b99e44c15e92a9934b53f955eac8e14626831/workflows/PixelArtistry_Qwen2.1_Turnaround_to_Pixal3D_Multiview.json)

The upstream Qwen image-authoring weights have separate terms. The model licence requires a separate grant for commercial use. [Qwen-Image 2.1 licence](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE)

**Game Asset · Pixal3D Multi-view** builds geometry in ComfyUI from two to four matching images. Supply a front view and at least one side or back view. Choose the side angle that matches the references (40° or 90°). The front image also supplies the color reference for UltraTex.

The 1024 Pixal3D mesh feeds the Character 05 finishing graph. QuadDC reconstructs at 1024 and WTiVo closes the surface at 768 with four million proxy points. LODTailor rebuilds the dense normal-bake donor at a relative voxel size of 0.0015, then targets 12,000 triangles for the game mesh. PEC unwraps the reduced mesh. The normal bake transfers detail from the donor onto these UVs. UltraTex generates twelve color views and six metallic/roughness views at 768 px and bakes the 2K atlas. The graph exposes the reduced surface, UVs, baked normal and generated materials as their operators finish. [Character 05 source](https://github.com/pixelartistry/PixelArtistry-Animated-Characters/blob/77f1462dab427cb95a7b1585a65c8f286a2c3898/workflows/PixelArtistry_05_Image_to_LowPoly_Character_UltraTex.json)

The WTiVo runtime used by this profile requires Windows. Technical and visual qualification of the new ComfyUI multiview execution remains pending.

Select **Open workflow graph** to see the complete author’s canvas. Each source in a composite profile has its own tab. Select a group or node to inspect it or download the exact source file with **Original JSON**. Choose **Studio recipe** to see the effective workflow and edit its settings. Drag the grid to pan, scroll to zoom, and expand a node to edit its parameters directly. The graph and the form share the same values. Escape or **Close workflow graph** returns to the 3D preview. **Save a copy** stores the resulting recipe. Retired profiles are available only in the history of previously generated models.

Pixal3D reconstructs in the input camera's frame, so an elevated or tilted reference can produce an inclined model. Studio's Pixal3D reference brief recommends a level front camera and consistent framing across separate multi-view images. See the [Pixal3D coordinate convention](https://arxiv.org/html/2605.10922v1#S3.SS2.SSS1).

For a completed static model, use **Prepare → Orientation & ground** to preview pitch, yaw and roll, choose the pivot and create an oriented copy. Compatible static GLBs use a lightweight CPU operation that preserves topology, UVs and embedded material images. Ground placement uses actual rotated vertices. The original model stays available for comparison. Rotation adjusts the whole object; uneven feet or other shape defects can still require mesh editing. This tool is available in Desktop and Server.

During generation, open **View generation graph** on the selected job or open its graph from the queue. The graph shows the job’s saved settings, the stage reported by the worker and overall progress. Phase buttons and **Follow stage** help navigate long workflows.

High Detail saves small images of the first repaired surface, the refined surface and a checker projected with the generated UVs. As UltraTex finishes its views, the graph adds front, back and top thumbnails grouped into **Base color** and **Metallic & roughness**, followed by the **Baked atlas**. Each image appears only after that result exists. Click an image to enlarge it. Completed jobs show the previews they retained, including after an error or cancellation. The images use CPU rendering or already-generated views.

During UV preparation, the stage label also reports xatlas **Computing charts**, **Packing charts** and **Building output meshes**, with the native counter for each phase. Overall progress stays at 90% until the UV work completes; the phase counter is not an estimate of remaining time.

For new opaque High Detail jobs using UltraTex and a UV atlas, Studio saves a
verified private restart point before UV processing and a completed UV donor
before materials. After failure or cancellation, open **Queue → Edit and retry**
and choose **Resume UV and materials** or **Resume materials** when available.
Recovery creates a linked attempt with the original references, seeds, height and
recipe; only priority can change. Pre-UV recovery restarts chart calculation and
does not resume inside xatlas. It loads no GGUF/DINO generation models. Other
active workflows without a checkpoint offer a full retry and explain
why recovery is unavailable. Checkpoints count toward Server disk quota, follow
the existing generation credit rules and are removed after successful output.

New native generations retain small geometry measurements at existing CPU handoffs. **Model diagnostics → Geometry through generation** compares triangle counts and the smallest-to-largest extent ratio without retaining additional meshes. The downloadable diagnostic report includes these measurements and a limited generation context, excluding names, paths, prompts and logs. A very thin measured surface is an informational finding: it can be intentional and does not prevent export. Older models only have their final geometry measurements. These checks do not identify a generation defect's cause or certify visual quality.

High Detail also saves the effective geometry cutout, model conditioning image,
and a decoded-surface preview before reconstruction. UltraTex exposes its own
reference preparation separately. See [reference and generation diagnostics](GENERATION_REFERENCE_DIAGNOSTICS.md)
for inspecting these stages and downloading a private support ZIP.

Use **Save a copy** to name a personal recipe from an active workflow. It stores the geometry engine and workflow settings. The reference image, model name, height and seeds belong to each generation. Select the saved recipe to restore its settings, or choose **Edit this profile** to update it. Existing jobs retain the recipe they used.

**High Detail** uses TRELLIS.2 4B GGUF Q4_K_M, 1024 cascade, a second shape pass, two QuadDC and MeshLib iterations, and a target of 2,000,000 triangles. **Geometry engine** selects the first mesh generator. For single-image jobs using PiXal3D, Studio generates the first mesh at 1536 and uses the same QuadDC, refinement and material stages afterward. Seed values are saved per stage. Model scale and ground placement are applied as a scene transform to the completed GLB. When UltraTex is installed, new runs default to the same 2K multiview pass as Game Asset, applied to the finished High Detail mesh and its existing UVs. Under **Texturing → Texture generation**, **TRELLIS.2 PBR** uses a 4K atlas and 25 texture steps by default. Saved generations retain the method in their recorded recipe.

With **UltraTex**, High Detail prepares its foreground mask on the CPU while the geometry pipeline runs. For opaque meshes that need UVs, Studio unwraps the finished surface and sends its UVs and normals directly to UltraTex. UltraTex generates the final colour, roughness and metallic maps at the selected atlas size.

**High Detail · Characters** is a built-in single-image character recipe with
BiRefNet foreground isolation and UltraTex 4K materials. It keeps High Detail's
geometry settings and requires the installed BiRefNet and UltraTex components.
Inspect hair, crowns and accessories in the saved cutout before judging the final
model. The original **High Detail** remains selected at startup. Profile copies,
object-specific seeds and saved generation recipes keep their existing behavior.

Characters also enables **Texturing → Reference facial colors**. After UltraTex,
this optional CPU pass matches one clear frontal face in the original image and
the generated model, then blends local reference colors into the existing atlas.
It preserves geometry, UVs, placement, alpha and other PBR channels. It can retain
the reference image's lighting; compare the result under the same viewing light.
Turn the option off to keep the generated UltraTex colors. Ordinary High Detail
and older recipes keep it off.

An unavailable local face detector, uncertain or nonfrontal face, unsupported
surface or failed safety check leaves the generated materials intact and records
an explicit skipped result. No component is downloaded by this step. It can add
CPU processing time after the materials pass; the progress text reports the
current substep. This changes appearance only and does not correct facial shape.

High Detail completes geometry and UV preparation in a separate process that exits before UltraTex starts. This releases its model weights, CUDA context and native allocation pools at the phase boundary. During native UltraTex, only the active VAE encoder or decoder occupies GPU memory; both are offloaded during diffusion. These changes preserve the saved sampling settings, seeds, geometry and material recipe.

High Detail runs in the Studio worker with an optional portable GGUF component and local model weights. The component uses the CUDA backend. The settings mark unavailable backends and inputs ignored by the upstream recipe. **High Detail (Props)** uses the earlier Studio recipe for objects.

**Game Asset** takes an image through PiXal3D or TRELLIS.2 at 1536, QuadDC, WTiVo, LOD Tailor, PEC UV unwrapping and a 2K normal bake. UltraTex generates twelve colour views and six metal/roughness views by default. The target is 12,000 triangles. Advanced controls include reference framing, shape sampling, reconstruction, UVs, normal baking, and UltraTex settings for prompts, views, atlas and memory. Component names and options specific to the original graph host show the values required by the installed native runtime.

During WTiVo, Studio shows the current operation, elapsed time and the 40-minute limit for that step. The full generation also includes shape generation, reduction, baking and texturing.

The profile picker shows the availability of each verified local component. Game Asset uses an isolated Python environment, optional native geometry and UltraTex packages, local weights and the Blender installation already detected by Studio. Existing standard generation methods have their own component requirements.

For completed native models, **Prepare → Texture Projection** uses the model's scene placement and its existing UVs. **Finishing board** can create an UltraTex 2K texture copy from the saved reference. **Game Copy from HD** can bake a separate lower-detail model. **HD Master Finishing** appears for assets with a reusable generation cache.

## Windows Setup

Select **TRELLIS.2 image-to-3D**, then **High Detail and Game Asset**. After you accept the FLUX.2 Klein 9B and MeshLib terms, Setup prepares PiXal3D and TRELLIS.2 geometry, mesh finishing and the native UltraTex runtime. The Studio worker runs these workflows locally. The **UltraTex · 2K preview** entry in Setup is a separate six-view compatibility component. Use **Repair or resume components** to finish an interrupted native installation. See the [Windows Setup guide](WINDOWS_SETUP.md#standalone-generation-profiles).

## Runtime configuration

Studio reports the availability of each locally verified engine and texture method in the profile picker. The following files describe the native runtimes for diagnostics or manual installation.

On Windows, `"interactive_compute": true` in `config/runtime.json` enables background CPU/GPU scheduling and four-thread CPU budgets for generation workers. Sampling uses its normal loop and the saved recipe and seeds. Native UltraTex also applies this CPU budget to its raster workers and math pools.

For local diagnostics, `TRELLIS_PIXAL3D_TRACE=1` enables synchronized timings of DINO, NAF and the diffusion attention/MLP modules. The worker records aggregated durations in `pixal3d-timing.json` in its job folder. This diagnostic synchronization adds overhead and is enabled separately from interactive scheduling.

### Game Asset multi-view qualification

The current ComfyUI profile checks for its installed Pixal3D, WTiVo, Blender and UltraTex components. Its finished GLB is checked for triangles, UV coordinates, embedded base color and metallic/roughness maps, plus the normal map when normal baking is enabled. A complete run of this new combination still needs review from the Studio queue. Check silhouette, openings, UV seams and normal detail on your own object.

Historical jobs with `workflow_id=game_asset_native` retain the standalone Game Asset graph and the recipe saved with that run. Existing native qualification receipts in `config/native-game-asset-verified.json` describe that older implementation. The maintenance command `installer/install_native_workflows.py --qualify-game-multiview` exercises that implementation.

### High Detail geometry

Run `python native_high_detail_portable.py PIPELINE_SOURCE GGUF_OPERATORS_SOURCE INSTALLATION` with local copies of the pinned source trees. The command verifies the source files it adapts. The required revisions are declared in the script. It produces a standalone Python package and preserves the upstream license files.

The `config/native-high-detail.json` file uses schema `1` and defines `package` for the generated package, `models` for the weights root and `u2net` for the directory containing `u2net.onnx`. The weights root contains `Trellis2` and the local DINOv3 files. Optional `python_paths` points to local dependency directories where needed. All paths can be relative to the configuration directory.

### Game Asset and standalone UltraTex

- Geometry uses `config/native-pixal3d.json` for the isolated Python interpreter, portable shape architecture, BiRefNet source, MoGe source, dependencies and the weights root. The standalone UltraTex foreground step uses the configured Python, local BiRefNet source and its checkpoint.
- Game Asset finishing uses `runtime/native-game-geometry/runtime.json` and its adjacent `character-05-recipe.json`. This runtime points to the verified QuadDC and CuMesh dependencies, UV operators, and the mesh finishing toolkit. It also requires WTiVo and a Blender installation detected by Studio.
- Standalone UltraTex uses the isolated Python under `.tools/wtivo/runtime` and the pinned operators in `runtime/native-game-texture`. It reads compatible Game Asset Python packages from their installed paths. Setup adds any UltraTex packages that are missing from those paths. The worker checks its sources and checkpoints before inference.
- The native and compatibility components can use the same PiXal3D or UltraTex checkpoint when their manifests pin the same path, size and SHA-256. Both readers use the installed weight directly. New shared downloads use `models/native-pixal3d` or `models/native-game-texture`, and existing compatible weights can stay at their original locations.
- Game Asset readiness depends on local engine verification and installed prerequisites. Full workflow qualification remains distinct from explicit experimental opt-in; enabling an unqualified workflow never marks it qualified. The native adapters do not launch a ComfyUI server.

### Optional High Detail background model

In a High Detail profile copy, **Advanced Settings → Reference preparation → Background removal model**
can select U2Net or BiRefNet. U2Net remains the default, including for saved recipes
that predate this choice. The setting is ignored when Remove Background is off.
BiRefNet currently requires TRELLIS.2 GGUF geometry, UltraTex materials and the
installed native BiRefNet CPU mask component; other combinations are rejected
with an explanation. No automatic fallback or component download is performed.
The one CPU mask is shared by geometry preparation and UltraTex, so geometry waits
for it before loading its model weights. Existing geometry/material settings do
not otherwise change. Inspect the captured cutout and conditioning image: masks
can still remove fine features. Save a profile copy to retain an explicit choice.

### Linux Pixal3D and Character Part

On Ubuntu 24.04 x86_64, install the profile you need from the Studio directory. Both choices reuse the private Hi3D ComfyUI 0.45.4 program and the UltraTex weights. Read the bundled Hi3D, DINOv3 and FLUX.2 Klein model agreements before accepting them. [Hi3D hardware and driver requirements](COMFY_HI3D.md#linux-source-preview)

```bash
# High Detail · Pixal3D Four-view turnaround
./install-studio.sh --with-pixal-comfy --no-launch

# High Detail · Pixal3D Multi-view and High Detail · Pixal3D Four-view turnaround
./install-studio.sh --with-pixal-comfy-hd --no-launch
```

Add `--workshop-only` for a Studio installation that skips the separate Foundation generation and UniRig components. With the same original selection, add `--verify-only` to check the installed files and dependencies offline. Jobs execute operators privately in both Studio editions. The graph and previews are displayed in Studio.

| Profile | Linux components |
| --- | --- |
| High Detail · Pixal3D Four-view turnaround | The Hi3D runtime performs all four phases. The three geometry weights are indexed by SHA-256. A fresh Hi3D install already supplies DINO and the shape VAE. Turnaround adds the multiview transformer (5,584,555,824 bytes). |
| High Detail · Pixal3D Multi-view | The same geometry and UltraTex phases share the Hi3D interpreter. The GGUF refinement phase runs the same Comfy program with a private CPython 3.12, PyTorch 2.9.1 CUDA 12.8, xFormers, MeshLib and six pinned geometry/rasterizer extensions. Quad reconstruction runs twice on the original node implementation. |
| Game Asset · Pixal3D Multi-view and Game Asset · Character Part | Both graphs require the WTiVo watertight operation. The pinned WTiVo distribution ships Windows PYD/DLL files. Its CMake project references native source files absent from the published tree. A Linux WTiVo package or its buildable sources are required for these two profiles. [WTiVo source tree](https://github.com/Mstafa-awad/WTiVo-WatertightVoxel-ComfyuiNode/tree/fb9e9ea6a7deec965d3a4bf43ba7a4a9ff3856f3) · [WTiVo CMake requirements](https://github.com/Mstafa-awad/WTiVo-WatertightVoxel-ComfyuiNode/blob/fb9e9ea6a7deec965d3a4bf43ba7a4a9ff3856f3/CMakeLists.txt) |

**HD GPU selection.** The CuMesh and rasterizer binaries contain sm86 code and forward-compatible PTX. The four Linux CUDA wheels selected from the GGUF author's recommended index contain cubins for sm86, sm89, sm90, sm100 and sm120, among others. Setup accepts compute capabilities 8.6, 8.9, 9.0, 10.0 and 12.0. The Hi3D phases also require a CUDA 13-compatible NVIDIA driver. On minimal Ubuntu installations install the system OpenGL runtime used by PyMeshLab (`libgl1`, `libopengl0`, `libegl1`) and a C compiler for Triton. This coverage comes from inspection of the Linux libraries. The new Pixal3D paths await Linux installation and generation testing. [VisualBruno Linux wheels](https://github.com/visualbruno/ComfyUI-Trellis2/tree/14597418bbe33a440ead4667e2966408f0524a21/wheels/Linux/Torch291) · [GGUF upstream installer](https://github.com/Aero-Ex/ComfyUI-Trellis2-GGUF/blob/b3b9e951874c5fb5c936566c93b908299be08b2c/install.py) · [Studio wheel hashes](../installer/pixal-hd-comfy-linux.json)

The shared Pixal and UltraTex checkpoints stay in Studio's model directories. The HD installer places its Q4 checkpoints under `models/trellis2-gguf/weights` and U2Net under `models/rembg`. On Windows and Linux the refiner resolves the pinned GGUF files locally and passes its selected, verified DINOv3 directory directly to the image encoder. It reuses the Foundation checkpoint at `engine/MODELS/dinov3` or the checkpoint already present in the GGUF installation. With a Workshop-only Linux installation, a new DINOv3 download is extracted into the GGUF model directory.

<a id="linux-pixal3d-development-staging"></a>

For maintenance of the earlier standalone adapter, `./.venv/bin/python -B pixal3d_setup.py --prepare-linux-runtime` stages its original CPython 3.11 sources and dependency overlay. The two profile installers above use the shared Hi3D engine.
