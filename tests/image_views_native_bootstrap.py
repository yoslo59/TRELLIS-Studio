"""Exercise the installed CPython 3.12 view worker under -I -B, without CUDA.

Usage: NATIVE_PYTHON -I -B tests/image_views_native_bootstrap.py CODE_ROOT RUNTIME_ROOT
"""
import os
from pathlib import Path
import subprocess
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

if code_root == runtime_root:
    # A fresh supervisor must create its real owned child before that child
    # rejects the missing source. No cancel marker can hide a startup failure.
    with TemporaryDirectory(prefix='trellis-views-native-supervisor-') as temporary:
        folder = Path(temporary).resolve()
        digest = '0'*64
        write(folder/'settings.json', dict(source_kind=KIND, source_sha256=digest, source_token='fixture',
                                         width=32, height=48, side_angle=90))
        write(folder/REQUEST, dict(source_sha256=digest, seed=12345, side_angle=90))
        write(folder/'status.json', dict(state='queued', stage='Native startup fixture', progress=0))
        completed = subprocess.run(
            [sys.executable, '-I', '-B', str(code_root/'image_views_job.py'), str(folder)],
            cwd=code_root, env=dict(os.environ, PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1'),
            capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        output = completed.stdout + completed.stderr
        status = read(folder/'status.json')
        expected = 'The source image or view angle changed. Generate views from the current image.'
        assert completed.returncode != 0, output
        assert status.get('state') == 'error' and status.get('error') == expected, (status, output)
        # Only the engine's validate_source writes this exact error. Windows
        # CREATE_NO_WINDOW children need not inherit the supervisor's pipes.
        assert status.get('operation') == KIND, status
        assert 'No module named' not in output, output
        assert not (folder/'cancel-requested.json').exists()
        assert not (folder/'result.json').exists() and not (folder/'work').exists()
        assert not any((folder/name).exists() for name in OUTPUTS.values())
    print('Native isolated supervisor created its real owned child and reached pre-GPU source validation.')
else:
    print('Native supervisor child qualification requires matching code/runtime roots; rerun on the activated runtime root.')
