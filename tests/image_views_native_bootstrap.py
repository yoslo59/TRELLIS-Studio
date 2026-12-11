"""Exercise the installed CPython 3.12 view worker under -I -B, without CUDA.

Usage: NATIVE_PYTHON -I -B tests/image_views_native_bootstrap.py CODE_ROOT RUNTIME_ROOT
"""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

code_root, runtime_root = map(lambda value: Path(value).resolve(), sys.argv[1:])
sys.path.insert(0, str(code_root))
import image_views_job as worker
assert 'PIL' not in sys.modules and 'torch' not in sys.modules and 'fastapi' not in sys.modules
worker.bootstrap(runtime_root)
from PIL import Image
from image_views_storage import KIND, OUTPUTS, REQUEST, SOURCE, file_hash
from studio_workspace import read, write

with TemporaryDirectory(prefix='trellis-views-native-bootstrap-') as temporary:
    folder = Path(temporary).resolve()
    source = folder / SOURCE
    Image.new('RGBA', (32, 48), '#996633ff').save(source, format='PNG')
    original = source.read_bytes()
    digest = file_hash(source)
    write(folder/'settings.json', dict(source_kind=KIND, source_sha256=digest, source_token='fixture',
                                     width=32, height=48, side_angle=90))
    write(folder/REQUEST, dict(source_sha256=digest, seed=12345, side_angle=90))
    write(folder/'cancel-requested.json', dict(cancelled=True))
    worker.run(folder)
    assert read(folder/'status.json')['state'] == 'cancelled'
    assert source.read_bytes() == original
    assert not any((folder/name).exists() for name in OUTPUTS.values())
    assert 'torch' not in sys.modules and 'fastapi' not in sys.modules
print('Native isolated view-worker bootstrap, Pillow, immutable source and pre-GPU cancellation passed.')
