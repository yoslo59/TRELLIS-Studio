"""Exercise the shared profile catalogue and collection transfer without launching Studio."""
import asyncio
import json
import math
import shutil
import struct
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi import UploadFile
from fastapi.staticfiles import StaticFiles
from functools import partial
from starlette.requests import Request
from collection_preview import CollectionPreviews
from generation_profiles import (PIXAL_MULTIVIEW_PROFILE, GAME_MULTIVIEW_PROFILE,
                                 TURNAROUND_PROFILE, builtin_profiles)
from native_workflow_options import _value, settings as workflow_settings
from server_runtime import PrivateStudio
from studio_transfer import build


async def request(module, method, path, body=None, *, server=False, encoded=None, content_type='application/json'):
    payload = encoded if encoded is not None else json.dumps(body).encode() if body is not None else b''
    scope = dict(type='http', asgi={'version': '3.0', 'spec_version': '2.4'}, http_version='1.1',
                 scheme='https' if server else 'http', method=method, path=path,
                 root_path='', query_string=b'', headers=[(b'content-type', content_type.encode())],
                 server=('studio.test' if server else '127.0.0.1', 443 if server else 80))
    if server:
        scope['trellis.server'] = True

    async def receive():
        return {'type': 'http.request', 'body': payload, 'more_body': False}

    messages = []

    async def send(message):
        messages.append(message)

    await module.app(scope, receive, send)
    assert messages[0]['type'] == 'http.response.start', messages
    result = b''.join(message.get('body', b'') for message in messages if message['type'] == 'http.response.body')
    return messages[0]['status'], json.loads(result) if result else None


def check_choice_numbers():
    """JSON numbers have no Python int/float tag; booleans and strings do."""
    numeric = dict(name='fov', label='Fov', kind='choice', default=20.0,
                   choices=[dict(value=20.0), dict(value=40.0)])
    for supplied in (20, 20.0):
        value = _value(numeric, supplied)
        assert value == 20.0 and type(value) is float
    integer = {**numeric, 'default': 20, 'choices': [dict(value=20)]}
    assert type(_value(integer, 20.0)) is int

    def rejected(field, value, message='listed values'):
        try:
            _value(field, value)
        except ValueError as error:
            assert message in str(error), (field, value, error)
        else:
            raise AssertionError(('Invalid choice was accepted', field, value))

    for value in (True, False, '20', 21, math.inf, -math.inf, math.nan, None):
        rejected(numeric, value)
    for number, boolean in ((0, False), (1, True)):
        numeric_boolean = {**numeric, 'default': number, 'choices': [dict(value=number)]}
        rejected(numeric_boolean, boolean)
        boolean_choice = {**numeric, 'default': boolean, 'choices': [dict(value=boolean)]}
        assert _value(boolean_choice, boolean) is boolean
        rejected(boolean_choice, number)
    text = {**numeric, 'default': '20', 'choices': [dict(value='20')]}
    assert _value(text, '20') == '20'
    rejected(text, 20)
    rejected({**numeric, 'choices': [dict(value=20.0, available=False)]}, 20)
    locked = {**numeric, 'locked': True}
    assert type(_value(locked, 20)) is float
    rejected(locked, 40, 'fixed by this profile')


def check_refiner_vae_contract(options=None):
    """The pinned GGUF VAE supports ordinary upsampling, not tiled upsampling."""
    from pixal3d_comfy_graph import HD, GAME, TURN, full_graph
    from pixal3d_comfy_phases import phase_graph

    graph = full_graph(HD, options=options)
    refiner = graph['20']
    assert refiner['class_type'] == 'Trellis2MeshRefiner_GGUF'
    assert refiner['inputs']['use_tiled_upsample'] is False
    assert refiner['inputs']['use_tiled_decoder'] is True
    with TemporaryDirectory(prefix='trellis-refiner-contract-') as temporary:
        work = Path(temporary)
        phase = phase_graph(graph, HD, 'refiner', work)
        assert phase['20']['inputs'] == refiner['inputs']
        geometry = phase_graph(graph, HD, 'geometry', work)
        assert not any(node['class_type'] == 'Trellis2MeshRefiner_GGUF' for node in geometry.values())
    for profile in (GAME, TURN):
        assert not any(node['class_type'] == 'Trellis2MeshRefiner_GGUF'
                       for node in full_graph(profile).values())


def check_native_refiner_upsampling():
    """The ComfyUI refiner must retain the native path's upsampling contract."""
    import native_high_detail
    expected, calls = object(), []

    def refine_mesh(**values):
        calls.append(values)
        return [expected]

    pipeline = SimpleNamespace(refine_mesh=refine_mesh)
    with patch.object(native_high_detail, '_reset_cuda'):
        result = native_high_detail._refine(None, pipeline, object(), object(),
                                            workflow_settings('high_detail_native')['20'])
    assert result is expected and len(calls) == 1
    assert calls[0].get('use_tiled_upsample', False) is False
    assert calls[0]['use_tiled'] is True


def browser_json(original):
    """Return the actual JavaScript JSON representation, without Python type tags."""
    node = shutil.which('node')
    if node is None:
        if '--browser-json' in sys.argv:
            raise AssertionError('Node.js is required for browser JSON qualification.')
        print('Browser JSON qualification requires Node.js; rerun with --browser-json after Node setup.')
        return None
    completed = subprocess.run([node, '-e',
        "let input='';process.stdin.setEncoding('utf8');process.stdin.on('data',v=>input+=v);"
        "process.stdin.on('end',()=>process.stdout.write(JSON.stringify(JSON.parse(input))));"],
        input=json.dumps(original), capture_output=True, text=True, check=True, timeout=20)
    return json.loads(completed.stdout)


def check_paused_comfy_options():
    """Keep the paused engine's pure contracts without advertising it for new jobs."""
    import pixal3d_comfy
    from pixal3d_comfy_graph import HD, GAME, TURN
    original = {key: pixal3d_comfy.settings(key) for key in (HD, GAME, TURN)}
    wire = browser_json(original)
    if wire is None:
        return
    for key in (HD, GAME, TURN):
        assert type(wire[key]['7324']['fov']) is int
        normalized = pixal3d_comfy.settings(key, wire[key])
        assert normalized == original[key]
        assert type(normalized['7324']['fov']) is float
        if key == TURN:
            assert type(wire[key]['233']['strength']) is int
            assert type(normalized['233']['strength']) is float
        if key == HD:
            check_refiner_vae_contract(normalized)
    assert set(original) == {PIXAL_MULTIVIEW_PROFILE, GAME_MULTIVIEW_PROFILE, TURNAROUND_PROFILE}


def historical_native_options(profile):
    """The three pre-Comfy native constructions, retaining their original values."""
    if profile == GAME_MULTIVIEW_PROFILE:
        options = workflow_settings('game_asset_native', {'316': {'value': False}}, view_mode='multi')
        for stage in options.values():
            stage.pop('seed', None)
        return options
    options = native_options()
    if profile == TURNAROUND_PROFILE:
        options['25']['ultratex_size'] = 4096
    return options


NATIVE_PRESETS = {PIXAL_MULTIVIEW_PROFILE: 'high_detail_native',
                  GAME_MULTIVIEW_PROFILE: 'game_asset_native', TURNAROUND_PROFILE: 'high_detail_native'}


def browser_options():
    """The restored native recipes survive the same JSON round trip as the UI."""
    profiles = {profile['id']: profile for profile in builtin_profiles()}
    original = {key: profiles[key]['settings']['workflow_options'] for key in NATIVE_PRESETS}
    for key, values in original.items():
        assert values == historical_native_options(key)
    wire = browser_json(original)
    if wire is not None:
        for key, values in wire.items():
            normalized = workflow_settings(NATIVE_PRESETS[key], values, view_mode='multi')
            for stage in normalized.values():
                stage.pop('seed', None)
            assert normalized == original[key]
    return wire


async def check_browser_admission(module, wire, *, server):
    """Queue all restored recipes through multipart and typed REST, without inference."""
    import requests
    from PIL import Image
    from studio_workspace import read, write
    module.STUDIO.workspace.queue['paused'] = True
    module.STUDIO.workspace.save_queue()
    roles = ('front', 'left', 'back', 'right')
    payloads, files, uploads = {}, {}, {}
    for number, role in enumerate(roles, 1):
        stream = BytesIO()
        Image.new('RGBA', (16 + number, 24 + number), (number * 40, 90, 160, 255)).save(stream, format='PNG')
        payloads[role] = stream.getvalue()
        files['image' if role == 'front' else role + '_image'] = (role + '.png', payloads[role], 'image/png')
        identifier = str(number) * 32
        directory = module.STUDIO.workspace.root / 'uploads' / identifier
        directory.mkdir(parents=True)
        (directory / 'source.png').write_bytes(payloads[role])
        write(directory / 'upload.json', dict(kind='image', file='source.png', name=role + '.png'))
        uploads['upload_id' if role == 'front' else role + '_upload_id'] = identifier

    def checked(identifier, profile, angle):
        folder = module.OUTPUT / identifier
        settings = read(folder / 'settings.json')
        assert settings['workflow_id'] == NATIVE_PRESETS[profile] and settings['view_mode'] == 'multi'
        assert settings['profile']['id'] == profile
        assert settings['engine'] == 'studio_workflow' and settings['geometry_backend'] == 'pixal3d'
        assert settings['seed'] == 77 and settings['side_angle'] == angle
        assert settings['resolution'] == settings['geometry_resolution'] == (1536 if profile == TURNAROUND_PROFILE else 1024)
        assert settings['texture_size'] == (4096 if profile == TURNAROUND_PROFILE else 2048)
        assert settings['triangles'] == (12000 if profile == GAME_MULTIVIEW_PROFILE else 2000000)
        assert settings['workflow_options'] == workflow_settings(NATIVE_PRESETS[profile], wire[profile], view_mode='multi')
        assert '7003' not in settings['workflow_options'] and '7324' not in settings['workflow_options']
        assert 'workflow_nodes' not in settings
        assert [(view['role'], view['azimuth']) for view in settings['views']] == [
            ('front', 0), ('left', angle), ('back', 180), ('right', -angle)]
        for view in settings['views']:
            assert (folder / view['file']).read_bytes() == payloads[view['role']]
        assert (folder / settings['workflow_input']).read_bytes() == payloads['front']
        assert read(folder / 'status.json')['state'] == 'queued'
        assert module.STUDIO.workspace.queue['paused'] and module.STUDIO.workspace.pending(identifier)
        assert not (folder / 'model.glb').exists() and module.PROCESS is None
        assert settings.get('pixal3d_recipe') == ('turnaround_1536_v1' if profile == TURNAROUND_PROFILE else None)

    with patch.object(module, 'workflow_capability', return_value=dict(available=True, reason='')), \
            patch.object(module, 'launch_worker', side_effect=AssertionError('Paused admission must not launch GPU')) as launch:
        for profile in NATIVE_PRESETS:
            angles = (90,) if profile == TURNAROUND_PROFILE else (40, 90)
            for angle in angles:
                fields = dict(profile_id=profile, side_angle=str(angle), seed='77', name='Browser native fixture',
                              workflow_options=json.dumps(wire[profile]))
                prepared = requests.Request('POST', 'http://127.0.0.1/api/generate-multiview', data=fields,
                                            files=files).prepare()
                code, result = await request(module, 'POST', '/api/generate-multiview', server=server,
                    encoded=prepared.body, content_type=prepared.headers['Content-Type'])
                assert code == 202 and result['queued'], (profile, angle, code, result)
                checked(result['id'], profile, angle)
                code, result = await request(module, 'POST', '/api/v1/generations/multiview',
                    {**uploads, 'profile_id': profile, 'side_angle': angle, 'seed': 77,
                     'workflow_options': wire[profile]}, server=server)
                assert code == 202 and result['state'] == 'queued', (profile, angle, code, result)
                checked(result['id'], profile, angle)
        for profile in (PIXAL_MULTIVIEW_PROFILE, GAME_MULTIVIEW_PROFILE):
            partial = {key: value for key, value in uploads.items() if key in ('upload_id', 'left_upload_id')}
            code, result = await request(module, 'POST', '/api/v1/generations/multiview',
                {**partial, 'profile_id': profile, 'side_angle': 90, 'seed': 77}, server=server)
            assert code == 202, (profile, code, result)
            saved = read(module.OUTPUT / result['id'] / 'settings.json')
            assert saved['workflow_id'] == NATIVE_PRESETS[profile]
            assert [(view['role'], view['azimuth']) for view in saved['views']] == [('front', 0), ('left', 90)]
            assert (await request(module, 'POST', '/api/v1/generations/multiview',
                {'upload_id': uploads['upload_id'], 'profile_id': profile}, server=server))[0] == 400
        assert (await request(module, 'POST', '/api/v1/generations/multiview',
            {**uploads, 'profile_id': PIXAL_MULTIVIEW_PROFILE, 'workflow_options': {'7003': {'steps': 14}}},
            server=server))[0] == 400
        # A turnaround still requires four orthogonal references; regular
        # native profiles can start from the front and one additional view.
        incomplete = dict(uploads, profile_id=TURNAROUND_PROFILE, side_angle=90)
        incomplete.pop('right_upload_id')
        assert (await request(module, 'POST', '/api/v1/generations/multiview', incomplete, server=server))[0] == 400
        assert (await request(module, 'POST', '/api/v1/generations/multiview',
            {**uploads, 'profile_id': TURNAROUND_PROFILE, 'side_angle': 40}, server=server))[0] == 400
        launch.assert_not_called()


def native_options():
    defaults = workflow_settings('high_detail_native')
    for stage in defaults.values():
        stage.pop('seed', None)
    defaults['44']['geometry_backend'] = 'pixal3d'
    defaults['25'].update(texture_method='ultratex', ultratex_size=2048)
    return defaults


async def check_catalogue(module, *, server):
    previous_recipe = dict(name='High Detail - Pixal3D Multi-view', settings=dict(
        preset='high_detail_native', workflow_options=native_options()))
    previous = module.PROFILES.save(previous_recipe)
    import pixal3d_comfy
    paused = module.PROFILES.save(dict(name='Paused Comfy copy', settings=dict(
        preset=PIXAL_MULTIVIEW_PROFILE, workflow_options=pixal3d_comfy.settings(PIXAL_MULTIVIEW_PROFILE),
        multiview_only=True)), historical=True)
    initial_store = module.PROFILES.path.read_bytes()

    multi_available = False

    def capability(preset, backend=None, texture_method=None, *, view_mode='single'):
        return dict(available=view_mode == 'single' or multi_available, reason='Fixture capability by view mode')

    with patch.object(module, 'workflow_capability', side_effect=capability), \
            patch.object(module, 'workflow_advanced_capabilities', side_effect=lambda _, stages: stages):
        code, result = await request(module, 'GET', '/api/v1/profiles', server=server)
        assert code == 200, result
        profiles = {profile['id']: profile for profile in result['profiles']}
        alias = profiles[PIXAL_MULTIVIEW_PROFILE]
        assert alias['builtin'] and not alias.get('retired')
        assert alias['settings']['preset'] == 'high_detail_native'
        assert alias['settings']['multiview_only'] and alias['workflow']['multiview_only']
        assert not alias['workflow']['available']
        assert profiles[previous['id']]['workflow']['available']
        assert not profiles[previous['id']]['settings'].get('multiview_only')
        assert profiles[previous['id']]['name'] == previous['name']
        assert paused['id'] not in profiles
        assert next(p for p in module.PROFILES.archive_profiles() if p['id'] == paused['id']) == paused
        assert result['startup_profile'] == 'high_detail_native' and result['default_profile'] is None
        for key, preset in NATIVE_PRESETS.items():
            native = profiles[key]
            assert native['settings']['preset'] == preset
            assert native['settings']['workflow_options'] == historical_native_options(key)
            assert native['workflow'].get('engine') != 'ComfyUI'
            assert native['workflow']['multiview_only'] and native['settings']['multiview_only']
            assert native['settings']['resolution'] == (1536 if key == TURNAROUND_PROFILE else 1024)
            assert native['settings']['texture_size'] == (4096 if key == TURNAROUND_PROFILE else 2048)
            assert native['workflow']['target_faces'] == (12000 if key == GAME_MULTIVIEW_PROFILE else 2000000)

        def field(profile, stage_id, name):
            stage = next(stage for stage in profile['workflow']['advanced'] if stage['id'] == stage_id)
            return next(field for field in stage['fields'] if field['name'] == name)

        backend = field(alias, '44', 'geometry_backend')
        assert backend['default'] == 'pixal3d' and backend['locked']
        assert alias['settings']['geometry_backend'] == 'pixal3d'
        assert alias['settings']['texture_method'] == 'ultratex'
        assert field(alias, '25', 'texture_method')['default'] == 'ultratex'
        assert field(alias, '25', 'ultratex_size')['default'] == 2048
        assert field(profiles['high_detail_native'], '44', 'geometry_backend')['default'] == 'trellis2_gguf'

        url = '/api/profiles/' + PIXAL_MULTIVIEW_PROFILE
        assert (await request(module, 'PUT', url, previous_recipe, server=server))[0] == 403
        assert (await request(module, 'DELETE', url, server=server))[0] == 403
        assert module.PROFILES.path.read_bytes() == initial_store

        copy = dict(name='Editable multi-view fixture', settings=dict(
            preset='high_detail_native', workflow_options=native_options(), multiview_only=True))
        status, saved = await request(module, 'POST', '/api/profiles', copy, server=server)
        assert status == 201 and saved['settings']['multiview_only'], saved
        assert saved['settings']['preset'] == 'high_detail_native'
        assert saved['settings']['workflow_options'] == native_options()
        assert saved['workflow']['multiview_only'] and not saved['workflow']['available']
        assert next(profile for profile in module.PROFILES.list() if profile['id'] == previous['id']) == previous

        invalid = dict(name='Invalid fixture', settings={**copy['settings'], 'multiview_only': 'true'})
        assert (await request(module, 'POST', '/api/profiles', invalid, server=server))[0] == 400
        assert (await request(module, 'POST', '/api/profiles',
            dict(name='New paused Comfy copy', settings=paused['settings']), server=server))[0] == 400
        multi_available = True
        status, ready = await request(module, 'GET', '/api/v1/profiles', server=server)
        assert status == 200 and next(p for p in ready['profiles'] if p['id'] == alias['id'])['workflow']['available']
        turnaround = profiles['high_detail_pixal3d_turnaround']
        assert turnaround['settings']['texture_size'] == 4096
        settings = {key: turnaround['settings'][key] for key in ('preset', 'workflow_options', 'multiview_only', 'pixal3d_recipe')}
        settings['workflow_options']['25']['ultratex_size'] = 2048
        settings['workflow_options']['22']['target_face_num'] = 1_500_000
        status, editable = await request(module, 'POST', '/api/profiles',
                                         dict(name='Editable turnaround', settings=settings), server=server)
        assert status == 201 and editable['workflow']['resolution'] == 1536
        assert editable['settings']['workflow_options']['25']['ultratex_size'] == 2048
        assert editable['workflow']['target_faces'] == 1_500_000
        assert editable['workflow']['texture_size'] == 2048
        assert editable['settings']['pixal3d_recipe'] == turnaround['settings']['pixal3d_recipe']
        return saved


async def check_transfer(source, target, folder, copied):
    identifier = 'a' * 32
    model = source.OUTPUT / identifier
    model.mkdir()
    alias = next(profile for profile in builtin_profiles() if profile['id'] == PIXAL_MULTIVIEW_PROFILE)
    values = dict(name='Archive fixture', view_mode='multi', workflow_id='high_detail_native',
                  profile={'id': alias['id'], 'name': alias['name']}, workflow_options=native_options())
    (model / 'settings.json').write_text(json.dumps(values), encoding='utf-8')
    chunk = b'{"asset":{"version":"2.0"},"meshes":[{"primitives":[]}]}'
    chunk += b' ' * (-len(chunk) % 4)
    (model / 'model.glb').write_bytes(struct.pack('<4sIIII', b'glTF', 2, 20 + len(chunk), len(chunk), 0x4e4f534a) + chunk)
    archive = folder / 'collection.zip'
    build(source.OUTPUT, archive, source.STUDIO.workspace.data, source.PROFILES.archive_profiles())

    def endpoint(path):
        return next(route.endpoint for route in target.app.routes if route.path == path)

    inspect = endpoint('/api/transfers/inspect')
    restore = endpoint('/api/transfers/{identifier}/restore')
    copy = UploadFile(BytesIO(archive.read_bytes()), filename='collection.zip')
    receipt = await inspect(copy)
    restore_request = Request({'type': 'http'})
    with patch.object(restore_request, 'json', return_value={'name': 'Restored fixture'}):
        result = await restore(receipt['id'], restore_request)
    restored = json.loads((target.OUTPUT / result['ids'][0] / 'settings.json').read_text(encoding='utf-8'))
    assert restored == values
    custom = next(profile for profile in target.PROFILES.list() if profile['name'] == copied['name'])
    assert custom['settings']['multiview_only']
    assert custom['settings']['workflow_options'] == copied['settings']['workflow_options']
    assert custom['settings']['preset'] == 'high_detail_native'
    assert custom['id'] != copied['id']
    turnaround = next(profile for profile in target.PROFILES.list() if profile['name'] == 'Editable turnaround')
    assert turnaround['settings']['pixal3d_recipe'] == 'turnaround_1536_v1'
    paused = next(profile for profile in target.PROFILES.archive_profiles() if profile['name'] == 'Paused Comfy copy')
    assert paused['settings']['preset'] == PIXAL_MULTIVIEW_PROFILE
    assert paused['id'] not in {profile['id'] for profile in target.PROFILES.list()}


async def main(folder, wire=None):
    environment = {'TRELLIS_' + key: str(folder / 'desktop' / path) for key, path in (
        ('OUTPUT_DIR', 'outputs'), ('TRASH_DIR', 'trash'), ('EXPORT_DIR', 'exports'),
        ('STATE_DIR', 'state'), ('PROFILES_FILE', 'profiles.json'))}
    with patch.dict('os.environ', environment), patch('gpu_runtime.select_gpu'), patch('gpu_runtime.forward_gpu_to_wsl'), \
            patch.object(subprocess, 'check_output', side_effect=FileNotFoundError), \
            patch('fastapi.staticfiles.StaticFiles', partial(StaticFiles, check_dir=False)), \
            patch.object(CollectionPreviews, 'start', side_effect=AssertionError('Previews must not start')):
        import app
        server = PrivateStudio(folder / 'server', 'profile_fixture').studio
        assert app.PROFILES.path == folder / 'desktop' / 'profiles.json'
        assert server.PROFILES.path == folder / 'server' / 'state' / 'profiles.json'
        alias = next(p for p in builtin_profiles() if p['id'] == PIXAL_MULTIVIEW_PROFILE)
        assert alias['settings']['workflow_options'] == native_options()
        for module, mode in ((app, False), (server, True)):
            for path in ('/api/image-views/options', '/api/image-clay/options'):
                code, options = await request(module, 'GET', path, server=mode)
                assert code == 200 and type(options['ready']) is bool, (path, code, options)
        desktop_copy = await check_catalogue(app, server=False)
        assert not server.PROFILES.path.exists()
        await check_transfer(app, server, folder, desktop_copy)
        if wire is not None:
            await check_browser_admission(app, wire, server=False)
        second_server = PrivateStudio(folder / 'second-server', 'second_profile_fixture').studio
        assert not second_server.PROFILES.path.exists()
        await check_catalogue(second_server, server=True)
        if wire is not None:
            await check_browser_admission(second_server, wire, server=True)


if __name__ == '__main__':
    check_choice_numbers()
    check_refiner_vae_contract()
    check_native_refiner_upsampling()
    check_paused_comfy_options()
    wire = browser_options()
    with TemporaryDirectory(prefix='trellis-builtin-multiview-') as directory:
        asyncio.run(main(Path(directory), wire))
    print('Built-in multi-view profile, isolated workspaces and collection transfer passed.')
