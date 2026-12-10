# Game Asset · Character Part

Select **Game Asset · Character Part** in Create and upload a front view of one isolated head, garment or limb. Keep its silhouette, including any collar, cuff or hair intended to cover the seam. Each job produces one textured GLB. Set the height to the size of that part in metres, then check its fit against the body in Blender.

The recipe follows the TRELLIS.2 branch of PixelArtistry workflow 08. BiRefNet prepares the reference. TRELLIS.2 upsamples to 1024, QuadDC reconstructs at 1024 and WTiVo uses 1024 for its input and final grids. LODTailor makes a dense donor followed by a low-poly target. PEC unwraps the low mesh and Bake Forger transfers the donor normals. UltraTex generates 12 albedo views and 6 metallic/roughness views at 1024 and bakes them onto the existing 2048 atlas. Studio uses the installed Game Asset components and their existing model files. [Upstream workflow and settings](https://github.com/pixelartistry/PixelArtistry-Split-Character/tree/422748f89fbe3c77a024c9599e750fdda43508d3)

The default 4,500-triangle target is the head setting saved in workflow 08. For a different part, edit the game-mesh LODTailor target in the graph and save a personal recipe. The upstream example uses these settings.

| Subject | Target triangles | Relative voxel size on the low mesh | Upsample / QuadDC / WTiVo grids |
| --- | ---: | ---: | ---: |
| Head | 4,500 | 0.005 | 1024 |
| Clothing | 2,000 | 0.005 | 1024 |
| One arm or lower leg | 2,200 | 0.005 | 1024 |
| Full body | 9,000 | 0.0015 | 1536 |

These are reduction targets. Separate generation gives each part its own texture atlas and scale. The total triangle count, material count and draw calls depend on the parts retained after assembly.

PixelArtistry publishes the workflow under MIT and supplies the example character images for trying it. Studio uses its native Game Asset implementation. Its UltraTex component uses FLUX.2 Klein 9B. The bundled agreement covers non-commercial, non-production model use and sets separate terms for generated outputs in section 2(d). [Workflow licence and example images](https://github.com/pixelartistry/PixelArtistry-Split-Character/blob/422748f89fbe3c77a024c9599e750fdda43508d3/README.md#license) · [Bundled FLUX terms](../licenses/FLUX.2-klein-base-9B-LICENSE.md)

## Preparing the images

Workflow 07 edits one supplied crop into an isolated frontal view. Workflow 07b loads a single full character and applies five edits for the body, head, garment, arm and leg. Four fixed rectangles select the limbs, head and garment of the example cyclops. Each crop and text instruction needs adjustment for another character. The body edit uses the whole image. Both graphs run 25 Euler sampling steps and save PNGs. The 3D profile accepts these PNGs or part images prepared by an artist. [Upstream graphs](https://github.com/pixelartistry/PixelArtistry-Split-Character/tree/422748f89fbe3c77a024c9599e750fdda43508d3/workflows)

Those two image editors require the Qwen Image 2.1 diffusion checkpoint, Qwen3-VL text encoder and Qwen Image VAE. Their three published files total 17.28 GB. The Qwen research license covers research or evaluation and calls for a separate license for commercial use. These weights are optional external image-preparation dependencies. The Studio profile starts with a prepared PNG and uses its existing TRELLIS.2 and UltraTex components. [Model files](https://huggingface.co/Comfy-Org/Qwen-Image-2.1/tree/aacf31a6d48e707f352ecba714cee0680da3479b) · [Qwen research license](https://huggingface.co/Qwen/Qwen-Image-2.1/blob/main/LICENSE)

## Assembling the GLBs

Use the full-body image and a front orthographic camera to align each attachment. Match scale and orientation, remove overlapping geometry, close exposed openings and place seams inside collars or clothing. Mirror limbs only when their shape and material suit both sides. Inspect seams from behind and in profile. The upstream method uses Blender for these artist decisions. Rigging, skin weights and engine-specific performance checks follow assembly. [Upstream assembly example](https://github.com/pixelartistry/PixelArtistry-Split-Character/blob/422748f89fbe3c77a024c9599e750fdda43508d3/README.md#3-assemble-in-blender)

## Tested head

Studio reconstructed the published cyclops head on a Windows RTX 4070 Ti with 12 GB of VRAM. TRELLIS.2 decoded 18,031,684 triangles. Finishing resumed from that saved surface and its foreground mask after correcting the isolated test configuration. The final GLB has 4,353 triangles, UVs and three embedded 2048 × 2048 maps for base color, metallic/roughness and normals. The graph produced 13 previews across eight stages. The eye, forehead scar, tusks and beard remain visible in the textured front render. The iris appears paler and the low-poly beard groups individual strands into larger shapes. The 27.79 MB GLB includes a 21.71 MB baked normal PNG. This test covered a single static head. [Upstream test input](https://github.com/pixelartistry/PixelArtistry-Split-Character/blob/422748f89fbe3c77a024c9599e750fdda43508d3/examples/parts/head.png)
