"""Partition the Pixal3D prompts at typed mesh, image and conditioning boundaries."""
from copy import deepcopy
from direct3d_phases import upstream
from hi3d_phases import _node
from pixal3d_comfy_graph import VIEWS, HD, TURN


def phase_graph(full, profile, phase, work):
    graph = deepcopy(full)
    checkpoint = work / 'hi3d-handoff'
    geometry = str(checkpoint / 'geometry')
    reference = str(checkpoint / 'reference')
    uv = str(checkpoint / 'uv')
    conditioning = str(checkpoint / 'conditioning')
    outputs = []
    def add(key, kind, **inputs):
        graph[key] = _node(kind, **inputs)
        outputs.append(key)
    def capture(key, source, filename, kind):
        add(key, 'StudioPixalCapture'+kind, value=[source,0], filename='workflow-'+filename+'.png')

    if phase == 'geometry':
        add('8900','StudioHi3DSaveMesh', mesh=['92',0], folder=geometry)
        add('8901','StudioHi3DSaveReferences', image=['7338',0], mask=['7192',0], folder=reference)
        capture('8902','92','geometry','Mesh')
        capture('8903','7004','pixal-structure','Mesh')
        for index,(role,(_,_,crop)) in enumerate(VIEWS.items()):
            if crop in graph:
                capture(str(8910+index),crop,'pixal-'+role,'Image')
    elif phase == 'refiner':
        graph['92'] = _node('StudioHi3DLoadMesh',folder=geometry)
        graph['7338'] = _node('StudioHi3DLoadReferences',folder=reference)
        add('8900','StudioPixalSaveRefined',mesh=['7811',0])
        capture('8902','7811','refined-surface','Mesh')
    elif phase == 'surface':
        if profile == TURN:
            graph['92'] = _node('StudioHi3DLoadMesh',folder=geometry)
            endpoint = '196'
            add('8901','StudioPixalSaveMaps',normal=['224',0],occlusion=['233',0])
            capture('8902','241','refined-surface','Mesh')
            capture('8903','186','game-reduced','Mesh')
            capture('8904','224','game-normal','Image')
            capture('8905','233','pixal-ao','Image')
        else:
            graph['7811'] = _node('StudioPixalReadRefined')
            endpoint = '338'
        capture('8906', '196' if profile == TURN else '337','uv-checker','UV')
        add('8900','StudioHi3DSaveMesh',mesh=[endpoint,0],folder=uv)
    elif phase == 'prompts':
        graph['8980'] = _node('StudioHi3DLoadMesh',folder=uv)
        graph['383']['inputs']['input_1'] = ['8980',0]
        add('8900','StudioHi3DSaveConditioning',positive=['357',0],negative=['376',0],folder=conditioning)
    elif phase == 'materials':
        graph['8980'] = _node('StudioHi3DLoadMesh',folder=uv)
        graph['8981'] = _node('StudioHi3DLoadReferences',folder=reference)
        graph['8982'] = _node('StudioHi3DLoadConditioning',folder=conditioning)
        graph['374']['inputs']['mesh'] = ['8980',0]
        graph['375']['inputs'].update(reference=['8981',0],mask=['8981',1])
        for key in ('358','364'):
            graph[key]['inputs'].update(positive=['8982',0],negative=['8982',1])
        if profile == TURN:
            graph['8983'] = _node('StudioPixalLoadMaps')
            graph['384']['inputs'].update(normal=['8983',0],occlusion=['8983',1])
        add('8900','StudioPixalCaptureImage',value=['375',3],filename='workflow-ultratex-reference-conditioning.png')
        add('8901','StudioHi3DCapturePrepared',source=['358',3])
        add('8902','StudioHi3DCaptureViews',views=['358',0],task='albedo')
        add('8903','StudioHi3DCaptureViews',views=['364',0],task='mr')
        add('8904','StudioPixalCaptureImage',value=['377',2],filename='workflow-base-color.png')
        outputs.append('386')
    else:
        raise ValueError('Unknown Pixal3D ComfyUI phase.')
    return upstream(graph, outputs)

