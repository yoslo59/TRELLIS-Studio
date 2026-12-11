"""Create a clay reference with the installed FLUX.2 image-editing weights.

The public helpers are CPU-only. ``generate_clay`` belongs in a scheduled,
isolated GPU worker; it never downloads components or replaces its source.
"""
from __future__ import annotations

from dataclasses import dataclass
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import TYPE_CHECKING
from types import SimpleNamespace

if TYPE_CHECKING:
    from PIL import Image

CODE_ROOT = Path(__file__).resolve().parent
METHOD = 'flux2_klein_base_9b_q4'
RECIPE_VERSION = 1
STEPS = 25
GUIDANCE = 4.0
DEFAULT_SEED = 12345
RESOLUTION = 1024
MAX_SOURCE_BYTES = 25 * 1024**2
MAX_SOURCE_PIXELS = 40_000_000
MIN_SOURCE_EDGE = 16
MAX_ASPECT_RATIO = 8
MIN_FREE_RAM = 2 * 1024**3
LICENSE = 'FLUX Non-Commercial License v2.1'
LICENSE_URL = ('https://huggingface.co/black-forest-labs/FLUX.2-klein-base-9B/'
               'blob/8e4154e4c94c6eb08644d0761d404e1c28d325c2/LICENSE.md')
MODEL_FILES = {
    'backbone': 'diffusion_models/flux-2-klein-base-9b-Q4_0.gguf',
    'text': 'text_encoders/Qwen3-8B-Q4_K_M.gguf',
    'vae': 'vae/flux2-vae.safetensors',
}
SOURCE_FILES = ('sources/autoencoder.py', 'sources/flux2.py', 'sources/gguf_dequant.py',
                'tokenizer/merges.txt', 'tokenizer/tokenizer_config.json', 'tokenizer/vocab.json')
PROMPT = (
    'Replace every material on the entire subject and all its visible parts and accessories '
    'with the same uniform neutral light gray matte clay. The result must look like an '
    'unpainted sculptural clay maquette of exactly this subject. Remove material colors, '
    'painted emblems, printed patterns, painted wear and metallic reflections. Retain the '
    'actual sculpted surface relief, folds, seams, grooves, openings and separate components. '
    'Preserve exactly the original full silhouette, proportions, pose, facial features if '
    'present, positions, thin parts and small details. Preserve the camera, perspective, '
    'framing, subject size, background and ground shadow. Do not add, remove, reshape, move, '
    'crop or replace any object. Only replace surface materials with uniform gray matte clay. '
    'Use soft neutral studio illumination to keep existing relief readable. No text or watermark.'
)


def _check_cancelled(cancelled):
    if cancelled():
        raise InterruptedError('Clay reference creation was cancelled.')


def _file_sha(path, cancelled=lambda: False):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(4 * 1024**2):
            _check_cancelled(cancelled)
            digest.update(block)
    return digest.hexdigest()


def _ordinary(path, *, directory=False):
    path = Path(path)
    if not path.is_absolute() or '..' in path.parts:
        raise ValueError('Use absolute local paths for clay references.')
    try:
        for parent in (path, *path.parents):
            info = parent.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('Clay references require ordinary local files and folders.')
        info = path.stat()
    except OSError as error:
        raise ValueError('The clay reference file or folder is not available.') from error
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid:
        raise ValueError('Clay references require ordinary local files and folders.')
    return path


def _snapshot(path, cancelled):
    path = _ordinary(path)
    info = path.stat()
    signature = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
    digest = _file_sha(path, cancelled)
    after = path.stat()
    if signature != (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
        raise ValueError('The source image changed while creating its clay reference.')
    return (*signature, digest)


@dataclass
class PreparedSource:
    image: Image.Image
    original_size: tuple
    content_box: tuple
    alpha: Image.Image | None


def prepare_source(source):
    """Keep the source framing; add only the margin needed by the 16-pixel grid."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    source = _ordinary(source)
    if not 0 < source.stat().st_size <= MAX_SOURCE_BYTES:
        raise ValueError('Clay source images must be nonempty and at most 25 MB.')
    try:
        with Image.open(source) as opened:
            if opened.format not in ('PNG', 'JPEG', 'WEBP') or getattr(opened, 'n_frames', 1) != 1:
                raise ValueError('Choose a still PNG, JPEG or WebP image.')
            width, height = opened.size
            if width * height > MAX_SOURCE_PIXELS or min(width, height) < MIN_SOURCE_EDGE:
                raise ValueError('Clay source images must have at least 16 pixels per side and at most 40 megapixels.')
            if max(width, height) / min(width, height) > MAX_ASPECT_RATIO:
                raise ValueError('Clay source images support aspect ratios up to 8:1.')
            oriented = ImageOps.exif_transpose(opened).convert('RGBA')
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError('The clay source image could not be read.') from error
    alpha = oriented.getchannel('A')
    if alpha.getextrema()[1] == 0:
        raise ValueError('Choose a source image with a visible subject.')
    transparent = alpha.getextrema()[0] < 255
    original_size = oriented.size
    background = Image.new('RGB', original_size, (74, 74, 74))
    background.paste(oriented, mask=alpha)
    scale = RESOLUTION / max(original_size)
    size = tuple(max(1, round(edge * scale)) for edge in original_size)
    resized = background.resize(size, Image.Resampling.LANCZOS)
    padded = tuple(math.ceil(edge / 16) * 16 for edge in size)
    left, top = ((padded[i] - size[i]) // 2 for i in range(2))
    canvas = Image.new('RGB', padded, (74, 74, 74))
    canvas.paste(resized, (left, top))
    return PreparedSource(canvas, original_size, (left, top, left + size[0], top + size[1]),
                          alpha if transparent else None)


def _runtime_spec(runtime_root, *, verify_weights=False, cancelled=lambda: False):
    from native_ultratex.dependencies import dependency_paths
    from studio_model_assets import model_asset_path

    root = Path(runtime_root).resolve()
    manifest = json.loads((CODE_ROOT / 'installer/native-ultratex-manifest.json').read_text(encoding='utf-8'))
    if manifest.get('schema') != 1:
        raise ValueError('The native texture component manifest is unsupported.')
    runtime = root / 'runtime/native-game-texture'
    source_pins = {entry['path']: entry for entry in manifest['source_files']}
    for relative in SOURCE_FILES:
        path, pin = runtime / relative, source_pins[relative]
        if (not path.is_file() or path.stat().st_size != pin['bytes']
                or _file_sha(path, cancelled) != pin['sha256']):
            raise ValueError('Repair the native UltraTex texture component to create clay references.')
    pins = {entry['path']: entry for entry in manifest['models']}
    assets, hashes = {}, {}
    for name, relative in MODEL_FILES.items():
        _check_cancelled(cancelled)
        path, pin = model_asset_path(root, 'native-ultratex', relative), pins[relative]
        if not path.is_file() or path.stat().st_size != pin['bytes']:
            raise ValueError('Install the native UltraTex texture component to create clay references.')
        if verify_weights and _file_sha(path, cancelled) != pin['sha256']:
            raise ValueError('Repair the native UltraTex texture weights to create clay references.')
        assets[name], hashes[relative] = path, pin['sha256']
    dependencies = dependency_paths(root)
    return SimpleNamespace(root=root, runtime=runtime, assets=SimpleNamespace(**assets),
                           hashes=hashes, sources=source_pins, dependencies=dependencies)


def worker_python(runtime_root):
    """Use the native texture interpreter, separately from the web app's venv."""
    environment = Path(runtime_root).resolve() / '.tools/wtivo/runtime'
    executable = environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    try:
        version = (environment / 'pyvenv.cfg').read_text(encoding='utf-8')
        if not executable.is_file() or not re.search(
                r'^\s*(?:version_info|version)\s*=\s*3\.12(?:\.|\s|$)', version, re.MULTILINE):
            raise ValueError('The clay generator needs the installed native Python 3.12 texture runtime.')
    except OSError as error:
        raise ValueError('Install the native GPU texture runtime to create clay references.') from error
    return executable


def availability(runtime_root):
    """Describe readiness without importing Torch or creating a CUDA context."""
    report = dict(available=False, reason='', method=METHOD, recipe_version=RECIPE_VERSION,
                  steps=STEPS, guidance=GUIDANCE, seed=DEFAULT_SEED, output_resolution=RESOLUTION,
                  max_source_bytes=MAX_SOURCE_BYTES, max_source_pixels=MAX_SOURCE_PIXELS,
                  min_source_edge=MIN_SOURCE_EDGE, max_aspect_ratio=MAX_ASPECT_RATIO,
                  license=LICENSE, license_url=LICENSE_URL)
    try:
        worker_python(runtime_root)
        _runtime_spec(runtime_root)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        report['reason'] = str(error) if isinstance(error, (ValueError, RuntimeError)) else (
            'Install the native UltraTex texture component to create clay references.')
    else:
        report['available'] = True
    return report


def _load_backend(spec):
    # This function is called only inside the isolated GPU operation process.
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1')
    sys.dont_write_bytecode = True
    sys.path[1:1] = [str(path) for path in spec.dependencies]
    import numpy as np
    import psutil
    import torch
    from safetensors import safe_open
    from native_ultratex import native_ultratex_models as models

    sources = {}
    for name, relative in (('vae', 'sources/autoencoder.py'), ('flux', 'sources/flux2.py'),
                           ('gguf', 'sources/gguf_dequant.py')):
        sources[name] = models.load_pinned_file('clay_' + name, spec.runtime / relative,
                                                spec.sources[relative]['sha256'])
    return SimpleNamespace(np=np, psutil=psutil, torch=torch, safe_open=safe_open, models=models,
                           vae_source=sources['vae'], flux_source=sources['flux'],
                           dequant=sources['gguf'].dequantize)


def _load_base_vae(backend, assets):
    """Load the unchanged FLUX VAE, excluding the UltraTex foreground decoder."""
    torch, models = backend.torch, backend.models
    with torch.device('meta'):
        vae = models.FluxTextureVAE(backend.vae_source)
    mapping = {}
    with backend.safe_open(assets.vae, framework='pt', device='cpu') as reader:
        for key in reader.keys():
            target, value = models.vae_key(key), reader.get_tensor(key)
            if re.search(r'\.attn_1\.(q|k|v|proj_out)\.weight$', target):
                value = value[..., None, None]
            mapping[target] = value.to(dtype=torch.bfloat16 if value.is_floating_point() else value.dtype)
    vae.load_state_dict(mapping, strict=True, assign=True)
    return vae.eval()


def diffusion_schedule(steps, sequence_length):
    """BFL FLUX.2 empirical time shift for Euler sampling (upstream sampling.py)."""
    if type(steps) is not int or steps < 1 or type(sequence_length) is not int or sequence_length < 1:
        raise ValueError('Use a positive diffusion step and token count.')
    m200 = .00016927 * sequence_length + .45666666
    if sequence_length > 4300:
        mu = m200
    else:
        m10 = 8.73809524e-05 * sequence_length + 1.89833333
        slope = (m200 - m10) / 190
        mu = slope * steps + m200 - 200 * slope
    factor = math.exp(mu)
    return [1.0, *(factor / (factor + 1 / (1 - index / steps) - 1)
                   for index in range(1, steps)), 0.0]


def _image_ids(torch, height, width, time, device):
    values = torch.cartesian_prod(torch.tensor([time]), torch.arange(height),
                                 torch.arange(width), torch.tensor([0]))
    return values[None].to(device=device, dtype=torch.float32)


def _sample(backend, model, reference, text, negative, seed, checkpoint):
    torch, device, dtype = backend.torch, reference.device, backend.torch.bfloat16
    height, width = reference.shape[-2:]
    count = height * width
    reference = reference.flatten(2).transpose(1, 2).to(dtype)
    positions = torch.cat((_image_ids(torch, height, width, 0, device),
                           _image_ids(torch, height, width, 10, device)), dim=1)
    generator = torch.Generator(device='cpu').manual_seed(seed)
    current = torch.randn((1, 128, height, width), generator=generator, dtype=torch.float32)
    current = current.flatten(2).transpose(1, 2).to(device)
    text, negative = text.to(device, dtype), negative.to(device, dtype)
    text_ids = torch.zeros((1, text.shape[1], 4), device=device)
    text_ids[..., 3] = torch.arange(text.shape[1], device=device)
    times = diffusion_schedule(STEPS, count)
    for index, (now, following) in enumerate(zip(times[:-1], times[1:]), 1):
        checkpoint(f'Creating clay reference ({index}/{STEPS})', 13 + 80 * (index - 1) / STEPS)
        values = torch.cat((current.to(dtype), reference), dim=1)
        step = torch.full((1,), now, device=device, dtype=dtype)
        positive = model(values, positions, step, text, text_ids, None)[:, :count].float()
        checkpoint(None, None)
        empty = model(values, positions, step, negative, text_ids, None)[:, :count].float()
        current = current + (following - now) * (empty + GUIDANCE * (positive - empty))
        del values, positive, empty
    return current.transpose(1, 2).reshape(1, 128, height, width).cpu()


def _generate_pixels(prepared, spec, seed, progress, cancelled):
    from PIL import Image

    backend = _load_backend(spec)
    torch, models = backend.torch, backend.models
    torch.set_num_threads(4)
    if not torch.cuda.is_available():
        raise ValueError('Clay reference creation requires the installed CUDA texture runtime.')
    device, dtype = torch.device('cuda:0'), torch.bfloat16
    timings = {}

    def checkpoint(message=None, percentage=None):
        _check_cancelled(cancelled)
        if backend.psutil.virtual_memory().available < MIN_FREE_RAM:
            raise ValueError('Clay reference creation needs at least 2 GB of free system memory.')
        if message is not None:
            progress(message, round(percentage, 1))

    def timed(name, start):
        torch.cuda.synchronize()
        timings[name] = round(perf_counter() - start, 3)

    checkpoint('Loading the local clay text encoder', 5)
    torch.cuda.init()
    torch.cuda.reset_peak_memory_stats(device)
    try:
        with torch.inference_mode():
            start = perf_counter()
            encoder, embedding = models.load_qwen_text(spec.assets, backend.dequant, device=device,
                                                       dtype=torch.float32)
            timed('text_encoder_load', start)
            checkpoint('Encoding the clay instruction', 8)
            start = perf_counter()
            texts = []
            for prompt in (PROMPT, ''):
                checkpoint()
                ids = models.text_prompt_tokens(prompt, spec.runtime / 'tokenizer')
                texts.append(models.encode_qwen_clip(encoder, embedding, ids, device=device,
                                                     dtype=torch.float32).cpu())
            timed('text_encoding', start)
            del encoder, embedding
            gc.collect()
            torch.cuda.empty_cache()
            checkpoint('Encoding the original image', 10)
            start = perf_counter()
            vae = _load_base_vae(backend, spec.assets).to(device)
            pixels = torch.from_numpy(backend.np.asarray(prepared.image, dtype=backend.np.float32) / 255)[None]
            reference = vae.encode(pixels.to(device)).cpu()
            del pixels
            vae.to('cpu')
            torch.cuda.empty_cache()
            timed('reference_encoding', start)
            checkpoint('Loading the clay image generator', 13)
            start = perf_counter()
            model = models.load_klein_gguf(spec.assets, backend.flux_source, backend.dequant, None,
                                           device=device, dtype=dtype, token_chunk=4096)
            if any(getattr(module, 'adapter', None) is not None for module in model.modules()):
                raise ValueError('The clay generator unexpectedly loaded a texture adapter.')
            backend.flux_source._SPARSE_ATTENTION = None
            timed('backbone_load', start)
            start = perf_counter()
            latent = _sample(backend, model, reference.to(device, dtype), *texts, seed, checkpoint)
            timed('sampling', start)
            del model, reference, texts
            gc.collect()
            torch.cuda.empty_cache()
            checkpoint('Decoding the clay image', 95)
            start = perf_counter()
            pixels = vae.to(device).decode(latent.to(device, dtype))[0].cpu().float().numpy()
            image = Image.fromarray(backend.np.uint8(backend.np.clip(pixels * 255 + .5, 0, 255)))
            timed('decoding', start)
            report = dict(timings_seconds=timings, peak_cuda_allocated_bytes=torch.cuda.max_memory_allocated(device),
                          peak_cuda_reserved_bytes=torch.cuda.max_memory_reserved(device))
            return image, report
    except torch.cuda.OutOfMemoryError as error:
        raise ValueError('Clay reference creation exceeded the available GPU memory.') from error
    finally:
        # The operation process exits after this call; never retain CUDA owners.
        gc.collect()
        torch.cuda.empty_cache()


def generate_clay(source, output, *, runtime_root, seed=DEFAULT_SEED, progress=None, cancelled=None):
    """Create a new PNG; raise InterruptedError on cancellation, ValueError on refusal."""
    progress, cancelled = progress or (lambda *_: None), cancelled or (lambda: False)
    _check_cancelled(cancelled)
    if type(seed) is not int or not 0 <= seed <= 2147483647:
        raise ValueError('Choose a clay seed between 0 and 2147483647.')
    source, output = Path(source), Path(output)
    if not output.is_absolute() or '..' in output.parts or output.suffix.lower() != '.png':
        raise ValueError('Save the clay reference as a new absolute PNG path.')
    _ordinary(output.parent, directory=True)
    if output.exists() or output.is_symlink() or source.resolve() == output.resolve():
        raise ValueError('Clay references must use a new output file and preserve their source.')
    start = perf_counter()
    _ordinary(source)
    if not 0 < source.stat().st_size <= MAX_SOURCE_BYTES:
        raise ValueError('Clay source images must be nonempty and at most 25 MB.')
    before = _snapshot(source, cancelled)
    progress('Checking the local clay generator', 2)
    spec = _runtime_spec(runtime_root, verify_weights=True, cancelled=cancelled)
    sys.path[1:1] = [str(path) for path in spec.dependencies if str(path) not in sys.path]
    from PIL import Image

    prepared = prepare_source(source)
    _check_cancelled(cancelled)
    work = output.parent / 'work'
    work.mkdir(exist_ok=True)
    _ordinary(work, directory=True)
    with TemporaryDirectory(prefix='image-clay-', dir=work) as folder:
        image, details = _generate_pixels(prepared, spec, seed, progress, cancelled)
        _check_cancelled(cancelled)
        if image.size != prepared.image.size:
            raise ValueError('The clay generator returned unexpected image dimensions.')
        image = image.crop(prepared.content_box).resize(prepared.original_size, Image.Resampling.LANCZOS)
        if prepared.alpha is not None:
            image.putalpha(prepared.alpha)
        progress('Saving the clay reference', 99)
        candidate = Path(folder) / 'clay.png'
        image.save(candidate, format='PNG')
        if candidate.stat().st_size > MAX_SOURCE_BYTES:
            raise ValueError('The clay image exceeds the 25 MB reference limit. Use a smaller source image.')
        if before != _snapshot(source, cancelled):
            raise ValueError('The source image changed while creating its clay reference.')
        _check_cancelled(cancelled)
        if output.exists() or output.is_symlink():
            raise ValueError('The clay output file already exists.')
        digest = _file_sha(candidate, cancelled)
        candidate.replace(output)
    report = dict(state='done', method=METHOD, recipe_version=RECIPE_VERSION, seed=seed, steps=STEPS,
                  guidance=GUIDANCE, resolution=RESOLUTION, prompt=PROMPT, negative_prompt='',
                  sampler='euler', scheduler='flux2_empirical', denoise=1.0, reference_position=10,
                  source_sha256=before[-1], output_sha256=digest, source_unchanged=True,
                  source_size=list(prepared.original_size), output_size=list(image.size),
                  processing_size=list(prepared.image.size), content_box=list(prepared.content_box),
                  alpha_preserved=prepared.alpha is not None, adapters_applied=False,
                  texture_decoder_applied=False, model_sha256=spec.hashes,
                  elapsed_seconds=round(perf_counter() - start, 3), **details)
    progress('Clay reference ready', 100)
    return report
