"""CPU-only storage contract for temporary, private generated reference views."""
import hashlib
from pathlib import Path
import shutil

KIND = 'image_views'
SCRIPT = 'image_views_job.py'
DIRECTORY = 'image-views'
SOURCE = 'source-image'
REQUEST = 'views-request.json'
OUTPUTS = {'left': 'left.png', 'back': 'back.png', 'right': 'right.png'}
ROLES = tuple(OUTPUTS)
RESOLUTION = 768
TTL = 24 * 3600
MAX_IMAGE_BYTES = 25 * 1024**2
MAX_IMAGE_PIXELS = 40_000_000


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def discard_outputs(folder):
    """Remove only disposable outputs of this operation, preserving its source."""
    folder = Path(folder)
    for name in (*OUTPUTS.values(), *(role + '.part.png' for role in ROLES), 'result.json'):
        path = folder / name
        if not path.is_symlink():
            path.unlink(missing_ok=True)
    work = folder / 'work'
    if work.is_dir() and work.resolve().parent == folder.resolve() and not work.is_symlink():
        shutil.rmtree(work)
