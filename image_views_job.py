"""Run one immutable reference-view request in the scheduled native worker."""
from pathlib import Path
import math
import os
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from image_views_storage import (KIND, MAX_IMAGE_BYTES, OUTPUTS, REQUEST, RESOLUTION, ROLES,
                                 SOURCE, discard_outputs, file_hash)
from studio_workspace import read, write


def bootstrap(runtime_root=ROOT):
    """Use only the installed pinned native packages, before Pillow/Torch imports."""
    from native_ultratex.dependencies import dependency_paths
    sys.path[1:1] = [str(path) for path in dependency_paths(runtime_root)]


def run(folder):
    from PIL import Image
    import image_views

    folder = Path(folder).resolve()
    request = read(folder / REQUEST)
    settings = read(folder / 'settings.json')
    if settings.get('source_kind') != KIND:
        raise ValueError('Unknown image operation.')
    source = folder / SOURCE
    started = time.monotonic()

    def cancelled():
        return (folder / 'cancel-requested.json').exists()

    def validate_source():
        if (source.is_symlink() or source.resolve() != source or not source.is_file()
                or file_hash(source) != request['source_sha256']
                or request['source_sha256'] != settings['source_sha256']
                or request.get('side_angle') != settings.get('side_angle')
                or request.get('side_angle') not in (40, 90)):
            raise ValueError('The source image or view angle changed. Generate views from the current image.')

    def progress(message, percentage):
        if cancelled():
            raise InterruptedError('View generation cancelled.')
        percentage = float(percentage)
        if not math.isfinite(percentage):
            percentage = 0
        write(folder / 'status.json', dict(state='running', stage=str(message)[:240],
              progress=min(99, max(0, percentage)), operation=KIND))
        print(str(message)[:240], flush=True)

    try:
        validate_source()
        if cancelled():
            raise InterruptedError('View generation cancelled.')
        progress('Preparing the reference views', 1)
        from gpu_runtime import configure_interactive_process, select_gpu
        configure_interactive_process()
        select_gpu(ROOT)
        report = image_views.generate_views(source, folder, runtime_root=ROOT, seed=request['seed'],
                    side_angle=request['side_angle'], progress=progress, cancelled=cancelled)
        validate_source()
        if cancelled():
            raise InterruptedError('View generation cancelled.')
        if not isinstance(report, dict):
            raise ValueError('View generation did not return a valid result.')
        records = report.get('views')
        if (report.get('source_sha256') != request['source_sha256']
                or report.get('side_angle') != request['side_angle']
                or not isinstance(records, list) or len(records) != len(ROLES)):
            raise ValueError('View generation did not return a complete matching result.')
        if any(not isinstance(item, dict) or not isinstance(item.get('role'), str) for item in records):
            raise ValueError('View generation returned invalid reference roles.')
        by_role = {item['role']: item for item in records}
        if set(by_role) != set(ROLES):
            raise ValueError('View generation returned invalid reference roles.')
        angles = {'left': request['side_angle'], 'back': 180, 'right': -request['side_angle']}
        for role in ROLES:
            output, item = folder / OUTPUTS[role], by_role[role]
            if (item.get('filename') != OUTPUTS[role] or item.get('azimuth') != angles[role]
                    or item.get('width') != RESOLUTION or item.get('height') != RESOLUTION
                    or output.is_symlink() or output.resolve() != output or not output.is_file()):
                raise ValueError('View generation produced an invalid reference image.')
            if not 0 < output.stat().st_size <= MAX_IMAGE_BYTES:
                raise ValueError('A generated view exceeds the 25 MB reference limit.')
            if file_hash(output) != item.get('sha256'):
                raise ValueError('A generated reference image changed before publication.')
            with Image.open(output) as image:
                if image.format != 'PNG' or image.size != (RESOLUTION, RESOLUTION):
                    raise ValueError('A generated view has unexpected dimensions.')
                image.verify()
        validate_source()
        if cancelled():
            raise InterruptedError('View generation cancelled.')
        result = dict(report, source_sha256=request['source_sha256'], source_token=settings['source_token'],
                      side_angle=request['side_angle'], views=[by_role[role] for role in ROLES],
                      operation_seconds=round(time.monotonic() - started, 3))
        write(folder / 'result.json', result)
        write(folder / 'status.json', dict(state='done', stage='Reference views ready to review', progress=100, operation=KIND))
        return result
    except InterruptedError:
        discard_outputs(folder)
        write(folder / 'status.json', dict(state='cancelled', stage='View generation cancelled', progress=0, operation=KIND))
    except Exception as error:
        traceback.print_exc()
        discard_outputs(folder)
        write(folder / 'status.json', dict(state='error', stage='View generation stopped', progress=0,
                                         error=str(error)[:1000], operation=KIND))
        raise


def supervise(folder):
    """Bound only this request's GPU child; keep the supervisor CPU-only."""
    from native_process import owned_process

    folder = Path(folder).resolve()
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', TRELLIS_INTERACTIVE_COMPUTE='1')
    cancelled_at = None
    command = [sys.executable, '-I', '-B', str(Path(__file__).resolve()), '--engine', str(folder)]
    try:
        # The isolated supervisor needs pinned psutil to configure/attach its
        # Windows Job before the GPU child can bootstrap its own packages.
        bootstrap()
        with owned_process(command, memory_limit_bytes=12 * 1024**3 if os.name == 'nt' else None,
                           cores=4 if os.name == 'nt' else None, below_normal=os.name == 'nt',
                           cwd=ROOT, env=environment) as owner:
            while owner.process.poll() is None:
                if (folder / 'cancel-requested.json').exists():
                    if cancelled_at is None:
                        cancelled_at = time.monotonic()
                    elif time.monotonic() - cancelled_at >= 3:
                        owner.stop()
                        break
                time.sleep(.2)
            code = owner.process.wait(timeout=20)
    except Exception:
        traceback.print_exc()
        discard_outputs(folder)
        if (folder / 'cancel-requested.json').exists():
            write(folder / 'status.json', dict(state='cancelled', stage='View generation cancelled', progress=0, operation=KIND))
            return 0
        write(folder / 'status.json', dict(state='error', stage='View generation stopped', progress=0,
              error='The native calculation could not start or complete. Generate the views again.', operation=KIND))
        return 1
    if (folder / 'cancel-requested.json').exists():
        discard_outputs(folder)
        write(folder / 'status.json', dict(state='cancelled', stage='View generation cancelled', progress=0, operation=KIND))
        return 0
    current = read(folder / 'status.json', {})
    if code != 0 or current.get('state') != 'done':
        discard_outputs(folder)
        if current.get('state') != 'error':
            write(folder / 'status.json', dict(state='error', stage='View generation stopped', progress=0,
                error='The native calculation stopped. Generate the views again.', operation=KIND))
        return code or 1
    return 0


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--engine':
        bootstrap()
        run(Path(sys.argv[2]))
    elif len(sys.argv) == 2:
        raise SystemExit(supervise(Path(sys.argv[1])))
    else:
        raise SystemExit('Choose one reference-view operation folder.')
