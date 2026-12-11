"""Offline, cancellable processes for Pixal3D multiview and UltraTex ComfyUI phases."""
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

if __name__ == '__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))

from pixal3d_comfy_graph import GAME, HD, TURN, LABELS, ROOT, full_graph


def runtime(profile, root):
    from hi3d_comfy import _runtime
    from pixal3d_runtime import load_manifest, weight_path
    root = Path(root).resolve()
    if profile not in LABELS:
        raise ValueError('Unknown Pixal3D multiview workflow.')
    if profile == GAME:
        from split_comfy import _runtime as game_runtime
        cfg = game_runtime(root, model_profile=profile)
    else:
        cfg = _runtime('hi3d_comfy_1024',root/'config/comfy-hi3d-runtime.json', model_profile=profile)
    cfg['pixal_weights'] = {}
    for item in load_manifest(root)['weights']:
        category, filename = item['path'].split('/')
        if filename == 'trellis_2_texture_vae_bf16.safetensors':
            continue
        path = weight_path(root,item['path']).resolve()
        if not path.is_file() or path.stat().st_size != item['bytes']:
            raise ValueError('Install the pinned Pixal3D weight ' + filename + '.')
        cfg['pixal_weights'][category] = str(path.parent)
        cfg['verified_weights'].append((str(path), item['bytes'], path.stat().st_mtime_ns, item['sha256']))
    if profile == HD and sys.platform == 'linux':
        from installer.install_pixal_comfy_linux import hd_runtime
        cfg['hd'] = hd_runtime(root)
    elif profile == HD:
        from native_high_detail import _runtime as hd_runtime
        details = hd_runtime(root/'config/native-high-detail.json')
        component = root/'runtime/pixal-hd-comfy'
        interpreter = root/('.venv/Scripts/python.exe' if os.name == 'nt' else '.venv/bin/python')
        packs = component/'custom_nodes'
        dependencies = component/'deps'
        if not interpreter.is_file() or not dependencies.is_dir() or any(
                not (packs/name/'nodes.py').is_file() for name in ('ComfyUI-Trellis2-GGUF','ComfyUI-GGUF')):
            raise ValueError('Install the TRELLIS.2 GGUF ComfyUI nodes and their Studio Python dependencies.')
        cfg['hd'] = dict(python=str(interpreter), packs=str(packs), models=str(details['models']), dinov3=str(details['dinov3']),
                    u2net=str(details['u2net']), deps=[str(dependencies),*map(str,details['python_paths'])],
                    environment=details['environment'])
    if profile == HD:
        from installer.pixal_hd_comfy_sources import model_files
        hd = cfg['hd']
        for path, item in model_files(hd['models'], hd['u2net'], hd['dinov3']):
            if not path.is_file() or path.stat().st_size != item['bytes']:
                raise ValueError(f'Install the pinned Pixal3D HD model file: {path.name}.')
            cfg['verified_weights'].append((str(path), item['bytes'], path.stat().st_mtime_ns, item['sha256']))
    return cfg


def _read(path):
    return Path(path).read_text(encoding='utf-8')


def _child(task_path):
    from hi3d_comfy import COMFY_VERSION, _execution_failure, _run_inline_prompt
    from pixal3d_comfy_nodes import register
    task = json.loads(_read(task_path))
    stage, work, job = task_path.parent, Path(task['work']), Path(task['job'])
    cfg, graph, phase = task['runtime'],task['prompt'],task['phase']
    hd = cfg.get('hd') if phase == 'refiner' else None
    comfy = Path(cfg['comfy'])
    if hd:
        sys.path[:0] = hd['deps']
        os.environ.update(hd['environment'],U2NET_HOME=hd['u2net'])
        if hd.get('capabilities'):
            import torch
            if not torch.cuda.is_available() or '%d.%d' % torch.cuda.get_device_capability() not in hd['capabilities']:
                raise ValueError('The selected GPU is unsupported by the installed Linux GGUF extension wheels.')
    sys.path.insert(0,str(comfy))
    sys.argv = [str(comfy/'main.py'),'--base-directory',str(stage),'--input-directory',str(work/'input'),
        '--output-directory',str(stage/'output'),'--user-directory',str(stage/'user'),
        '--temp-directory',str(stage/'temp'),'--extra-model-paths-config',cfg['model_paths'],
        '--reserve-vram','3.0','--fast-disk','--cache-ram','8','8','--disable-auto-launch',
        '--offline','--front-end-root',str(stage/'headless-web'),'--disable-all-custom-nodes']
    if not hd:
        sys.argv.extend(['--whitelist-custom-nodes',*cfg['nodes']])
    import comfy.options as comfy_options
    import comfyui_version
    if comfyui_version.__version__ != COMFY_VERSION:
        raise ValueError('Pixal3D requires the pinned ComfyUI component.')
    comfy_options.enable_args_parsing()
    import cuda_malloc
    main = runpy.run_path(str(comfy/'main.py'),run_name='studio_comfy_pixal',init_globals={'cuda_malloc':cuda_malloc})
    loop, server, _listener = main['start_comfyui']()
    try:
        import folder_paths
        import nodes
        for category, path in cfg['pixal_weights'].items():
            folder_paths.add_model_folder_path(category,path,is_default=True)
        hd_module = None
        if hd:
            folder_paths.models_dir = hd['models']
            pack = Path(hd['packs'])/'ComfyUI-Trellis2-GGUF'
            folder_paths.add_model_folder_path('custom_nodes',hd['packs'],is_default=True)
            if not loop.run_until_complete(nodes.load_custom_node(str(pack),module_parent='studio')):
                raise ValueError('Unable to load the pinned TRELLIS.2 GGUF ComfyUI nodes. See the phase log.')
            hd_module = sys.modules[nodes.NODE_CLASS_MAPPINGS['Trellis2MeshRefiner_GGUF'].__module__]
            hd_module.BASE_CACHE_DIR = stage/'triton'
            from pixal3d_comfy_nodes import bind_gguf_models
            bind_gguf_models(hd_module, pack, hd['dinov3'])
        register(nodes,work,job,hd_module=hd_module)
        def announce(event,data,sid=None):
            if event != 'executing' or not isinstance(data, dict):
                return
            key = str(data.get('node'))
            if key in graph and int(key) < 8900:
                with (stage/'active.log').open('a',encoding='ascii') as stream:
                    stream.write(key+'\n')
        server.send_sync = announce
        identifier = str(uuid4())
        execution = main['execution']
        valid,error,outputs,errors = loop.run_until_complete(execution.validate_prompt(identifier,graph,None))
        if not valid or errors:
            raise ValueError('Invalid Pixal3D ComfyUI phase: ' + json.dumps([error,errors],default=str))
        history = _run_inline_prompt(execution,loop,server,graph,identifier,outputs)
        if history['status']['status_str'] != 'success':
            raise RuntimeError(_execution_failure(history))
    finally:
        server.asset_manager.shutdown()
        loop.close()


def _phase(cfg, full, phase, job, work, profile, progress, cancelled, destination=None):
    from hi3d_comfy import _environment, _preflight_cache
    from native_process import owned_process
    from pixal3d_comfy import TITLES
    from pixal3d_comfy_phases import phase_graph
    graph = phase_graph(full, profile, phase, work)
    start = monotonic()
    percentage = dict(geometry=5,refiner=44,surface=58,prompts=68,materials=73)[phase]
    with TemporaryDirectory(prefix='p-',dir=job,ignore_cleanup_errors=True) as scratch:
        stage = Path(scratch)
        for name in ('output','user','temp','custom_nodes','scratch','headless-web'):
            (stage/name).mkdir()
        if phase == 'materials':
            graph['387']['inputs']['spill_directory'] = str(_preflight_cache(stage,job))
        task = stage/'task.json'
        task.write_text(json.dumps(dict(phase=phase,runtime=cfg,prompt=graph,job=str(job),work=str(work))),encoding='utf-8')
        (job / ('pixal-comfy-'+phase+'-prompt.json')).write_text(json.dumps(graph,indent=2),encoding='utf-8')
        python = cfg['hd']['python'] if phase == 'refiner' else cfg['python']
        args = [python,'-I','-B','-u','-X','utf8',str(Path(__file__).resolve()),str(task)]
        with (job/('pixal-comfy-'+phase+'.log')).open('wb') as log, owned_process(
                args,cwd=cfg['comfy'],env=_environment(stage),stdout=log,stderr=subprocess.STDOUT) as child:
            offset = 0
            while True:
                if cancelled():
                    raise InterruptedError('Pixal3D generation cancelled.')
                events = stage/'active.log'
                if events.is_file():
                    with events.open('rb') as stream:
                        stream.seek(offset)
                        for line in stream:
                            if not line.endswith(b'\n'):
                                break
                            offset += len(line)
                            key = line.decode('ascii').strip()
                            if key in graph:
                                progress('ComfyUI · '+key+' · '+TITLES.get(key,graph[key]['class_type']),percentage)
                if child.process.poll() is not None:
                    break
                if monotonic()-start > 7200:
                    raise TimeoutError('Pixal3D phase exceeded two hours: '+phase)
                try:
                    child.process.wait(timeout=.5)
                except subprocess.TimeoutExpired:
                    pass
        if child.process.returncode:
            reason = stage/'failure.txt'
            raise RuntimeError(_read(reason) if reason.is_file() else 'Pixal3D failed during '+phase+'. See the phase log.')
        result = dict(phase=phase,seconds=round(monotonic()-start,3),process_id=child.process.pid)
        if destination:
            from direct3d_runtime import inspect_output
            files = list((stage/'output').rglob('Studio_Pixal3D_UltraTex*.glb'))
            if len(files) != 1:
                raise ValueError('Pixal3D must export exactly one textured GLB.')
            result.update(inspect_output(files[0],graph['377']['inputs']['texture_size']))
            if cancelled():
                raise InterruptedError('Pixal3D generation cancelled.')
            os.replace(files[0],destination)
        return result


def run(profile, image_path, output_path, job_dir, options, progress=None, *,views,seed,reference_edits=None,
        cancelled=None,root=None):
    from hi3d_comfy import verify_models
    from pixal3d_runtime import validate_views,validate_turnaround_views
    from reference_preparation import PREPARED_VIEWS
    root = Path(root or ROOT).resolve()
    cancelled = cancelled or (lambda: False)
    progress = progress or (lambda label,percent: None)
    if cancelled():
        raise InterruptedError('Pixal3D generation cancelled.')
    job, dest, front = [Path(p).resolve() for p in (job_dir,output_path,image_path)]
    if not dest.is_relative_to(job) or dest.suffix.lower() != '.glb' or dest.exists():
        raise ValueError('Choose a new Pixal3D GLB inside its job.')
    if not front.is_file() or type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError('Pixal3D requires a front image and an object seed in range.')
    views = validate_views(views)
    if profile == TURN:
        validate_turnaround_views(views)
    edited = {key for key, value in (reference_edits or {}).items() if value}
    cfg = runtime(profile,root)
    if profile == HD and sys.platform == 'linux':
        from installer.install_pixal_comfy_linux import hd_runtime
        hd_runtime(root, full=True)
    elif profile == HD:
        from installer.pixal_hd_comfy_sources import _verify_sources
        _verify_sources(root)
    if cfg.get('managed_pins'):
        from hi3d_setup_sources import verify
        verify(root,Path(cfg['comfy']),cfg['managed_pins'])
    verify_models(cfg,cancelled)
    with TemporaryDirectory(prefix='pv-',dir=job,ignore_cleanup_errors=True) as temporary:
        work = Path(temporary)
        (work/'input').mkdir()
        for v in views:
            role, name = v['role'],v['file']
            src = job/PREPARED_VIEWS[role] if role in edited else front if role == 'front' else job/name
            if not src.is_file():
                raise ValueError('Missing Pixal3D reference: '+role)
            shutil.copyfile(src,work/'input'/name)
        full = full_graph(profile,views,edited=edited,seed=seed,options=options,blender=cfg.get('blender'))
        (job/'pixal-comfy-prompt.json').write_text(json.dumps(full,indent=2),encoding='utf-8')
        phases = [_phase(cfg,full,'geometry',job,work,profile,progress,cancelled)]
        if profile == GAME:
            from pixal_game_comfy import run_game_finishing
            result = run_game_finishing(full,root=root,job=job,work=work,destination=dest,
                                        progress=progress,cancelled=cancelled)
            result['phases'] = phases + result['phases']
        else:
            for name in (('refiner',) if profile == HD else ()) + ('surface','prompts','materials'):
                phases.append(_phase(cfg,full,name,job,work,profile,progress,cancelled,dest if name == 'materials' else None))
            result = dict(phases=phases, actual_triangles=phases[-1]['output_triangles'])
    result.update(engine='ComfyUI', geometry_backend='pixal3d', geometry_resolution=full['7094']['inputs']['target_resolution'],
             materials_reference='front',texture_method='ultratex', texture_size=full['377']['inputs']['texture_size'],
             comfy_version='0.45.4',views=views,profile=profile,seed=seed)
    (job/'pixal-comfy-receipt.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    return result


if __name__ == '__main__':
    path = Path(sys.argv[1]).resolve(strict=True)
    try:
        _child(path)
    except Exception as error:
        (path.parent/'failure.txt').write_text(str(error)[:2000],encoding='utf-8')
        raise

