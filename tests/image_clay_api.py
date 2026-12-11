"""CPU-only image-clay transport, source binding, shared scheduling and account isolation."""
from contextlib import ExitStack
from functools import partial
import hashlib
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch

from fastapi.staticfiles import StaticFiles
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image_clay
from image_clay_api import KIND, OUTPUT, SCRIPT, SOURCE, TTL, file_hash, prune
from image_clay_job import run as run_worker
from server_lan import PASSWORD, account, call, eventually, login, serve
from server_runtime import MIB, reserve_bytes
from server_store import Store
from studio_workspace import read, write


def reference():
    stream = io.BytesIO()
    Image.new('RGBA', (48, 64), '#a03010cc').save(stream, format='PNG')
    return stream.getvalue()


def fake_generate(source, output, *, runtime_root, seed, progress, cancelled):
    assert seed == 12345 and not cancelled()
    original = source.read_bytes()
    progress('Creating clay fixture', 50)
    with Image.open(source) as image:
        Image.new('RGBA', image.size, '#999999cc').save(output, format='PNG')
    assert source.read_bytes() == original
    return dict(method='cpu-fixture', steps=25, guidance=4, output_resolution=1024)


class Process:
    def __init__(self):
        self.returncode = None

    def poll(self):
        return self.returncode


def run():
    cap = dict(available=True, reason='', method='cpu-fixture', license='Fixture', steps=25,
               guidance=4, output_resolution=1024, max_source_bytes=25*MIB, max_source_pixels=40_000_000)
    raw = reference()
    digest = hashlib.sha256(raw).hexdigest()
    with TemporaryDirectory(prefix='trellis-image-clay-api-') as temporary, ExitStack() as stack:
        data = Path(temporary).resolve()
        store = Store(data/'server.sqlite3')
        profile = lambda name: {key: value for key, value in account(name).items() if key != 'password'}
        admin = store.bootstrap_admin(profile('admin'), PASSWORD)
        users = {}
        for name in ('alice', 'bob'):
            user = store.register(profile(name), PASSWORD)
            users[name] = store.update_user(admin['id'], user['id'], dict(status='active', credits=5, reason='Fixture',
                                                                      disk_limit_bytes=512*MIB))
        write(data/'queue-control.json', dict(paused=True))
        static = partial(StaticFiles, check_dir=False)
        stack.enter_context(patch('server_app.StaticFiles', static))
        stack.enter_context(patch('fastapi.staticfiles.StaticFiles', static))
        stack.enter_context(patch('collection_preview.CollectionPreviews.start'))
        stack.enter_context(patch.object(image_clay, 'availability', return_value=cap))
        stack.enter_context(patch.object(image_clay, 'generate_clay', side_effect=fake_generate))
        stack.enter_context(patch('gpu_runtime.select_gpu'))
        stack.enter_context(patch('gpu_runtime.configure_interactive_process'))
        with serve(data) as (base, state):
            alice, _ = login(base, 'alice')
            bob, _ = login(base, 'bob')
            call(base, 'GET', '/api/image-clay/options', 401)
            options = call(base, 'GET', '/api/image-clay/options', client=alice).json()
            assert options['ready'] and options['credit_cost'] == 1 and options['retention_seconds'] == TTL
            for client in (alice, bob):
                call(base, 'GET', '/api/jobs', client=client)
            a = state.runtime.workspaces[users['alice']['id']]
            b = state.runtime.workspaces[users['bob']['id']]
            files = {'image': ('source.png', raw, 'image/png')}
            payload = dict(source_sha256=digest, source_token='current-front-1')

            def create(client=alice, expected=202, **fields):
                return call(base, 'POST', '/api/image-clay', expected, client, files=files,
                            data={**payload, **fields})

            create(expected=400, source_token='../path')
            create(expected=400, source_sha256='invalid')
            create(expected=409, source_sha256='0'*64)
            assert not list(a.image_clay.glob('[a-f0-9]'*32))
            call(base, 'POST', '/api/image-clay', 403, alice, files=files, data=payload,
                 headers={'Origin': 'https://unrelated.example.test'})
            with patch.object(image_clay, 'availability', return_value=dict(available=False, reason='Fixture unavailable')):
                create(expected=503)
            before = set(a.image_clay.iterdir())
            used = store.get_user(users['alice']['id'])['disk_used_bytes']
            store.update_user(admin['id'], users['alice']['id'], dict(disk_limit_bytes=used+MIB))
            create(expected=413)
            assert set(a.image_clay.iterdir()) == before and not a.workspace.queue['items']
            store.update_user(admin['id'], users['alice']['id'], dict(disk_limit_bytes=512*MIB, credits=0, reason='Fixture'))
            create(expected=402)
            assert set(a.image_clay.iterdir()) == before and not a.workspace.queue['items']
            store.update_user(admin['id'], users['alice']['id'], dict(credits=5, reason='Fixture'))
            accepted = create().json()
            identifier, status_url = accepted['id'], accepted['status_url']
            folder = a.image_clay/identifier
            assert folder.is_dir() and not (a.outputs/identifier).exists()
            assert (folder/SOURCE).read_bytes() == raw
            assert a.job_folder(identifier) == folder and a.job_spec(folder)[0] == SCRIPT
            assert reserve_bytes(read(folder/'settings.json'), SCRIPT, folder) == 64*MIB+48*64*12
            reservation = next(row for row in store.jobs(users['alice']['id']) if row['id'] == identifier)
            assert reservation['credit_cost'] == 1 and reservation['reserve_bytes'] > 64*MIB
            call(base, 'GET', status_url, 404, bob)
            call(base, 'GET', status_url+'/image', 404, bob)
            call(base, 'POST', status_url+'/cancel', 404, bob)
            call(base, 'GET', status_url+'/image', 409, alice, params={'source_sha256': digest})
            queued = call(base, 'GET', '/api/queue', client=alice).json()['items']
            assert next(item for item in queued if item['id'] == identifier)['settings']['source_kind'] == KIND
            call(base, 'POST', status_url+'/cancel', client=alice)
            assert read(folder/'status.json')['state'] == 'cancelled' and (folder/SOURCE).read_bytes() == raw
            eventually(lambda: next(row for row in store.jobs(users['alice']['id']) if row['id'] == identifier)['state'] == 'cancelled')
            assert store.get_user(users['alice']['id'])['credits'] == 5

            # The worker rejects tampered input and never publishes stale pixels.
            stale = create().json()
            stale_folder = a.image_clay/stale['id']
            (stale_folder/SOURCE).write_bytes(b'tampered')
            try:
                run_worker(stale_folder)
            except ValueError:
                pass
            else:
                raise AssertionError('Changed source was accepted')
            assert read(stale_folder/'status.json')['state'] == 'error' and not (stale_folder/OUTPUT).exists()
            eventually(lambda: next(row for row in store.jobs(users['alice']['id']) if row['id'] == stale['id'])['state'] == 'error')

            # One running process, including its done-before-exit window, blocks the other account.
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

            a.launch = launch(a)
            b.launch = launch(b)
            first = create().json()
            second = create(bob).json()
            state.runtime.set_paused(False)
            eventually(lambda: len(launches) == 1)
            running_user, running_id = launches[0]
            client = alice if running_user == a.user_id else bob
            route = '/api/image-clay/'+running_id
            assert call(base, 'GET', route, client=client).json()['state'] == 'running'
            call(base, 'GET', route+'/image', 409, client, params={'source_sha256': digest})
            time.sleep(1.2)
            assert len(launches) == 1
            processes[0].returncode = 0
            eventually(lambda: len(launches) == 2)
            processes[1].returncode = 0
            eventually(lambda: all(row['state'] in ('done', 'error', 'cancelled') for row in store.jobs()))
            state.runtime.set_paused(True)
            for workspace, client, operation in ((a, alice, first), (b, bob, second)):
                data = call(base, 'GET', operation['status_url'], client=client).json()
                assert data['state'] == 'done' and data['source_sha256'] == digest
                assert data['source_token'] == payload['source_token'] and (data['width'], data['height']) == (48, 64)
                image = call(base, 'GET', data['image_url'], client=client)
                assert image.headers['cache-control'] == 'private, no-store' and Image.open(io.BytesIO(image.content)).size == (48, 64)
                call(base, 'GET', operation['status_url']+'/image', 409, client, params={'source_sha256': '0'*64})
                assert store.get_user(workspace.user_id)['credits'] == 4
                saved = workspace.image_clay/operation['id']
                assert (saved/SOURCE).read_bytes() == raw
                original_output = (saved/OUTPUT).read_bytes()
                (saved/OUTPUT).write_bytes(b'tampered result')
                call(base, 'GET', data['image_url'], 409, client)
                (saved/OUTPUT).write_bytes(original_output)
            # An expired result cannot be downloaded and is pruned only from this account's temp area.
            completed = a.image_clay/first['id']
            info = read(completed/'settings.json')
            write(completed/'settings.json', dict(info, expires_at=time.time()-1))
            call(base, 'GET', first['status_url'], 410, alice)
            prune(vars(a.studio), time.time())
            assert not completed.exists() and (b.image_clay/second['id']/OUTPUT).is_file()
            assert a.outputs.is_dir() and not list(a.outputs.iterdir())

        # Same routes, immutable uploads and operation dispatch in Desktop, with no credit cost.
        from _support import isolated_workspace
        from reference_retexture_server import desktop_server
        with isolated_workspace('image-clay-desktop'):
            import app
            app.STUDIO.workspace.queue['paused'] = True
            with desktop_server(app.app) as base:
                opts = call(base, 'GET', '/api/image-clay/options').json()
                assert opts['ready'] and opts['credit_cost'] == 0
                operation = call(base, 'POST', '/api/image-clay', 202, files=files, data=payload).json()
                folder = app.STUDIO.job_folder(operation['id'])
                assert folder.parent.name == 'image-clay' and app.STUDIO.workspace.pending(folder.name)
                run_worker(folder)
                result = call(base, 'GET', operation['status_url']).json()
                assert result['state'] == 'done' and call(base, 'GET', result['image_url']).content == (folder/OUTPUT).read_bytes()
                again = call(base, 'POST', '/api/image-clay', 202, files=files, data=payload).json()
                call(base, 'POST', '/api/jobs/'+again['id']+'/cancel')
                assert read(app.STUDIO.job_folder(again['id'])/'status.json')['state'] == 'cancelled'
                # Active cancellation stops only this operation and removes a partial result.
                running = call(base, 'POST', '/api/image-clay', 202, files=files, data=payload).json()
                target = app.STUDIO.job_folder(running['id'])
                process = Process()
                (target/OUTPUT).write_bytes(b'partial')
                write(target/'status.json', dict(state='running', stage='Fixture', progress=30))
                with patch.object(app, 'PROCESS', process), patch.object(app, 'ACTIVE', target.name), \
                        patch.object(app, 'stop_worker', side_effect=lambda: setattr(process, 'returncode', 0)) as stop:
                    call(base, 'POST', running['status_url']+'/cancel')
                    assert stop.call_count == 1 and process.poll() == 0
                assert read(target/'status.json')['state'] == 'cancelled'
                assert not (target/OUTPUT).exists() and (target/SOURCE).read_bytes() == raw

                # Cooperative cancellation and a source changed during inference cannot publish outputs.
                for mode in ('cancel', 'stale', 'error', 'oversize', 'dimensions'):
                    operation = call(base, 'POST', '/api/image-clay', 202, files=files, data=payload).json()
                    target = app.STUDIO.job_folder(operation['id'])
                    def interrupt(source, output, *, runtime_root, seed, progress, cancelled):
                        fake_generate(source, output, runtime_root=runtime_root, seed=seed, progress=progress, cancelled=cancelled)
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
                            Image.new('RGBA', (16, 16), '#999999ff').save(output, format='PNG')
                        return {}
                    with patch.object(image_clay, 'generate_clay', side_effect=interrupt), \
                            patch('image_clay_job.MAX_IMAGE_BYTES', 1 if mode == 'oversize' else 25*MIB):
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
                    assert not (target/OUTPUT).exists() and not (target/'work').exists()
                    assert not (target/'result.json').exists()
                    if mode != 'stale':
                        assert (target/SOURCE).read_bytes() == raw
                assert not list(app.OUTPUT.iterdir())
    print('Image clay Desktop/Server admission, auth, source/output fingerprints, credits, quota rollback, cancellation, shared scheduling and expiry passed.')


if __name__ == '__main__':
    run()
