# Studio generation profiles

Choose **Generation profile** before adding images in **Create**. The selected profile determines the reference slots, camera angles and available graph controls. **Start with a goal** suggests compatible profiles for a game asset, a detailed model, multiple views or a character to animate. **Use profile** applies the choice; component readiness comes from the current catalogue.

Names follow **usage or quality · engine · variant**. The catalogue contains twelve built-ins. The names below are display labels; profile IDs, saved seeds and generation parameters remain separate. The picker adds the current triangle target or dense-mesh status. Personal recipes keep their own names.

| Profile | Profile ID | References and default output |
| --- | --- | --- |
| High Detail · TRELLIS.2 | `high_detail_native` | One front image; native GGUF 1024 geometry, a second shape pass and a 2,000,000-triangle target. UltraTex or TRELLIS.2 PBR materials. |
| High Detail · Hi3D · 1024 | `hi3d_comfy_1024` | One colour image; dense Hi3D 1024 surface, UVs and UltraTex 2K. |
| High Detail · Hi3D · 1536 | `hi3d_comfy_1536` | One colour image; dense Hi3D 1536 surface, UVs and UltraTex 2K. Experimental, with higher memory use. |
| Low Poly · Hi3D · 1024 | `hi3d_comfy_lowpoly_1024` | One colour image; 12,000-triangle target, baked normals and UltraTex 2K. Requires Blender and administrator access on Server. |
| High Detail · Direct3D V3 | `direct3d_max_detail` | Aligned front colour and clay images; 1024 refinement, a 500,000-triangle target and UltraTex 2K base colour. |
| High Detail · Direct3D V3 · Multi-view | `direct3d_multiview` | Four orthogonal colour views; 1024 refinement, a 500,000-triangle target and UltraTex 2K base colour. |
| Low Poly · Direct3D V3 | `direct3d_low_poly` | Aligned front colour and clay images; 20,000-triangle target and UltraTex 2K base colour. |
| High Detail · Direct3D V3 · Low VRAM | `direct3d_low_vram` | Aligned front colour and clay images; a 75,000-token refinement budget, a 500,000-triangle target and UltraTex 2K base colour. |
| High Detail · Pixal3D · Multi-view | `high_detail_pixal3d_multiview` | Front plus one to three complementary views; native Pixal3D 1024 geometry, High Detail finishing, a 2,000,000-triangle target and UltraTex 2K. |
| High Detail · Pixal3D · Four-view turnaround | `high_detail_pixal3d_turnaround` | Four orthogonal views or a horizontal four-panel sheet; native Pixal3D 1536 geometry, High Detail finishing, a 2,000,000-triangle target and UltraTex 4K. Experimental. |
| Game Asset · Pixal3D · Multi-view | `game_asset_pixal3d_multiview` | Front plus one to three complementary views; native Pixal3D 1024 geometry, a 12,000-triangle target, baked normals and UltraTex 2K. Experimental; requires Windows and Blender. |
| Game Asset · TRELLIS.2 · Character Part | `game_asset_character_part` | One isolated head, garment or limb; TRELLIS.2 1024, a 4,500-triangle starting target, baked normals and UltraTex 2K. Requires Windows and Blender. |

**Use at startup** saves a browser-specific choice. Without an available saved choice, Create prefers **High Detail · Hi3D · 1024**, then another ready profile. REST and MCP require an explicit profile ID. Availability means the required components are detected; it does not certify a complete GPU run or the quality of your subject.

## Native and ComfyUI implementations

**High Detail · TRELLIS.2** and the three Pixal3D profiles use Studio's native workflow paths. The Pixal3D profiles restore the earlier standalone geometry and finishing recipes. High Detail and turnaround feed Pixal3D geometry into native High Detail; Game Asset feeds it into native Game Asset finishing.

The three Hi3D profiles, four Direct3D V3 profiles and Character Part use their managed ComfyUI operators. Character Part uses the **TRELLIS.2** shape branch, rather than Pixal3D. [Hi3D](COMFY_HI3D.md) · [Direct3D V3](DIRECT3D_V3.md) · [Character Part](SPLIT_CHARACTER.md)

The three Pixal3D ComfyUI adaptations introduced in 3.21 are deferred and are not offered for new generations. Their stored jobs keep their original recipes, graph data and outputs. A shared profile ID or an older similar label does not make those executions identical to the restored native paths. Retrying a deferred implementation requires choosing a current profile; restoring its references into a native profile uses the native settings rather than silently carrying over ComfyUI options.

## Prepare references in Create

For native Pixal3D Multi-view, supply the front and at least one side or back image. Choose **40°** for three-quarter side references or **90°** for side profiles. Left and right refer to the subject's own sides. The back is 180°. For Direct3D Multi-view and Four-view turnaround, supply all four views at 90° intervals. **Import four-view sheet** splits one horizontal front, left, back, right sheet. Review the panels and use **Swap sides** if necessary.

Use the same subject, pose, scale and framing. An elevated or tilted source can produce an inclined mesh. A level camera and clear silhouette give more useful conditioning. [Pixal3D camera convention](https://arxiv.org/html/2605.10922v1#S3.SS2.SSS1)

### Generate a clay reference

The three Direct3D colour/clay profiles show **Generate clay** below the clay slot. Load the colour front, generate the clay and use **View clay** to compare the pair before **Add to Queue**. The result fills the clay slot and keeps the original colour image. You can also upload a clay render yourself. Direct3D Multi-view uses four colour views and has no clay slot.

Clay generation is an image edit: it attempts to replace materials with neutral matte grey while retaining the camera, pose and surface relief. Check small parts, holes and silhouette. A desaturated photograph still contains painted markings and reflections; a generated clay image can alter real details. [Clay workflow, limits and HTTP routes](IMAGE_CLAY.md)

### Generate missing views and review them

On a Multi-view profile, load the front image and choose **Generate views**. Studio makes separate left, back and right candidates from that original front using the selected side angle. The result opens a review with the front image. **No candidate is selected by default.** Enlarge the images, choose the views to retain and press **Use selected views**. Only selected slots are replaced; the original front and unselected references remain. Close the review to reconsider later in the same page session, or discard the previews.

Check actual camera directions, proportions, pose and asymmetric attachments. The generic prompt works from the supplied image; hidden surfaces are inferred. Requested angles are not measured camera calibration, and generated images can mirror, move or invent details. Manual views remain available. 3D generation starts only when you submit the reviewed references. [View generation, storage and HTTP routes](IMAGE_VIEWS.md)

Both image tools use the native UltraTex assets: the **FLUX.2 Klein Base 9B Q4_0** checkpoint, Qwen3 8B **Q4_K_M** text encoder and base FLUX2 VAE. An existing native UltraTex installation reuses all three files. Direct3D alone shares the backbone and VAE but its material pass uses a Q6 encoder; Setup downloads the image tools' pinned Q4 encoder if missing (5,027,784,512 bytes, or 4.68 GiB). They do not use UltraTex's texture LoRAs or foreground decoder and do not require Qwen Image 2.1. Windows Setup prepares the native image-editing runtime for selected Direct3D profiles; on an existing installation, use Components or repair for the selected profile if the tools are unavailable. Pressing an image button neither installs dependencies nor downloads weights. The existing [FLUX non-commercial terms](../licenses/FLUX.2-klein-base-9B-LICENSE.md) apply.

These operations share Studio's compute queue, support cancellation and create temporary reference images rather than 3D collection cards. On Server, the button shows the generation-credit cost. Changing the source, profile, angle or reference state prevents stale view results from being applied. Review acceptance is a user decision, not a reconstruction-quality check.

## Edit and follow the workflow

**Advanced Settings** groups Reference, Geometry, Mesh finishing and Texturing controls. **Reset workflow settings** restores the profile recipe. **Open workflow graph** shows the implemented stages, ports and connections as expandable Studio cards. The managed ComfyUI profiles expose their source graph, including optional branches; native profiles expose their native stage map. Expand supported cards to edit the same validated settings as the form. Pan the background, scroll to zoom and press Escape to return. **Save a copy** stores a personal recipe without binding it to an image, model name, height or object seed.

On an active or completed job, **View generation graph** uses its saved settings, reported stage and recorded previews. Phase buttons and **Follow stage** help navigate. Cutouts, decoded or repaired geometry, UV checkers, generated texture views and baked atlases appear only when that job produces them. A failed or cancelled run retains the previews it reached. A sparse-structure voxel preview is an intermediate representation, not the finished surface.

Native High Detail reports xatlas **Computing charts**, **Packing charts** and **Building output meshes** counters. Its overall percentage can stay at the UV stage while these counters advance; they do not estimate remaining time. For compatible opaque High Detail jobs using UltraTex, verified checkpoints can offer **Resume UV and materials** or **Resume materials** in **Queue → Edit and retry**. Recovery creates a linked attempt with the original references and recipe; it does not resume within xatlas. [Reference and generation diagnostics](GENERATION_REFERENCE_DIAGNOSTICS.md)

<a id="high-detail-geometry"></a>

## Native geometry and materials

High Detail defaults to TRELLIS.2 GGUF Q4_K_M at 1024, a second shape pass, QuadDC and MeshLib finishing and a 2,000,000-triangle target. **Geometry engine** controls its first mesh generator. The Pixal3D multiview profiles fix that first generator to their native multiview path; turnaround records its 1536 recipe separately. Native Game Asset uses QuadDC, WTiVo, LODTailor, PEC UVs and a normal bake before UltraTex. Finishing can smooth or close intentional small openings, so compare thin parts and silhouette on the output.

When native UltraTex is installed, new High Detail runs can use a 2K material pass on the finished mesh and UVs. **TRELLIS.2 PBR** remains available with a default 4K atlas and 25 texture steps. Saved jobs retain their chosen texture method and per-stage seeds. Scene placement applies model scale and ground position after generation.

Native High Detail exits its geometry process before UltraTex starts. Native UltraTex offloads the VAE during diffusion. Optional **Reference facial colors** is off by default and blends matched front-reference colours into the UltraTex atlas without changing geometry or UVs. Inspect the result under the same lighting. An absent detector or unsuitable face is recorded as a skipped pass.

### Game Asset multi-view qualification

The restored native Game Asset profile checks the native Pixal3D, finishing, WTiVo, Blender and UltraTex components. Its experimental availability also uses the native qualification receipt or the administrator's explicit experimental opt-in. Component readiness, completion of one subject and visual acceptance are separate results.

For an intentional local qualification, `installer/install_native_workflows.py --qualify-game-multiview` exercises the native workflow. Keep other compute jobs idle: this command performs a complete generation. The receipt is `config/native-game-asset-verified.json`. Review silhouette, openings, UV seams, baked normal detail and materials on your own subject; the receipt is not a general quality guarantee.

<a id="windows-setup"></a>

## Windows Setup and shared weights

Select profiles individually on **Generation profiles**, then review the applicable **Model agreements**. The native Pixal3D entries provision the legacy multiview worker plus their native finishing and texture dependencies. Direct3D selections also prepare the native image-editing runtime for clay and generated views, reusing matching checkpoints. Character Part uses the managed ComfyUI runtime and shared surface operators. High Detail · TRELLIS.2 and both High Detail Pixal3D entries require MeshLib terms; all twelve use DINOv3 and FLUX, and Hi3D adds its own agreement. PixelArtistry's MIT-licensed source workflows remain credited alongside the other authors and component licences in [third-party notices](../THIRD_PARTY_NOTICES.md).

Setup verifies existing assets and downloads missing pinned components. It keeps compatible shared model files at their configured locations. Native multiview still verifies the full legacy Pixal3D weight manifest, including its texture VAE, even though these profiles use UltraTex for materials. Do not remove a weight based only on the name of the selected texture pass. **Repair or resume components** resumes the selected component installation. The separate **UltraTex · 2K preview** entry is an older six-view compatibility tool, not the native texture dependency used by clay and generated views. [Windows Setup](WINDOWS_SETUP.md#standalone-generation-profiles)

<a id="game-asset-and-standalone-ultratex"></a>

## Runtime configuration

The following local configuration is for diagnostics and source installation. Never publish private paths or runtime files:

- Native High Detail uses `config/native-high-detail.json`. Its portable package and GGUF operators have pinned source revisions in `native_high_detail_portable.py`; the model tree and optional dependency paths can be relative to the configuration directory.
- Native multiview Pixal3D uses its pinned source, dependency overlay, weights and receipt under `models/pixal3d`, with compatible weights resolved through Studio's model inventory. Optional single-image Pixal3D dependencies are a separate capability.
- Native Game Asset finishing uses `runtime/native-game-geometry/runtime.json` and `character-05-recipe.json`, with QuadDC/CuMesh, PEC UVs, WTiVo and Blender. Native UltraTex uses the isolated Python under `.tools/wtivo/runtime` and `runtime/native-game-texture`.
- Native BiRefNet masking and optional single-image geometry have their own configuration. Missing components are reported rather than silently downloaded or substituted.

On Windows, `"interactive_compute": true` in `config/runtime.json` enables Studio's background scheduling and four-thread worker budget. For timing diagnostics, `TRELLIS_PIXAL3D_TRACE=1` records synchronized aggregate timings in the job's `pixal3d-timing.json`; synchronization adds overhead and is independent of normal scheduling.

<a id="optional-high-detail-background-model"></a>

In a High Detail copy, **Background removal model** can select U2Net or BiRefNet. U2Net remains the default for older saved recipes. BiRefNet requires the supported GGUF/UltraTex combination and installed native CPU mask component; unsupported combinations are rejected. [Foreground preparation](GENERATION_REFERENCE_DIAGNOSTICS.md)

<a id="historical-native-recipes"></a>

## Historical recipes and existing models

Retired High Detail (Props), High Detail · Characters, HD Master, Game - Default and standalone single-image Game Asset jobs keep their recorded settings and outputs. The deferred Pixal3D ComfyUI jobs also remain available for inspection. Current profile names do not rewrite historical job names, recipes or personal profile labels.

Completed native models can still use **Texture Projection**, compatible **Finishing board** operations, **Game Copy from HD** and **HD Master Finishing** when the required source cache is retained. **Orientation & ground** can make an oriented static copy while preserving topology, UVs and embedded images; rotating a model does not repair local shape defects. [HD Master Finishing](WTIVO.md#hd-master-finishing)

## Linux Pixal3D and Character Part

The restored native Pixal3D catalogue has not been qualified on Linux. Its Windows native installation instructions should not be treated as a supported Linux install. Game Asset and Character Part also depend on WTiVo binaries currently supplied for Windows. [Hi3D Linux preview](COMFY_HI3D.md#linux-source-preview) · [Direct3D Linux component](DIRECT3D_V3.md#linux-component)

<a id="linux-pixal3d-development-staging"></a>

The source flags `--with-pixal-comfy` and `--with-pixal-comfy-hd` provision the deferred ComfyUI Pixal3D implementations, not the restored native catalogue. They remain development paths; their presence does not establish readiness of an active native profile. The earlier `pixal3d_setup.py --prepare-linux-runtime` stages only the standalone source and dependency overlay, without model weights or a capability receipt. Do not infer end-to-end Linux support from either staging path.
