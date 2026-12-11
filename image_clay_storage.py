"""CPU-only storage contract shared by the web API and isolated GPU interpreter."""
import hashlib
from pathlib import Path
import shutil

KIND = 'image_clay'
SCRIPT = 'image_clay_job.py'
DIRECTORY = 'image-clay'
SOURCE = 'source-image'
OUTPUT = 'clay.png'
TTL = 24 * 3600
MAX_IMAGE_BYTES = 25 * 1024**2
MAX_IMAGE_PIXELS = 40_000_000


def file_hash(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def discard_outputs(folder):
    """Only this operation's disposable outputs; its immutable source is retained."""
    folder = Path(folder)
    for name in (OUTPUT, 'result.json', 'clay.part.png'):
        path = folder / name
        if not path.is_symlink():
            path.unlink(missing_ok=True)
    work = folder / 'work'
    if work.is_dir() and work.resolve().parent == folder.resolve() and not work.is_symlink():
        shutil.rmtree(work)
