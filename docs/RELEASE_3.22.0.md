# TRELLIS Studio 3.22.0

Studio can now prepare clay references and additional views directly from the image loaded in Create. Choose the generation profile first: the source section shows its required inputs and the available preparation tools.

## Generate a clay reference

Profiles that need a colour/clay pair offer **Generate clay** below the clay slot. Load the colour reference, generate a neutral clay image, then use **View clay** to compare it with the original. The result fills the clay slot while keeping the colour source. You can still supply your own clay render.

![The Generate clay action beside the source image in Studio](screenshots/reference-clay-3.22.0.png)

*Clay preparation is available where the selected profile needs it. This capture illustrates the input and action; it does not claim that a clay image is a measured reconstruction.*

The progress display follows Studio's design and reports the current stage. You can cancel preparation without starting a 3D generation. [Clay guide and HTTP interface](IMAGE_CLAY.md)

![Original image and a generated clay reference](screenshots/reference-clay-result-3.22.0.png)

*An actual FLUX clay edit from the illustrated reference. Compare the source and result before using the pair for geometry.*

## Generate and review additional views

Multi-view profiles offer **Generate views** from the original front reference. Studio generates separate left, back and right candidates using the selected side angle. Profiles that require orthogonal references use 90°.

![Review generated reference views and select which ones to use](screenshots/reference-views-review-3.22.0.png)

*The original front and generated candidates appear together. This capture shows three manually selected views; the preview initially opens with none selected.*

Enlarge the candidates, select the useful views and press **Use selected views**. Only selected slots are replaced. The front and unselected references remain intact. Closing the preview keeps it available to reopen during the current page session. Generating the 3D model remains a separate action. [Reference-view guide and HTTP interface](IMAGE_VIEWS.md)

Both image tools reuse Studio's installed native FLUX.2 Klein Base 9B texture weights, Qwen3 text encoder and base VAE. They do not download another image-editing model. The FLUX non-commercial terms continue to apply. On Server, each successful clay request or complete three-view batch consumes one generation credit; failure or cancellation returns the reservation. These temporary image operations do not create 3D library cards and expire after 24 hours.

Generated references remain image-model interpretations. Check pose, framing, viewing direction, openings and asymmetric details. Hidden surfaces are inferred, and requested camera angles are not measured calibration. Fine details can change. Matching references can help a workflow, but their generation does not guarantee consistent geometry or better 3D results.

## Clearer profiles and restored native Pixal3D

The twelve built-ins follow **quality or purpose · engine · variant**, with the current triangle target or dense-mesh status added by the selector. Examples include **High Detail · Hi3D · 1024**, **High Detail · Direct3D V3 · Multi-view**, **Low Poly · Direct3D V3** and **Game Asset · TRELLIS.2 · Character Part**.

The three Pixal3D multi-view entries return to their native Studio paths. High Detail uses native geometry refinement and UltraTex; Game Asset uses native finishing and normal baking. The experimental Four-view turnaround uses native 1536 geometry, a two-million-triangle target and UltraTex 4K. Their built-in IDs are unchanged. The recent ComfyUI replacements are deferred. Historical jobs retain their recorded settings, outputs and graphs; reusing references from those jobs selects the current native recipe with an explicit notice. Compatible native personal copies remain available. Direct3D, Hi3D and Character Part retain their generation paths. [Current profile reference](NATIVE_PROFILES.md)

Profile selection now appears before source images. Duplicate descriptions and decorative contributor prefixes have been removed from the form and graph labels; attribution remains in the repository. The Components dialog handles slow inventories without getting stuck in an empty loading state. Numeric choices accept the equivalent values serialized by the browser, and binary ComfyUI progress messages no longer cause the node-progress callback to fail.

## Windows Setup and updating

The x64 Setup supports Desktop and Server and retains the same twelve profile choices. Native Pixal3D selections provision their native dependencies. Direct3D selections also prepare the native image-editing runtime needed by the clay and view tools. Existing compatible checkpoints are verified and reused. An existing native UltraTex installation already supplies all three image-editor weights. Direct3D alone shares the backbone and VAE, but uses a different text-encoder quantization for its materials; Setup obtains the pinned Q4 editor encoder if absent (5.03 GB / 4.68 GiB). No weights are downloaded when an image button is pressed.

Let active jobs finish, close Desktop or stop Server, then run Setup in the existing installation folder. Review your generation-profile choices and model agreements. Existing accounts, collections, recipes, settings and weights are retained. The executable is unsigned; verify it against the attached **SHA256SUMS.txt**. [Windows installation and repair](WINDOWS_SETUP.md)

[Changes since 3.21.0](https://github.com/yoslo59/TRELLIS-Studio/compare/v3.21.0...v3.22.0)
