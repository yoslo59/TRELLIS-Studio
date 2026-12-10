"""Install the original High Detail nodes and the CP311 ComfyUI dependency overlay."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from hi3d_setup_sources import tree_digest
from installer.native_workflow_install_common import fetch_asset, install_packages, safe_path, verify_packages
from installer.setup import extract


MANIFEST = Path(__file__).with_name('native-high-detail-manifest.json')
LOCK = Path(__file__).with_name('requirements-pixal-hd-comfy-windows311.lock.txt')
RUNTIME = Path('runtime/pixal-hd-comfy')
PACKS = {'pipeline': 'ComfyUI-Trellis2-GGUF', 'quantization': 'ComfyUI-GGUF'}


def model_files(models, u2net, dinov3):
    """Map all GGUF source pins onto this installation's selected weight locations."""
    from installer.install_native_high_detail import WEIGHTS, _foundation_weights, _manifest
    mask, dino = _foundation_weights()
    files = [(Path(models) / Path(row['path']).relative_to(WEIGHTS), row) for row in _manifest()['assets']]
    files += [(Path(dinov3) / Path(row['path']).name, row) for row in dino]
    return [*files, (Path(u2net) / 'u2net.onnx', mask)]


def _install_sources(root):
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    destination = safe_path(root, RUNTIME / 'custom_nodes')
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        return _verify_sources(root)
    with TemporaryDirectory(prefix='.nodes-', dir=destination.parent) as temp:
        staged = Path(temp) / 'custom_nodes'
        receipt = {}
        for key, name in PACKS.items():
            spec = manifest[key]
            archive = fetch_asset(root, spec, Path('.downloads/native-high-detail') / (key + '.zip'))
            extract(archive, staged / name, strip_root=True)
            receipt[name] = dict(revision=spec['revision'], tree=tree_digest(staged / name))
        (staged / 'studio-sources.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
        staged.rename(destination)


def _verify_sources(root):
    manifest = json.loads(MANIFEST.read_text(encoding='utf-8'))
    folder = safe_path(root, RUNTIME / 'custom_nodes')
    receipt = json.loads(safe_path(root, folder / 'studio-sources.json').read_text(encoding='utf-8'))
    for key, name in PACKS.items():
        source = safe_path(root, folder / name)
        if (receipt.get(name, {}).get('revision') != manifest[key]['revision'] or not (source / '__init__.py').is_file()
                or tree_digest(source) != receipt[name]['tree']):
            raise ValueError(f'The installed {name} differs from its pinned source. Repair the High Detail component.')


def install(root):
    _install_sources(root)
    python = safe_path(root, '.venv/Scripts/python.exe')
    return install_packages(root, python, RUNTIME / 'deps', LOCK)


def verify(root):
    _verify_sources(root)
    verify_packages(safe_path(root, RUNTIME / 'deps'), LOCK)
