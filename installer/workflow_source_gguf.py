"""Provision PixelArtistry's original GGUF canvas independently of inference."""

import argparse
import hashlib
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from installer.kimodo_install_common import lock
from installer.native_workflow_install_common import safe_path

CANVAS = Path("web/direct3d-source/originals/High_Quality_GGUF.json")
SHA256 = "979137c6a5d8a0e510a638f5ce25879aae3e75a8000d87d6712559b9c5c01575"
SIZE = 32370
# The author links this Google Drive workflow from pixel-artistry.com/trellis2gguf/.
URL = "https://drive.usercontent.google.com/download?id=1NAjdnN-R-9CLRDX8zTybxaaw35eoLm1k&export=download&confirm=t"


def _read(stream):
    data = stream.read(SIZE + 1)
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("The original High Quality GGUF canvas does not match Studio's pinned SHA-256.")
    return data


def ensure_gguf_canvas(root, *, verify_only=False, source=None):
    """Return its local path, or report a presentation-only failure and allow Setup to continue."""
    root = Path(root).resolve()
    try:
        path = safe_path(root, CANVAS)
        if path.is_file():
            with path.open("rb") as stream:
                _read(stream)
            return path
        if verify_only:
            raise FileNotFoundError("Run component repair to download the original High Quality GGUF canvas.")
        with lock(safe_path(root, ".downloads/workflow-source-gguf.lock")):
            if path.exists():
                with path.open("rb") as stream:
                    _read(stream)
                return path
            with (Path(source).open("rb") if source is not None else urlopen(URL, timeout=15)) as stream:
                data = _read(stream)
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = None
            try:
                with NamedTemporaryFile(dir=path.parent, prefix=".gguf-canvas-", delete=False) as pending:
                    temporary = Path(pending.name)
                    pending.write(data)
                os.replace(temporary, path)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
        return path
    except (OSError, ValueError, RuntimeError) as error:
        print(f"High Quality GGUF source canvas unavailable: {error}", file=sys.stderr, flush=True)
        return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--from-file", type=Path, help="Reuse a byte-identical local copy of the original JSON.")
    options = parser.parse_args()
    saved = ensure_gguf_canvas(options.root, verify_only=options.verify_only, source=options.from_file)
    raise SystemExit(0 if saved is not None else 1)
