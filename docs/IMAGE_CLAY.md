# Clay references from an image

Profiles that request a color/clay pair show **Generate clay** below the **Clay reference** slot. Load the colored front image, generate its clay reference, then use **View clay** to compare both images. The completed image fills the clay slot; the color source is kept. Manual clay uploads remain available.

Generation runs in Studio's existing computation queue and supports cancellation. Replacing the color source invalidates a generated clay reference. A late result cannot replace a newer color image or a manually replaced clay image. Changing to a profile without a clay slot also discards the pending request.

This is an experimental image edit. Check the framing, pose, silhouette and small parts before generating a 3D model: chains, fingers, openings and surface details can be changed by the image model. A clay image is not a verified reconstruction or a guarantee of better 3D geometry.

## Runtime and recipe

The tool reuses the installed native texture component's FLUX.2 Klein Base 9B Q4_0 weights, Qwen3 8B text encoder and base FLUX2 VAE. It does not download additional weights, apply UltraTex's texture LoRAs or use its foreground texture decoder. The existing [FLUX Non-Commercial license](https://huggingface.co/black-forest-labs/FLUX.2-klein-base-9B/blob/8e4154e4c94c6eb08644d0761d404e1c28d325c2/LICENSE.md) still applies.

The initial recipe uses 25 Euler steps, guidance 4 and seed 12345. The longest side is processed at 1024 pixels, with temporary padding to the model's grid. The output restores the oriented source dimensions and alpha channel. Regenerating the same source uses the same recipe; it does not select a new random variation.

Desktop and Server use the same engine and input/result checks. On Server, a clay request reserves one generation credit, consumed on success and returned after failure or cancellation, following the normal queue accounting. The button displays that cost. Image operations are private to the account and do not create a 3D library card. Temporary reference operations expire after 24 hours; their images are not a permanent personal library. An image already loaded into the form can still be submitted normally with its model generation.

## HTTP interface

The UI uses the following authenticated routes on Server; Desktop exposes the same routes locally:

| Route | Purpose |
| --- | --- |
| `GET /api/image-clay/options` | Availability, recipe, limits and credit cost |
| `POST /api/image-clay` | Multipart `image`, `source_sha256` and `source_token`; create an asynchronous request |
| `GET /api/image-clay/{id}` | State, stage, progress and source identity; completed requests include `image_url` and `output_sha256` |
| `GET /api/image-clay/{id}/image` | Download the verified PNG for an owned completed request |
| `POST /api/image-clay/{id}/cancel` | Cancel only that request |

Clients must match the returned source hash and token against the image still selected, and verify the downloaded output hash before replacing a reference. Image payloads follow the advertised limits in `/options`. No model installation or license acceptance is performed by these routes.
