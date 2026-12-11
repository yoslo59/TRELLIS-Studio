"""CPU-only reference-view transport, shared scheduling and account isolation."""
from contextlib import ExitStack
from functools import partial
import hashlib
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from fastapi.staticfiles import StaticFiles
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image_views
from image_views_api import KIND, OUTPUTS, REQUEST, SCRIPT, SOURCE, TTL, file_hash, prune
from image_views_job import run as run_worker, supervise as supervise_worker
from server_lan import PASSWORD, account, call, eventually, login, serve
from server_runtime import MIB, reserve_bytes
from server_store import Store
from studio_workspace import read, write


def reference():
    stream = io.BytesIO()
    Image.new('RGBA', (48, 64), '#a03010cc').save(stream, format='PNG')
    return stream.getvalue()


def fake_generate(source, output_dir, *, runtime_root, side_angle, seed, progress, cancelled):
    assert seed == 12345 and side_angle in (40, 90) and not cancelled()
    original = source.read_bytes()
    records = []
    for role, angle in (('left', side_angle), ('back', 180), ('right', -side_angle)):
        path = output_dir / OUTPUTS[role]
        Image.new('RGB', (768, 768), {'left': '#884422', 'back': '#446622', 'right': '#224488'}[role]).save(path, format='PNG')
        records.append(dict(role=role, azimuth=angle, filename=path.name, sha256=file_hash(path), width=768, height=768))
        progress('Creating ' + role + ' fixture', len(records) * 25)
    assert source.read_bytes() == original
    return dict(method='cpu-fixture', steps=25, guidance=4, side_angle=side_angle,
                source_sha256=file_hash(source), views=records)


class Process:
    def __init__(self):
        self.returncode = None

    def poll(self):
        return self.returncode


def fail_supervisor(folder, *, cancelled=False):
    original = (folder/SOURCE).read_bytes()
    for filename in OUTPUTS.values():
        (folder/filename).write_bytes(b'partial fixture')
    (folder/'work').mkdir()
    (folder/'work'/'temporary.bin').write_bytes(b'temporary fixture')
    write(folder/'status.json', dict(state='running', stage='Starting native child', progress=1))
    if cancelled:
        write(folder/'cancel-requested.json', dict(cancelled=True))
    startup = []

    def bootstrap():
        startup.append('bootstrap')

    def fail_boundary(*args, **kwargs):
        assert startup == ['bootstrap'], 'Native packages must load before Job setup.'
        startup.append('owned_process')
        raise OSError('Fixture native Job setup failure')

    with patch('image_views_job.bootstrap', side_effect=bootstrap) as native_packages, \
            patch('native_process.owned_process', side_effect=fail_boundary) as boundary:
        assert supervise_worker(folder) == (0 if cancelled else 1)
    native_packages.assert_called_once_with()
    assert startup == ['bootstrap', 'owned_process']
    command = boundary.call_args.args[0]
    assert '-I' in command and '-B' in command and '--engine' in command
    assert boundary.call_args.kwargs['memory_limit_bytes'] == (12*1024**3 if os.name == 'nt' else None)
    assert boundary.call_args.kwargs['cores'] == (4 if os.name == 'nt' else None)
    assert boundary.call_args.kwargs['below_normal'] is (os.name == 'nt')
    assert (folder/SOURCE).read_bytes() == original
    assert not any((folder/name).exists() for name in OUTPUTS.values())
    assert not (folder/'work').exists()
    assert read(folder/'status.json')['state'] == ('cancelled' if cancelled else 'error')


def run():
    cap = dict(available=True, reason='', method='cpu-fixture', license='Fixture', steps=25,
               guidance=4, output_resolution=768, side_angles=[40, 90], max_source_bytes=25*MIB,
               max_source_pixels=40_000_000)
    raw = reference()
    digest = hashlib.sha256(raw).hexdigest()
    with TemporaryDirectory(prefix='trellis-image-views-api-') as temporary, ExitStack() as stack:
        data = Path(temporary).resolve()
        store = Store(data/'server.sqlite3')
        profile = lambda name: {key: value for key, value in account(name).items() if key != 'password'}
        admin = store.bootstrap_admin(profile('admin'), PASSWORD)
        users = {}
        for name in ('alice', 'bob'):
            user = store.register(profile(name), PASSWORD)
            users[name] = store.update_user(admin['id'], user['id'], dict(status='active', credits=5,
                reason='Fixture', disk_limit_bytes=512*MIB))
        write(data/'queue-control.json', dict(paused=True))
        static = partial(StaticFiles, check_dir=False)
        stack.enter_context(patch('server_app.StaticFiles', static))
        stack.enter_context(patch('fastapi.staticfiles.StaticFiles', static))
        stack.enter_context(patch('collection_preview.CollectionPreviews.start'))
        stack.enter_context(patch.object(image_views, 'availability', return_value=cap))
        stack.enter_context(patch.object(image_views, 'generate_views', side_effect=fake_generate))
        stack.enter_context(patch('gpu_runtime.select_gpu'))
        stack.enter_context(patch('gpu_runtime.configure_interactive_process'))
        with serve(data) as (base, state):
            alice, _ = login(base, 'alice')
            bob, _ = login(base, 'bob')
            call(base, 'GET', '/api/image-views/options', 401)
            options = call(base, 'GET', '/api/image-views/options', client=alice).json()
            assert options['ready'] and options['credit_cost'] == 1 and options['retention_seconds'] == TTL
            assert options['output_resolution'] == 768 and options['side_angles'] == [40, 90]
            for client in (alice, bob):
                call(base, 'GET', '/api/jobs', client=client)
            a = state.runtime.workspaces[users['alice']['id']]
            b = state.runtime.workspaces[users['bob']['id']]
            files = {'image': ('source.png', raw, 'image/png')}
            payload = dict(source_sha256=digest, source_token='current-front-1', side_angle='90')

            def create(client=alice, expected=202, **fields):
                return call(base, 'POST', '/api/image-views', expected, client, files=files,
                            data={**payload, **fields})

            create(expected=400, source_token='../path')
            create(expected=400, source_sha256='invalid')
            create(expected=400, side_angle='45')
            create(expected=409, source_sha256='0'*64)
            assert not list(a.image_views.glob('[a-f0-9]'*32))
            call(base, 'POST', '/api/image-views', 403, alice, files=files, data=payload,
                 headers={'Origin': 'https://unrelated.example.test'})
            with patch.object(image_views, 'availability', return_value=dict(available=False, reason='Fixture unavailable')):
                create(expected=503)
            before = set(a.image_views.iterdir())
            used = store.get_user(users['alice']['id'])['disk_used_bytes']
            store.update_user(admin['id'], users['alice']['id'], dict(disk_limit_bytes=used+MIB))
            create(expected=413)
            assert set(a.image_views.iterdir()) == before and not a.workspace.queue['items']
            store.update_user(admin['id'], users['alice']['id'], dict(disk_limit_bytes=512*MIB, credits=0, reason='Fixture'))
            create(expected=402)
            assert set(a.image_views.iterdir()) == before and not a.workspace.queue['items']
            store.update_user(admin['id'], users['alice']['id'], dict(credits=5, reason='Fixture'))
            accepted = create(side_angle='40').json()
            identifier, status_url = accepted['id'], accepted['status_url']
            folder = a.image_views/identifier
            assert folder.is_dir() and not (a.outputs/identifier).exists()
            assert (folder/SOURCE).read_bytes() == raw
            assert read(folder/REQUEST)['side_angle'] == 40
            assert a.job_folder(identifier) == folder and a.job_spec(folder)[0] == SCRIPT
            assert reserve_bytes(read(folder/'settings.json'), SCRIPT, folder) >= 3*25*MIB
            reservation = next(row for row in store.jobs(users['alice']['id']) if row['id'] == identifier)
            assert reservation['credit_cost'] == 1 and reservation['reserve_bytes'] > 64*MIB
            call(base, 'GET', status_url, 404, bob)
            call(base, 'GET', status_url+'/image/left', 404, bob)
            call(base, 'POST', status_url+'/cancel', 404, bob)
            call(base, 'GET', status_url+'/image/left', 409, alice, params={'source_sha256': digest})
            queued = call(base, 'GET', '/api/queue', client=alice).json()['items']
            assert next(item for item in queued if item['id'] == identifier)['settings']['source_kind'] == KIND
            call(base, 'POST', status_url+'/cancel', client=alice)
            assert read(folder/'status.json')['state'] == 'cancelled' and (folder/SOURCE).read_bytes() == raw
            eventually(lambda: next(row for row in store.jobs(users['alice']['id']) if row['id'] == identifier)['state'] == 'cancelled')
            assert store.get_user(users['alice']['id'])['credits'] == 5

            stale = create().json()
            stale_folder = a.image_views/stale['id']
            (stale_folder/SOURCE).write_bytes(b'tampered')
            try:
                run_worker(stale_folder)
            except ValueError:
                pass
            else:
                raise AssertionError('Changed source was accepted')
            assert read(stale_folder/'status.json')['state'] == 'error'
            assert not any((stale_folder/name).exists() for name in OUTPUTS.values())
            eventually(lambda: next(row for row in store.jobs(users['alice']['id']) if row['id'] == stale['id'])['state'] == 'error')

            # A completed child cannot publish any of its three images before its queue process exits.
            processes, launches = [], []

            def launch(workspace):
                def start(target, script, source_id=None):
                    assert script == SCRIPT and source_id is None
                    assert not any(process.poll() is None for process in processes)
                    process = Process()
                    processes.append(process)
                    workspace.studio.PROCESS = process
                    workspace.studio.ACTIVE = target.name
                    launches.append((workspace.user_id, target.name))
                    run_worker(target)
                return start

            a.launch, b.launch = launch(a), launch(b)
            first, second = create().json(), create(bob).json()
            state.runtime.set_paused(False)
            eventually(lambda: len(launches) == 1)
            running_user, running_id = launches[0]
            client = alice if running_user == a.user_id else bob
            route = '/api/image-views/'+running_id
            assert call(base, 'GET', route, client=client).json()['state'] == 'running'
            for role in OUTPUTS:
                call(base, 'GET', route+'/image/'+role, 409, client, params={'source_sha256': digest})
            time.sleep(1.2)
            assert len(launches) == 1
            processes[0].returncode = 0
            eventually(lambda: len(launches) == 2)
            processes[1].returncode = 0
            eventually(lambda: all(row['state'] in ('done', 'error', 'cancelled') for row in store.jobs()))
            state.runtime.set_paused(True)
            for workspace, client, operation in ((a, alice, first), (b, bob, second)):
                result = call(base, 'GET', operation['status_url'], client=client).json()
                assert result['state'] == 'done' and result['source_sha256'] == digest
                assert result['source_token'] == payload['source_token'] and result['side_angle'] == 90
                assert [v['role'] for v in result['views']] == list(OUTPUTS)
                assert [v['azimuth'] for v in result['views']] == [90, 180, -90]
                saved = workspace.image_views/operation['id']
                for view in result['views']:
                    response = call(base, 'GET', view['image_url'], client=client)
                    assert response.headers['cache-control'] == 'private, no-store'
                    assert Image.open(io.BytesIO(response.content)).size == (768, 768)
                    assert hashlib.sha256(response.content).hexdigest() == view['output_sha256']
                call(base, 'GET', operation['status_url']+'/image/front', 404, client, params={'source_sha256': digest})
                call(base, 'GET', operation['status_url']+'/image/left', 409, client, params={'source_sha256': '0'*64})
                assert store.get_user(workspace.user_id)['credits'] == 4
                assert (saved/SOURCE).read_bytes() == raw
                original_output = (saved/OUTPUTS['right']).read_bytes()
                (saved/OUTPUTS['right']).write_bytes(b'tampered result')
                call(base, 'GET', result['views'][2]['image_url'], 409, client)
                (saved/OUTPUTS['right']).write_bytes(original_output)
                original_report = read(saved/'result.json')
                for malformed in ([], dict(original_report, views=original_report['views'][:2]),
                                  dict(original_report, views=[dict(role=[]) for _ in range(3)])):
                    write(saved/'result.json', malformed)
                    assert call(base, 'GET', operation['status_url'], client=client).json()['state'] == 'error'
                    call(base, 'GET', result['views'][0]['image_url'], 409, client)
                write(saved/'result.json', original_report)
            for cancelled in (False, True):
                failed = create().json()
                failed_folder = a.image_views/failed['id']
                fail_supervisor(failed_folder, cancelled=cancelled)
                expected = 'cancelled' if cancelled else 'error'
                assert call(base, 'GET', failed['status_url'], client=alice).json()['state'] == expected
                for role in OUTPUTS:
                    call(base, 'GET', failed['status_url']+'/image/'+role, 409, alice, params={'source_sha256':digest})
                eventually(lambda: next(row for row in store.jobs(users['alice']['id']) if row['id'] == failed['id'])['state'] == expected)
                assert store.get_user(users['alice']['id'])['credits'] == 4
            completed = a.image_views/first['id']
            write(completed/'settings.json', dict(read(completed/'settings.json'), expires_at=time.time()-1))
            call(base, 'GET', first['status_url'], 410, alice)
            prune(vars(a.studio), time.time())
            assert not completed.exists() and (b.image_views/second['id']/OUTPUTS['left']).is_file()
            assert not list(a.outputs.iterdir())

        from _support import isolated_workspace
        from reference_retexture_server import desktop_server
        with isolated_workspace('image-views-desktop'):
            import app
            app.STUDIO.workspace.queue['paused'] = True
            with desktop_server(app.app) as base:
                options = call(base, 'GET', '/api/image-views/options').json()
                assert options['ready'] and options['credit_cost'] == 0
                operation = call(base, 'POST', '/api/image-views', 202, files=files, data={**payload, 'side_angle':'40'}).json()
                folder = app.STUDIO.job_folder(operation['id'])
                assert folder.parent.name == 'image-views' and app.STUDIO.workspace.pending(folder.name)
                run_worker(folder)
                result = call(base, 'GET', operation['status_url']).json()
                assert result['state'] == 'done' and [v['azimuth'] for v in result['views']] == [40, 180, -40]
                for view in result['views']:
                    assert call(base, 'GET', view['image_url']).content == (folder/OUTPUTS[view['role']]).read_bytes()
                again = call(base, 'POST', '/api/image-views', 202, files=files, data=payload).json()
                call(base, 'POST', '/api/jobs/'+again['id']+'/cancel')
                assert read(app.STUDIO.job_folder(again['id'])/'status.json')['state'] == 'cancelled'
                running = call(base, 'POST', '/api/image-views', 202, files=files, data=payload).json()
                target = app.STUDIO.job_folder(running['id'])
                process = Process()
                for filename in OUTPUTS.values():
                    (target/filename).write_bytes(b'partial')
                write(target/'status.json', dict(state='running', stage='Fixture', progress=30))
                with patch.object(app, 'PROCESS', process), patch.object(app, 'ACTIVE', target.name), \
                        patch.object(app, 'stop_worker', side_effect=lambda: setattr(process, 'returncode', 0)) as stop:
                    call(base, 'POST', running['status_url']+'/cancel')
                    assert stop.call_count == 1 and process.poll() == 0
                assert read(target/'status.json')['state'] == 'cancelled'
                assert not any((target/name).exists() for name in OUTPUTS.values())
                for cancelled in (False, True):
                    failed = call(base, 'POST', '/api/image-views', 202, files=files, data=payload).json()
                    failed_folder = app.STUDIO.job_folder(failed['id'])
                    fail_supervisor(failed_folder, cancelled=cancelled)
                    assert call(base, 'GET', failed['status_url']).json()['state'] == ('cancelled' if cancelled else 'error')
                    assert not any(entry['id'] == failed['id'] for entry in call(base, 'GET', '/api/queue').json()['items'])

                for mode in ('cancel', 'stale', 'error', 'oversize', 'dimensions', 'roles', 'malformed_role', 'malformed_report', 'hash', 'angle'):
                    operation = call(base, 'POST', '/api/image-views', 202, files=files, data=payload).json()
                    target = app.STUDIO.job_folder(operation['id'])
                    def interrupt(source, output_dir, *, runtime_root, side_angle, seed, progress, cancelled):
                        report = fake_generate(source, output_dir, runtime_root=runtime_root, side_angle=side_angle,
                                               seed=seed, progress=progress, cancelled=cancelled)
                        (source.parent/'work').mkdir()
                        (source.parent/'work'/'temporary.bin').write_bytes(b'temporary')
                        if mode == 'cancel':
                            write(source.parent/'cancel-requested.json', dict(cancelled=True))
                            progress('Fixture cancellation', 75)
                        elif mode == 'stale':
                            source.write_bytes(b'changed after generation')
                        elif mode == 'error':
                            raise ValueError('Fixture engine failure')
                        elif mode == 'dimensions':
                            Image.new('RGB', (16, 16)).save(output_dir/OUTPUTS['left'], format='PNG')
                            report['views'][0]['sha256'] = file_hash(output_dir/OUTPUTS['left'])
                        elif mode == 'roles':
                            report['views'] = report['views'][:2]
                        elif mode == 'malformed_role':
                            report['views'][0]['role'] = []
                        elif mode == 'malformed_report':
                            return []
                        elif mode == 'hash':
                            report['views'][0]['sha256'] = '0'*64
                        elif mode == 'angle':
                            report['views'][0]['azimuth'] = 40
                        return report
                    with patch.object(image_views, 'generate_views', side_effect=interrupt), \
                            patch('image_views_job.MAX_IMAGE_BYTES', 1 if mode == 'oversize' else 25*MIB):
                        if mode == 'cancel':
                            run_worker(target)
                        else:
                            try:
                                run_worker(target)
                            except ValueError:
                                pass
                            else:
                                raise AssertionError('Failed operation was published')
                    assert read(target/'status.json')['state'] == ('cancelled' if mode == 'cancel' else 'error')
                    assert not any((target/name).exists() for name in OUTPUTS.values())
                    assert not (target/'work').exists() and not (target/'result.json').exists()
                    if mode != 'stale':
                        assert (target/SOURCE).read_bytes() == raw
                assert not list(app.OUTPUT.iterdir())
    print('Reference views Desktop/Server admission, auth, role/angle/source/result integrity, credits, quota rollback, cancellation, shared scheduling and expiry passed.')


if __name__ == '__main__':
    run()
