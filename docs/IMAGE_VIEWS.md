# Generate reference views

Multi-view profiles offer **Generate views** beside their source references. Load the front reference first. Studio uses the current side-view angle to create separate left, back and right images. Profiles with four orthogonal inputs use 90 degrees.

The generated images open in an **optional review** with the original reference. No view is selected by default. Select the views you want and choose **Use selected views** to place them in the corresponding reference slots. A selected view replaces the image currently in that slot; unselected references and the original front stay in place. Closing the review keeps the results available to reopen during the current page session.

These are inferred image edits. Check actual viewing directions, proportions, pose and asymmetric details before using them. Unseen parts are invented; a requested camera angle is not a measured angle. The tool does not guarantee a rigid, geometrically consistent turntable or improved reconstruction.

Replacing the front, changing the profile or angle, or editing the reference slots invalidates a pending request or review. A late result cannot overwrite a newer input. Generation is cancellable and shares Studio's normal compute queue. The 3D generation remains a separate action.

## Runtime and storage

The operation reuses the installed native texture component's FLUX.2 Klein Base 9B Q4, Qwen3 8B text encoder and base FLUX2 VAE. It does not download weights, apply texture LoRAs or use the foreground texture decoder. The existing [FLUX Non-Commercial license](https://huggingface.co/black-forest-labs/FLUX.2-klein-base-9B/blob/8e4154e4c94c6eb08644d0761d404e1c28d325c2/LICENSE.md) remains applicable.

Each batch uses one shared model load and three independent edits of the same original reference, with 25 Euler steps, guidance 4 and seed 12345. Inputs preserve their oriented proportions with centered gray margins at 768 pixels. Each result is 768 by 768 pixels; the frontal alpha mask is not copied onto new viewpoints.

On Server, one complete batch reserves the usual generation credit, consumed on success and returned after failure or cancellation. The button displays the applicable cost. Desktop has no credit charge. The images belong to the requesting account, do not create 3D library cards, and expire from temporary storage after 24 hours. Images already validated into the form can be submitted as normal references.

## HTTP interface

Server routes require an authenticated account and use the same private workspace and queue as other operations. Desktop exposes the corresponding local routes.

| Route | Purpose |
| --- | --- |
| `GET /api/image-views/options` | Availability, recipe, cost and limits |
| `POST /api/image-views` | Multipart image, source hash/token and side angle; enqueue a batch |
| `GET /api/image-views/{id}` | State, progress and completed view descriptors |
| `GET /api/image-views/{id}/image/{role}` | Verified PNG for a completed, owned batch |
| `POST /api/image-views/{id}/cancel` | Cancel only that batch |

Downloads bind to the original source hash. Clients also verify each output hash and match the original file, current profile, angle and reference state before offering or applying results. A batch publishes only after all three views succeed.
