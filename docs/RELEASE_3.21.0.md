# TRELLIS Studio 3.21.0

Studio adds four Direct3D V3 workflows, a four-view Pixal3D turnaround and a low-poly character-part workflow. Windows Setup now lets you choose the same generation profiles you see in Create. The twelve built-in profiles are available to Desktop and Server installations according to hardware, installed components and account permissions.

## Choosing a workflow

| Profile | References | Default output or purpose |
| --- | --- | --- |
| Direct3D V3 · Max Detail | Front colour and matching front clay | 1024 refinement, 500,000-triangle target, UltraTex 2K |
| Direct3D V3 · Multiview | Front, subject’s left, back and subject’s right | Four-view refinement up to 1024, 500,000-triangle target, UltraTex 2K |
| Direct3D V3 · Low Poly | Front colour and matching front clay | 20,000-triangle target, reduction before UVs and UltraTex baking |
| Direct3D V3 · Low VRAM | Front colour and matching front clay | 75,000-token refinement budget, 500,000-triangle target, UltraTex 2K |
| High Detail · Pixal3D Multi-view | Front plus one to three side or back views | 1024 geometry, GGUF detail pass, two-million-triangle target and UltraTex 2K |
| Game Asset · Pixal3D Multi-view | Front plus one to three side or back views | 12,000-triangle target, baked normals and UltraTex 2K |
| High Detail · Pixal3D Four-view turnaround | Four orthogonal views, separately or in a horizontal sheet | 512-to-1536 geometry cascade, 700,000-triangle target and UltraTex 4K |
| Game Asset · Character Part | One isolated head, garment or limb | One textured part with baked normals. The head starts at 4,500 triangles. Export parts for assembly in Blender. |
| High Detail · Hi3D 1024 / High Detail · Hi3D 1536 | One colour reference | Two dense Hi3D profiles with UltraTex 2K by default |
| Low Poly · Hi3D | One colour reference | 12,000-triangle target with baked normals. Requires Blender and administrator access on Server. |
| High Detail | One front reference | Studio’s native GGUF profile with a two-million-triangle default target |

For the three paired Direct3D profiles, the colour image supplies the coarse shape and guides UltraTex. The clay image guides geometry refinement. Use the same camera, pose, scale and framing for both images. A matte grey render should show raised features and openings while dropping painted markings. Direct3D Multiview takes four colour images and uses the front image for texture. Open **User guide** in Studio for an illustrated example with two downloadable images. [Direct3D inputs and measurements](https://github.com/yoslo59/TRELLIS-Studio/blob/v3.21.0/docs/DIRECT3D_V3.md)

## Graphs and saved recipes

**Open workflow graph** shows the source nodes, groups, ports and connections as native Studio cards. It also shows alternatives present in the original workflows. Follow the active stage during a job, inspect its recorded previews and expand editable cards to change supported settings. The eleven PixelArtistry-based profiles run operators in Studio’s embedded ComfyUI engine. Studio binds the chosen branches and supplies uploaded images. The separate Qwen image editors are optional external preparation workflows.

Both existing Pixal3D Multi-view profile IDs are retained and now use the embedded engine. **Start with a goal** lists the profiles that match your task and input views. Compatible personal copies stay available. Historical jobs retain their settings and outputs. To generate again from a retired profile, select a current profile. [Profile guide](https://github.com/yoslo59/TRELLIS-Studio/blob/v3.21.0/docs/NATIVE_PROFILES.md)

## Windows Setup and upgrades

Use the x64 Setup for either Desktop or Server. Leave generation profiles unchecked for a Workshop installation, or check the profiles you intend to run. Setup resolves shared dependencies and verifies compatible files already on disk. Selecting a game workflow does not select an unrelated single-image model. Separate tools such as animation, rigging and optional Workshop refinements retain their own choices.

Setup asks for the agreements needed by your selection and compares recorded acceptance with the current terms. Direct3D’s DINOv3 ViT-H+ encoder is available from the public Studio model repository. The embedded UltraTex workflows use FLUX.2 Klein Base 9B under its non-commercial terms. [Model repository](https://huggingface.co/Yoslo59/TRELLIS-Studio-models) · [Bundled FLUX terms](https://github.com/yoslo59/TRELLIS-Studio/blob/v3.21.0/licenses/FLUX.2-klein-base-9B-LICENSE.md)

To upgrade from **3.20.0**, let active jobs finish, close Studio from the tray and run Setup into the same installation folder. Review the profile choices before continuing. Setup keeps your collection, saved recipes, settings and installed weights. A deselected profile does not trigger deletion. Use **Components** or **Repair or resume components** to add or repair a profile later. The Windows executable is unsigned. Compare its SHA-256 with the attached `SHA256SUMS.txt`. [Windows installation guide](https://github.com/yoslo59/TRELLIS-Studio/blob/v3.21.0/docs/WINDOWS_SETUP.md)

## API and MCP migration

Image generation now requires an explicit `profile_id`. REST clients can read `GET /api/v1/profiles`. MCP clients can call `list_profiles` and pass `recipe.profile_id` to `queue_generation` or `queue_multiview_generation`. For paired Direct3D inputs, upload the colour and clay images separately, then provide `upload_id` and `clay_upload_id`. The browser’s startup preference is independent of automation. [REST API](https://github.com/yoslo59/TRELLIS-Studio/blob/v3.21.0/docs/API.md) · [MCP guide](https://github.com/yoslo59/TRELLIS-Studio/blob/v3.21.0/docs/MCP.md)

## Linux and qualification

The tagged source includes the Ubuntu 24.04 x86_64 preview installer. Use `--with-hi3d` for Hi3D, `--with-direct3d` for Direct3D V3, `--with-pixal-comfy` for Four-view turnaround and `--with-pixal-comfy-hd` to include High Detail · Pixal3D Multi-view. Game Asset · Pixal3D Multi-view and Character Part currently require the Windows WTiVo binaries. [Linux prerequisites and commands](https://github.com/yoslo59/TRELLIS-Studio/blob/v3.21.0/INSTALLATION.md#linux-native-nvidia)

All four Direct3D profiles produced textured GLBs on a 12 GiB RTX 4070 Ti using the same radio workstation subject. The corrected Low Poly mesh exported with 19,996 triangles and a 2K atlas. Physical 8 GiB cards still need qualification. End-to-end visual qualification of the migrated Pixal3D and Character Part workflows and native Linux GPU qualification are still pending. [Direct3D results and limitations](https://github.com/yoslo59/TRELLIS-Studio/blob/v3.21.0/docs/DIRECT3D_V3.md#windows-qualification) · [Changes since 3.20.0](https://github.com/yoslo59/TRELLIS-Studio/compare/v3.20.0...v3.21.0)
