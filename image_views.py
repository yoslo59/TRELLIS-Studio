"""Generate private candidate reference views with the installed FLUX weights.

Public readiness/input helpers are CPU-only. Generation belongs in Studio's
scheduled isolated worker. Candidates never replace the supplied reference.
"""
from __future__ import annotations

from dataclasses import dataclass
import gc
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import TYPE_CHECKING

import image_clay as base

if TYPE_CHECKING:
    from PIL import Image

METHOD = base.METHOD
RECIPE_VERSION = 2
STEPS = 25
GUIDANCE = 4.0
DEFAULT_SEED = 12345
RESOLUTION = 768
SIDE_ANGLES = (40, 90)
ROLES = ('left', 'back', 'right')
MAX_SOURCE_BYTES = base.MAX_SOURCE_BYTES
MAX_SOURCE_PIXELS = base.MAX_SOURCE_PIXELS
MIN_SOURCE_EDGE = base.MIN_SOURCE_EDGE
MAX_ASPECT_RATIO = base.MAX_ASPECT_RATIO
MIN_FREE_RAM = 5 * 1024**3
LICENSE = base.LICENSE
LICENSE_URL = base.LICENSE_URL
BACKGROUND = (128, 128, 128)

# The generic camera/attachment recipe accepted in the local comparison. There
# are no subject names, object classes, accessories or source colors in it.
COMMON_PROMPT = (
    'Exactly the same subject or assembly as the reference. Treat the reference camera as FRONT, azimuth 0 degrees. '
    'Move only the camera around one FIXED three-dimensional assembly. '
    'Keep geometry, proportions, pose, articulation, component identities and relative positions unchanged. '
    'Every asymmetric detail stays on the SAME PHYSICAL SIDE of the subject, regardless of its position in the new image. '
    'Each attachment or carried item stays on its ORIGINAL hand, limb, support or mounting point, '
    'with the original grip and relative orientation. If hands exist, each hand keeps its original item. '
    'Never transfer an item to another hand or support. Never mirror, flip, swap sides, duplicate, delete or rearrange parts. '
    'Do not copy the near side to invent the far side. '
    'Allow natural self-occlusion: far-side parts may be partially or completely hidden behind other parts. '
    'Never move, spread or rotate a part, or bring it to the near side, merely to make it visible. '
    'Preserve source identity, colors, materials, surface markings and style. '
    'Infer newly exposed surfaces consistently with the visible construction. '
    'Same camera height, distance, focal length, level horizon and projected subject scale. '
    'Fit the complete projected assembly inside the frame with a small margin. '
    'Neutral dark-gray studio background and soft diffuse lighting. '
    'One subject or assembly, one view, no sheet, text, labels or watermark. '
)
VIEWS_90 = {
    'left': "Target camera: LEFT side, +90 degrees from reference FRONT. The assembly's original front-facing direction now points toward the LEFT edge of this image. Strict side view, not three-quarter. ",
    'back': 'Target camera: BACK, 180 degrees opposite reference FRONT. Look straight toward the rear. Original front-facing surfaces are naturally occluded, not reproduced on the back. Strict rear view, not three-quarter. ',
    'right': "Target camera: RIGHT side, -90 degrees from reference FRONT. The assembly's original front-facing direction now points toward the RIGHT edge of this image. Strict side view, not three-quarter. ",
}


def _check_cancelled(cancelled):
    if cancelled():
        raise InterruptedError('Reference view generation was cancelled.')


def _readable(error):
    return str(error).replace('Clay', 'Reference view').replace('clay', 'reference view')


def _ordinary(path, *, directory=False):
    try:
        return base._ordinary(path, directory=directory)
    except ValueError as error:
        raise ValueError(_readable(error)) from error


def _snapshot(path, cancelled):
    try:
        return base._snapshot(path, cancelled)
    except ValueError as error:
        raise ValueError('The source image changed or is unavailable. Generate views from the current image.') from error


def worker_python(runtime_root):
    try:
        return base.worker_python(runtime_root)
    except ValueError as error:
        raise ValueError(_readable(error)) from error


def _runtime_spec(runtime_root, **options):
    try:
        return base._runtime_spec(runtime_root, **options)
    except ValueError as error:
        raise ValueError(_readable(error)) from error


def _angle(side_angle):
    if type(side_angle) is not int or side_angle not in SIDE_ANGLES:
        raise ValueError('Choose a reference side angle of 40 or 90 degrees.')
    return side_angle


def prompts_for(side_angle=90):
    """Return the content-independent instructions for the requested cameras."""
    angle = _angle(side_angle)
    views = dict(VIEWS_90)
    if angle == 40:
        for role, sign in (('left', '+'), ('right', '-')):
            direction = role.upper()
            views[role] = (f'Target camera: {direction} side, {sign}40 degrees from reference FRONT. '
                           f'Turn the camera 40 degrees toward the subject\'s physical {direction} side. '
                           'Three-quarter view at 40 degrees, not a strict side profile. ')
    return {role: 'Generate one image of the complete subject or assembly. ' + views[role] + COMMON_PROMPT
            for role in ROLES}


def availability(runtime_root):
    """Read installed pins without importing Pillow, Torch or creating CUDA."""
    report = dict(available=False, reason='', method=METHOD, recipe_version=RECIPE_VERSION,
                  steps=STEPS, guidance=GUIDANCE, seed=DEFAULT_SEED, output_resolution=RESOLUTION,
                  side_angles=list(SIDE_ANGLES), roles=list(ROLES), min_free_ram_bytes=MIN_FREE_RAM,
                  max_source_bytes=MAX_SOURCE_BYTES, max_source_pixels=MAX_SOURCE_PIXELS,
                  min_source_edge=MIN_SOURCE_EDGE, max_aspect_ratio=MAX_ASPECT_RATIO,
                  license=LICENSE, license_url=LICENSE_URL)
    try:
        worker_python(runtime_root)
        _runtime_spec(runtime_root)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        report['reason'] = str(error) if isinstance(error, (ValueError, RuntimeError)) else (
            'Install the native UltraTex texture component to generate reference views.')
    else:
        report['available'] = True
    return report


@dataclass
class PreparedSource:
    image: Image.Image
    original_size: tuple
    content_box: tuple
    alpha_composited: bool


def prepare_source(source):
    """Preserve proportions and source framing on a square 768-pixel canvas."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    source = _ordinary(Path(source))
    if not 0 < source.stat().st_size <= MAX_SOURCE_BYTES:
        raise ValueError('Source images must be nonempty and at most 25 MB.')
    try:
        with Image.open(source) as opened:
            if opened.format not in ('PNG', 'JPEG', 'WEBP') or getattr(opened, 'n_frames', 1) != 1:
                raise ValueError('Choose a still PNG, JPEG or WebP image.')
            width, height = opened.size
            if width * height > MAX_SOURCE_PIXELS or min(width, height) < MIN_SOURCE_EDGE:
                raise ValueError('Source images need at least 16 pixels per side and at most 40 megapixels.')
            if max(width, height) / min(width, height) > MAX_ASPECT_RATIO:
                raise ValueError('Source images support aspect ratios up to 8:1.')
            original = ImageOps.exif_transpose(opened).convert('RGBA')
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError('The reference image could not be read.') from error
    alpha = original.getchannel('A')
    if alpha.getextrema()[1] == 0:
        raise ValueError('Choose a source image with a visible subject.')
    composited = Image.new('RGBA', original.size, (*BACKGROUND, 255))
    composited.alpha_composite(original)
    fitted = ImageOps.contain(composited.convert('RGB'), (RESOLUTION, RESOLUTION), Image.Resampling.LANCZOS)
    left, top = ((RESOLUTION - edge) // 2 for edge in fitted.size)
    canvas = Image.new('RGB', (RESOLUTION, RESOLUTION), BACKGROUND)
    canvas.paste(fitted, (left, top))
    return PreparedSource(canvas, original.size, (left, top, left + fitted.width, top + fitted.height),
                          alpha.getextrema()[0] < 255)


def _sample(backend, model, reference, text, negative, seed, checkpoint):
    """The qualified Euler/CFG sampler, independently anchored to the front."""
    torch, device, dtype = backend.torch, reference.device, backend.torch.bfloat16
    height, width = reference.shape[-2:]
    count = height * width
    reference = reference.flatten(2).transpose(1, 2).to(dtype)
    positions = torch.cat((base._image_ids(torch, height, width, 0, device),
                           base._image_ids(torch, height, width, 10, device)), dim=1)
    generator = torch.Generator(device='cpu').manual_seed(seed)
    current = torch.randn((1, 128, height, width), generator=generator, dtype=torch.float32)
    current = current.flatten(2).transpose(1, 2).to(device)
    text, negative = text.to(device, dtype), negative.to(device, dtype)
    text_ids = torch.zeros((1, text.shape[1], 4), device=device)
    text_ids[..., 3] = torch.arange(text.shape[1], device=device)
    negative_ids = torch.zeros((1, negative.shape[1], 4), device=device)
    negative_ids[..., 3] = torch.arange(negative.shape[1], device=device)
    schedule = base.diffusion_schedule(STEPS, count)
    for index, (now, following) in enumerate(zip(schedule[:-1], schedule[1:]), 1):
        checkpoint(index)
        values = torch.cat((current.to(dtype), reference), dim=1)
        step = torch.full((1,), now, device=device, dtype=dtype)
        positive = model(values, positions, step, text, text_ids, None)[:, :count].float()
        checkpoint(index)
        empty = model(values, positions, step, negative, negative_ids, None)[:, :count].float()
        current = current + (following - now) * (empty + GUIDANCE * (positive - empty))
        del values, positive, empty
    return current.transpose(1, 2).reshape(1, 128, height, width).cpu()


def _generate_pixels(prepared, spec, side_angle, seed, progress, cancelled):
    from PIL import Image

    backend = base._load_backend(spec)
    torch, models = backend.torch, backend.models
    torch.set_num_threads(4)
    if not torch.cuda.is_available():
        raise ValueError('Reference view generation requires the installed CUDA texture runtime.')
    device, dtype = torch.device('cuda:0'), torch.bfloat16
    timings, images = {}, {}

    def checkpoint(message=None, percentage=None):
        _check_cancelled(cancelled)
        if backend.psutil.virtual_memory().available < MIN_FREE_RAM:
            raise ValueError('Reference view generation needs at least 5 GB of free system memory.')
        if message is not None:
            progress(message, round(percentage, 1))

    def timed(name, start):
        torch.cuda.synchronize()
        timings[name] = round(perf_counter() - start, 3)

    checkpoint('Loading the local reference-view text encoder', 4)
    torch.cuda.init()
    torch.cuda.reset_peak_memory_stats(device)
    try:
        with torch.inference_mode():
            start = perf_counter()
            encoder, embedding = models.load_qwen_text(spec.assets, backend.dequant, device=device,
                                                       dtype=torch.float32)
            timed('text_encoder_load', start)
            start = perf_counter()
            texts = {}
            for index, (role, prompt) in enumerate((('negative', ''), *prompts_for(side_angle).items())):
                checkpoint('Encoding the reference-view instructions', 6 + index)
                tokens = models.text_prompt_tokens(prompt, spec.runtime / 'tokenizer')
                texts[role] = models.encode_qwen_clip(encoder, embedding, tokens, device=device,
                                                     dtype=torch.float32).cpu()
            timed('text_encoding', start)
            del encoder, embedding
            gc.collect()
            torch.cuda.empty_cache()
            checkpoint('Encoding the original reference image', 11)
            start = perf_counter()
            vae = base._load_base_vae(backend, spec.assets).to(device)
            pixels = torch.from_numpy(backend.np.asarray(prepared.image, dtype=backend.np.float32) / 255)[None]
            reference = vae.encode(pixels.to(device)).cpu()
            del pixels
            vae.to('cpu')
            torch.cuda.empty_cache()
            timed('reference_encoding', start)
            checkpoint('Loading the local reference-view generator', 13)
            start = perf_counter()
            model = models.load_klein_gguf(spec.assets, backend.flux_source, backend.dequant, None,
                                           device=device, dtype=dtype, token_chunk=4096)
            if any(getattr(module, 'adapter', None) is not None for module in model.modules()):
                raise ValueError('The reference-view generator unexpectedly loaded a texture adapter.')
            backend.flux_source._SPARSE_ATTENTION = None
            timed('backbone_load', start)
            for view_index, role in enumerate(ROLES):
                base_progress = 14 + view_index * 27
                def sample_progress(step):
                    checkpoint(f'Creating {role} reference ({step}/{STEPS})',
                               base_progress + 24 * (step - 1) / STEPS)
                start = perf_counter()
                latent = _sample(backend, model, reference.to(device, dtype), texts[role], texts['negative'],
                                 seed, sample_progress)
                timed(role + '_sampling', start)
                checkpoint('Decoding the ' + role + ' reference', base_progress + 25)
                start = perf_counter()
                pixels = vae.to(device).decode(latent.to(device, dtype))[0].cpu().float().numpy()
                images[role] = Image.fromarray(backend.np.uint8(backend.np.clip(pixels * 255 + .5, 0, 255)))
                vae.to('cpu')
                del pixels, latent
                gc.collect()
                torch.cuda.empty_cache()
                timed(role + '_decoding', start)
            del model, reference, texts, vae
            gc.collect()
            torch.cuda.empty_cache()
            return images, dict(timings_seconds=timings,
                                peak_cuda_allocated_bytes=torch.cuda.max_memory_allocated(device),
                                peak_cuda_reserved_bytes=torch.cuda.max_memory_reserved(device))
    except torch.cuda.OutOfMemoryError as error:
        raise ValueError('Reference view generation exceeded the available GPU memory.') from error
    finally:
        gc.collect()
        torch.cuda.empty_cache()


def generate_views(source, output_dir, *, runtime_root, side_angle=90, seed=DEFAULT_SEED,
                   progress=None, cancelled=None):
    """Create all three candidate PNGs, or leave no output from this attempt."""
    progress, cancelled = progress or (lambda *_: None), cancelled or (lambda: False)
    _check_cancelled(cancelled)
    side_angle = _angle(side_angle)
    if type(seed) is not int or not 0 <= seed <= 2147483647:
        raise ValueError('Choose a reference-view seed between 0 and 2147483647.')
    source = _ordinary(Path(source))
    if not 0 < source.stat().st_size <= MAX_SOURCE_BYTES:
        raise ValueError('Source images must be nonempty and at most 25 MB.')
    output_dir = _ordinary(Path(output_dir), directory=True)
    targets = {role: output_dir / (role + '.png') for role in ROLES}
    if any(path.exists() or path.is_symlink() or path == source for path in targets.values()):
        raise ValueError('Reference-view outputs must be new files and preserve their source.')
    start = perf_counter()
    before = _snapshot(source, cancelled)
    prepared = prepare_source(source)
    progress('Checking the local reference-view generator', 2)
    spec = _runtime_spec(runtime_root, verify_weights=True, cancelled=cancelled)
    _check_cancelled(cancelled)
    work = output_dir / 'work'
    work.mkdir(exist_ok=True)
    _ordinary(work, directory=True)
    published = []
    try:
        with TemporaryDirectory(prefix='image-views-', dir=work) as temporary:
            images, details = _generate_pixels(prepared, spec, side_angle, seed, progress, cancelled)
            _check_cancelled(cancelled)
            if set(images) != set(ROLES):
                raise ValueError('The reference-view generator returned an incomplete set of images.')
            views = []
            azimuths = dict(left=side_angle, back=180, right=-side_angle)
            for role, target in targets.items():
                _check_cancelled(cancelled)
                image = images[role]
                if image.size != (RESOLUTION, RESOLUTION):
                    raise ValueError('The reference-view generator returned unexpected image dimensions.')
                candidate = Path(temporary) / target.name
                # Novel views cannot reuse the original front's silhouette mask.
                image.convert('RGB').save(candidate, format='PNG')
                if candidate.stat().st_size > MAX_SOURCE_BYTES:
                    raise ValueError('A generated view exceeds the 25 MB reference limit.')
                views.append(dict(role=role, filename=target.name, sha256=base._file_sha(candidate, cancelled),
                                  width=RESOLUTION, height=RESOLUTION, azimuth=azimuths[role]))
            if before != _snapshot(source, cancelled):
                raise ValueError('The source image changed while generating its reference views.')
            for role, target in targets.items():
                progress('Saving the ' + role + ' reference', 96 + len(published))
                _check_cancelled(cancelled)
                if target.exists() or target.is_symlink():
                    raise ValueError('A reference-view output file already exists.')
                # Exclusive creation also prevents an overwrite race on POSIX,
                # where rename would otherwise replace an existing target.
                with target.open('xb') as output:
                    published.append(target)
                    with (Path(temporary) / target.name).open('rb') as candidate:
                        shutil.copyfileobj(candidate, output, length=1024**2)
            progress('Reference views ready for review', 100)
            _check_cancelled(cancelled)
            if before != _snapshot(source, cancelled):
                raise ValueError('The source image changed while generating its reference views.')
        return dict(state='done', method=METHOD, recipe_version=RECIPE_VERSION, side_angle=side_angle,
                    seed=seed, steps=STEPS, guidance=GUIDANCE, resolution=RESOLUTION,
                    prompts=prompts_for(side_angle), negative_prompt='', sampler='euler',
                    scheduler='flux2_empirical', denoise=1.0, reference_position=10,
                    source_sha256=before[-1], source_unchanged=True, source_size=list(prepared.original_size),
                    processing_size=list(prepared.image.size), content_box=list(prepared.content_box),
                    alpha_composited=prepared.alpha_composited, alpha_restored=False,
                    adapters_applied=False, texture_decoder_applied=False, model_sha256=spec.hashes,
                    views=views, elapsed_seconds=round(perf_counter() - start, 3), **details)
    except Exception:
        for path in published:
            if not path.is_symlink():
                path.unlink(missing_ok=True)
        raise
