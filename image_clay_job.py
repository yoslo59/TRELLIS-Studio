"""Run one immutable clay-image request inside the shared Studio worker process."""
from pathlib import Path
import math
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from image_clay_storage import KIND, MAX_IMAGE_BYTES, OUTPUT, SOURCE, discard_outputs, file_hash
from studio_workspace import read, write


def bootstrap(runtime_root=ROOT):
    """Add only the installed, pinned native packages before importing Pillow or Torch."""
    from native_ultratex.dependencies import dependency_paths
    sys.path[1:1] = [str(path) for path in dependency_paths(runtime_root)]


def run(folder):
    from PIL import Image
    import image_clay

    folder = Path(folder).resolve()
    request = read(folder / 'clay-request.json')
    settings = read(folder / 'settings.json')
    if settings.get('source_kind') != KIND:
        raise ValueError('Unknown image operation.')
    source, output = folder / SOURCE, folder / OUTPUT
    started = time.monotonic()

    def cancelled():
        return (folder / 'cancel-requested.json').exists()

    def validate_source():
        if (source.is_symlink() or source.resolve() != source or not source.is_file()
                or file_hash(source) != request['source_sha256'] or request['source_sha256'] != settings['source_sha256']):
            raise ValueError('The source image changed or was removed. Generate clay from the current image.')

    def progress(message, percentage):
        if cancelled():
            raise InterruptedError('Clay generation cancelled.')
        percentage = float(percentage)
        if not math.isfinite(percentage):
            percentage = 0
        write(folder / 'status.json', dict(state='running', stage=str(message)[:240],
              progress=min(99, max(0, percentage)), operation=KIND))
        print(str(message)[:240], flush=True)

    try:
        validate_source()
        if cancelled():
            raise InterruptedError('Clay generation cancelled.')
        progress('Preparing the clay image', 1)
        from gpu_runtime import configure_interactive_process, select_gpu
        select_gpu(ROOT)
        configure_interactive_process()
        report = image_clay.generate_clay(source, output, runtime_root=ROOT, seed=request['seed'],
                                         progress=progress, cancelled=cancelled)
        validate_source()
        if cancelled():
            raise InterruptedError('Clay generation cancelled.')
        if output.is_symlink() or output.resolve() != output or not output.is_file():
            raise ValueError('Clay generation did not produce an image.')
        if output.stat().st_size > MAX_IMAGE_BYTES:
            raise ValueError('The clay image exceeds the 25 MB reference limit. Use a smaller source image.')
        with Image.open(output) as image:
            if image.format != 'PNG' or image.size != (settings['width'], settings['height']):
                raise ValueError('The clay image dimensions do not match the source image.')
            width, height = image.size
            image.verify()
        result = dict(report, source_sha256=request['source_sha256'], source_token=settings['source_token'],
                      output_sha256=file_hash(output), width=width, height=height,
                      operation_seconds=round(time.monotonic() - started, 3))
        write(folder / 'result.json', result)
        write(folder / 'status.json', dict(state='done', stage='Clay image ready', progress=100, operation=KIND))
        return result
    except InterruptedError:
        discard_outputs(folder)
        write(folder / 'status.json', dict(state='cancelled', stage='Clay generation cancelled', progress=0, operation=KIND))
    except Exception as error:
        traceback.print_exc()
        discard_outputs(folder)
        write(folder / 'status.json', dict(state='error', stage='Clay generation stopped', progress=0,
                                         error=str(error)[:1000], operation=KIND))
        raise


if __name__ == '__main__':
    bootstrap()
    run(Path(sys.argv[1]))
