"""Job-bound ComfyUI adapters for calibrated non-cardinal cameras, previews and phase transport."""
from types import SimpleNamespace


def bind_gguf_models(nodes_module, pack, dinov3):
    """Use the verified model files in the original GGUF loader's dedicated process."""
    import importlib.util
    from pathlib import Path
    import sys
    from native_high_detail import _bind_dino_checkpoint

    # The upstream loader calls its downloader unconditionally. Use its own local
    # resolver for each requested model. Studio has already verified the full Q4 inventory.
    name = 'trellis2_gguf_model_manager'
    spec = importlib.util.spec_from_file_location(name, pack / 'model_manager.py')
    manager = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(manager)

    def resolve_models(model_format, pipeline_config, gguf_repo):
        if model_format != 'GGUF Q4_K_M' or manager.CURRENT_MODELNAME != 'TRELLIS.2-4B':
            raise ValueError('This Pixal3D refiner requires the installed TRELLIS.2 Q4_K_M workflow.')
        models = dict(pipeline_config['args']['models'])
        for extra in manager.EXTRA_MODELS:
            models.setdefault(Path(extra).name, extra)
        return {key: manager.resolve_local_path(Path(relative).name, enable_gguf=True, gguf_quant='Q4_K_M')
                for key, relative in models.items()}

    manager.ensure_model_files = resolve_models
    sys.modules[name] = manager

    # This factory returns before the image-conditioning model is constructed.
    # Bind the selected Foundation or GGUF checkpoint before the node moves the pipeline to CUDA.
    class LocalPipeline(nodes_module.Trellis2ImageTo3DPipeline):
        @classmethod
        def from_pretrained(cls, *args, **kwargs):
            pipeline = super().from_pretrained(*args, **kwargs)
            _bind_dino_checkpoint(pipeline, {'dinov3': dinov3})
            return pipeline

    nodes_module.Trellis2ImageTo3DPipeline = LocalPipeline


def register(nodes, work, job, *, hd_module=None):
    from comfy_api.latest import Types
    import hi3d_stage_previews as previews
    from hi3d_phases import register_nodes
    from pixal3d_comfy_graph import HD, TURN, GAME, preview_slots
    from hi3d_handoff import load_mesh, save_mesh

    register_nodes(nodes, work)
    public = SimpleNamespace(NODE_CLASS_MAPPINGS={})
    register_nodes(public,job)
    nodes.NODE_CLASS_MAPPINGS.update({k:v for k,v in public.NODE_CLASS_MAPPINGS.items()
                                     if k.startswith('StudioHi3DCapture')})
    allowed = {slot['file'] for profile in (HD,TURN,GAME) for slot in preview_slots(profile)}

    class Calibrated:
        RETURN_TYPES = ('CONDITIONING','CONDITIONING')
        FUNCTION = 'execute'
        @classmethod
        def INPUT_TYPES(cls):
            return {'required': dict(clip_vision_model=('CLIP_VISION',), fov=('FLOAT',),
                        front=('IMAGE',), left_azimuth=('FLOAT',), right_azimuth=('FLOAT',)),
                    'optional': {v:('IMAGE',) for v in ('left','back','right')}}

        def execute(self, clip_vision_model, fov, front, left_azimuth, right_azimuth, **optional):
            import math
            import torch
            from comfy_extras.nodes_trellis2 import _build_pixal3d_conditioning, _orbit_camera_to_world, _VIEW_PAD
            images = {'front': front, **optional}
            angles = dict(front=0, left=left_azimuth, back=180, right=right_azimuth)
            roles = [r for r in angles if r in images]
            # Studio image inputs are individually cropped by the actual ImageCropToMask nodes.
            if any(tuple(images[r].shape) != (1,1024,1024,3) for r in roles):
                raise ValueError('The calibrated Pixal3D rig requires one square RGB crop per camera.')
            angle = math.radians(fov)
            matrix = _orbit_camera_to_world([angles[r] for r in roles], [0.] * len(roles),
                                            _VIEW_PAD * .5 / math.tan(angle/2))
            return _build_pixal3d_conditioning(clip_vision_model, torch.cat([images[r] for r in roles]), matrix,
                         torch.full((len(roles),),angle), torch.ones(1), num_views=len(roles)).result

    def capture(kind, socket):
        class Capture:
            FUNCTION = 'execute'
            RETURN_TYPES = ()
            OUTPUT_NODE = True
            @classmethod
            def INPUT_TYPES(cls):
                return {'required': dict(value=(socket,), filename=('STRING',))}
            def execute(self, value, filename):
                if filename not in allowed:
                    raise ValueError('Unknown Pixal3D preview file.')
                if kind == 'image':
                    previews.capture_image(job, filename, value)
                else:
                    previews.capture_mesh(job, filename, value, uv=kind == 'uv')
                return ()
        return Capture

    class Maps:
        @classmethod
        def INPUT_TYPES(cls):
            return {'required': dict(normal=('IMAGE',), occlusion=('IMAGE',))}
        RETURN_TYPES = ()
        FUNCTION = 'execute'
        OUTPUT_NODE = True
        def execute(self, normal, occlusion):
            import numpy as np
            for key, tensor in [('normal',normal),('occlusion',occlusion)]:
                if tensor.ndim != 4 or tensor.shape[0] != 1 or tensor.shape[-1] not in (1,3,4) or tensor.numel() > 8192**2*4:
                    raise ValueError('Unexpected baked map shape.')
                with (work / (key+'.npy')).open('xb') as stream:
                    np.save(stream,tensor.detach().float().cpu().contiguous().numpy(),allow_pickle=False)
            return ()

    class ReadMaps:
        RETURN_TYPES = ('IMAGE','IMAGE')
        FUNCTION = 'execute'
        @classmethod
        def INPUT_TYPES(cls):
            return {'required': {}}
        def execute(self):
            import numpy as np
            import torch
            return tuple(torch.from_numpy(np.load(work / (name+'.npy'),allow_pickle=False,mmap_mode='c'))
                         for name in ('normal','occlusion'))

    class ToFrame:
        RETURN_TYPES = ('MESHWITHVOXEL',)
        FUNCTION = 'execute'
        @classmethod
        def INPUT_TYPES(cls):
            return {'required': dict(mesh=('MESH',))}
        def execute(self, mesh):
            # QuadDC operates on .vertices / .faces; the original GGUF operator deep-copies
            # this TRELLIS.2 Mesh and uses replace (same class used in the published generator).
            p = mesh.vertices[0][:, (0,2,1)].float().contiguous()
            p[:,1].neg_()
            return (hd_module.Mesh(p,mesh.faces[0].int().contiguous()),)

    class FromTrimesh:
        RETURN_TYPES = ('MESH',)
        FUNCTION = 'execute'
        @classmethod
        def INPUT_TYPES(cls):
            return {'required': dict(trimesh=('TRIMESH',))}
        def execute(self, trimesh):
            import numpy as np
            import torch
            v = torch.from_numpy(np.ascontiguousarray(trimesh.vertices, dtype=np.float32))[None]
            f = torch.from_numpy(np.ascontiguousarray(trimesh.faces, dtype=np.int32))[None]
            return (Types.MESH(v,f),)

    class Refined:
        RETURN_TYPES = ()
        FUNCTION = 'execute'
        OUTPUT_NODE = True
        @classmethod
        def INPUT_TYPES(cls):
            return {'required': dict(mesh=('MESH',))}
        def execute(self, mesh):
            save_mesh(mesh, work/'refined')
            return ()

    class ReadRefined:
        RETURN_TYPES = ('MESH',)
        FUNCTION = 'execute'
        @classmethod
        def INPUT_TYPES(cls):
            return {'required': {}}
        def execute(self):
            return (load_mesh(work/'refined',Types.MESH),)

    nodes.NODE_CLASS_MAPPINGS.update(StudioPixalCalibratedConditioning=Calibrated,
        StudioPixalToTrellisFrame=ToFrame, StudioPixalFromTrimesh=FromTrimesh,
        StudioPixalCaptureMesh=capture('mesh','MESH'), StudioPixalCaptureUV=capture('uv','MESH'),
        StudioPixalCaptureImage=capture('image','IMAGE'),StudioPixalSaveMaps=Maps,StudioPixalLoadMaps=ReadMaps,
        StudioPixalSaveRefined=Refined,StudioPixalReadRefined=ReadRefined)

