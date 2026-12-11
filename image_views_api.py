"""Temporary reference-view generation on Studio's existing private compute queue."""
import asyncio
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import time
import uuid

from fastapi import File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse

from image_clay_api import SHA256, TOKEN, TERMINAL, receive_image
from image_views_storage import (DIRECTORY, KIND, MAX_IMAGE_BYTES, OUTPUTS, REQUEST, RESOLUTION,
                                 ROLES, SCRIPT, SOURCE, TTL, discard_outputs, file_hash)
from studio_workspace import ID, read, write


def prune(g, now):
    """Expire owned temporary views without interrupting computation/publication."""
    studio = g['STUDIO']
    root = studio.workspace.root.resolve() / DIRECTORY
    if not root.is_dir() or root.resolve() != root:
        return
    for folder in root.iterdir():
        if not ID.fullmatch(folder.name) or not folder.is_dir() or folder.resolve() != folder:
            continue
        info = read(folder / 'settings.json', {})
        if info.get('source_kind') != KIND or info.get('expires_at', now + TTL) > now:
            continue
        pending = g.get('WORKSPACE_CONFIG', {}).get('publication_pending')
        if g['active_job'](folder.name) or pending and pending(folder.name):
            continue
        studio.cancel_pending(folder.name, folder)
        handle = g.get('LOG_HANDLE')
        if handle and Path(handle.name) == folder / 'generation.log':
            handle.close()
            g['LOG_HANDLE'] = None
        try:
            shutil.rmtree(folder)
        except PermissionError:
            pass


def result_views(folder, info):
    """Accept only the complete fixed role/filename/dimension result contract."""
    report = read(folder / 'result.json', {})
    if not isinstance(report, dict):
        return None
    records = report.get('views')
    if (report.get('source_sha256') != info['source_sha256']
            or report.get('source_token') != info['source_token']
            or report.get('side_angle') != info['side_angle']
            or not isinstance(records, list) or len(records) != len(ROLES)):
        return None
    if any(not isinstance(item, dict) or not isinstance(item.get('role'), str) for item in records):
        return None
    by_role = {item['role']: item for item in records}
    if set(by_role) != set(ROLES):
        return None
    angles = {'left': info['side_angle'], 'back': 180, 'right': -info['side_angle']}
    for role, record in by_role.items():
        if (record.get('filename') != OUTPUTS[role] or record.get('azimuth') != angles[role]
                or record.get('width') != RESOLUTION or record.get('height') != RESOLUTION
                or not isinstance(record.get('sha256'), str) or not SHA256.fullmatch(record['sha256'])):
            return None
    return [by_role[role] for role in ROLES]


def install(app, g):
    import image_views as engine

    studio = g['STUDIO']
    root = studio.workspace.root.resolve() / DIRECTORY

    def credit_cost():
        return int(g.get('WORKSPACE_CONFIG', {}).get('compute_credit_cost', 1)) if g.get('WORKSPACE_CONFIG') else 0

    def checked_root():
        if root.resolve() != root:
            raise HTTPException(403, 'Invalid image operation directory.')
        root.mkdir(parents=True, exist_ok=True)

    def lookup(identifier):
        if not ID.fullmatch(identifier):
            raise HTTPException(404)
        folder = root / identifier
        if root.resolve() != root or folder.resolve() != folder or not folder.is_dir():
            raise HTTPException(404, 'Generated views are no longer available.')
        info = read(folder / 'settings.json', {})
        if info.get('source_kind') != KIND:
            raise HTTPException(404)
        if info.get('expires_at', 0) <= time.time():
            raise HTTPException(410, 'These temporary views have expired. Generate them again.')
        return folder, info

    def state(folder, info):
        data = read(folder / 'status.json', {})
        pending = g.get('WORKSPACE_CONFIG', {}).get('publication_pending')
        publishing = g['active_job'](folder.name) or pending and pending(folder.name)
        if data.get('state') == 'done' and publishing:
            data = dict(state='running', stage='Finishing reference views', progress=99)
        elif data.get('state') == 'running' and not publishing:
            data = dict(state='error', stage='View generation interrupted', progress=0,
                        error='The calculation stopped. Generate the views again.')
        elif data.get('state') == 'done' and result_views(folder, info) is None:
            data = dict(state='error', stage='Generated views are incomplete', progress=0,
                        error='The saved result changed or is incomplete. Generate the views again.')
        result = dict(data, id=folder.name, source_sha256=info['source_sha256'], source_token=info['source_token'],
                      side_angle=info['side_angle'], created=info['created'], expires_at=info['expires_at'],
                      credit_cost=info['credit_cost'])
        if result.get('state') == 'done':
            result['views'] = [dict(role=item['role'], azimuth=item['azimuth'],
                image_url=f'/api/image-views/{folder.name}/image/{item["role"]}?source_sha256={info["source_sha256"]}',
                output_sha256=item['sha256'], width=item['width'], height=item['height'])
                for item in result_views(folder, info)]
        return result

    @app.get('/api/image-views/options')
    async def options():
        cap = await asyncio.to_thread(engine.availability, g['ROOT'])
        busy = bool(g.get('TERRAIN_ACTIVE') or g.get('PROCESS') is not None and g['PROCESS'].poll() is None)
        return dict(cap, ready=bool(cap.get('available')), message=cap.get('reason', ''),
                    credit_cost=credit_cost(), busy=busy,
                    queued=sum(not item.get('cancelled') and read(studio.job_folder(item['id']) / 'status.json', {}).get('state') == 'queued'
                               for item in studio.workspace.ordered()),
                    paused=bool(studio.workspace.queue.get('paused')), retention_seconds=TTL)

    @app.post('/api/image-views', status_code=202)
    async def create(image: UploadFile = File(...), source_sha256: str = Form(...),
                     source_token: str = Form(...), side_angle: int = Form(90)):
        try:
            if not SHA256.fullmatch(source_sha256) or not TOKEN.fullmatch(source_token):
                raise HTTPException(400, 'Refresh the source image before generating views.')
            if side_angle not in (40, 90):
                raise HTTPException(400, 'Choose side views at 40 or 90 degrees.')
            async with g['LOCK']:
                if g.get('SHUTTING_DOWN'):
                    raise HTTPException(503, 'Studio is stopping.')
                cap = await asyncio.to_thread(engine.availability, g['ROOT'])
                if not cap.get('available'):
                    raise HTTPException(503, cap.get('reason') or 'View generation is unavailable.')
                checked_root()
                identifier = uuid.uuid4().hex
                candidate = root / identifier
                with TemporaryDirectory(prefix='.views-', dir=root) as temporary:
                    staged = Path(temporary)
                    dimensions = await receive_image(image, staged / SOURCE)
                    actual = await asyncio.to_thread(file_hash, staged / SOURCE)
                    if actual != source_sha256:
                        raise HTTPException(409, 'The source image changed during upload. Generate views from the current image.')
                    now = time.time()
                    info = dict(source_kind=KIND, name='Reference views', created=now, expires_at=now + TTL,
                                source_sha256=actual, source_token=source_token, side_angle=side_angle,
                                width=dimensions[0], height=dimensions[1], output_width=RESOLUTION,
                                output_height=RESOLUTION, credit_cost=credit_cost())
                    write(staged / 'settings.json', info)
                    write(staged / REQUEST, dict(source_sha256=actual, seed=12345, side_angle=side_angle))
                    write(staged / 'status.json', dict(state='queued', stage='Waiting to generate reference views', progress=0, operation=KIND))
                    staged.rename(candidate)
                try:
                    if g.get('WORKSPACE_CONFIG'):
                        g['launch_worker'](candidate, SCRIPT)
                    else:
                        studio.workspace.enqueue(identifier)
                except Exception:
                    shutil.rmtree(candidate)
                    raise
                return dict(id=identifier, state='queued', source_sha256=actual, source_token=source_token,
                            side_angle=side_angle, status_url=f'/api/image-views/{identifier}',
                            credit_cost=info['credit_cost'], expires_at=info['expires_at'])
        finally:
            await image.close()

    @app.get('/api/image-views/{identifier}')
    async def status(identifier: str):
        folder, info = lookup(identifier)
        return state(folder, info)

    @app.get('/api/image-views/{identifier}/image/{role}')
    async def image_file(identifier: str, role: str, source_sha256: str = ''):
        folder, info = lookup(identifier)
        if role not in OUTPUTS:
            raise HTTPException(404)
        if source_sha256 != info['source_sha256']:
            raise HTTPException(409, 'These views belong to a different source image.')
        if state(folder, info).get('state') != 'done':
            raise HTTPException(409, 'The generated views are not ready.')
        records = result_views(folder, info)
        if records is None:
            raise HTTPException(409, 'The saved result is incomplete. Generate the views again.')
        record = next(item for item in records if item['role'] == role)
        source, target = folder / SOURCE, folder / OUTPUTS[role]
        if (source.is_symlink() or target.is_symlink() or not source.is_file() or not target.is_file()
                or source.resolve() != source or target.resolve() != target
                or target.stat().st_size > MAX_IMAGE_BYTES
                or await asyncio.to_thread(file_hash, source) != info['source_sha256']
                or await asyncio.to_thread(file_hash, target) != record['sha256']):
            raise HTTPException(409, 'The saved source or generated image changed. Generate the views again.')
        return FileResponse(target, media_type='image/png', filename=role + '-reference.png',
                            headers={'Cache-Control': 'private, no-store', 'ETag': '"' + record['sha256'] + '"'})

    @app.post('/api/image-views/{identifier}/cancel')
    async def cancel(identifier: str):
        async with g['LOCK']:
            folder, info = lookup(identifier)
            if read(folder / 'status.json', {}).get('state') in TERMINAL:
                return dict(ok=True)
            write(folder / 'cancel-requested.json', dict(cancelled=True))
            if g.get('ACTIVE') == identifier and g['active_job'](identifier):
                await asyncio.to_thread(g['stop_worker'])
                handle = g.get('LOG_HANDLE')
                if handle:
                    handle.close()
                    g['LOG_HANDLE'] = None
            for entry in studio.workspace.queue['items']:
                if entry['id'] == identifier:
                    entry['cancelled'] = True
            studio.workspace.save_queue()
            await asyncio.to_thread(discard_outputs, folder)
            write(folder / 'status.json', dict(state='cancelled', stage='View generation cancelled', progress=0, operation=KIND))
            return dict(ok=True)

    g.update(cancel_image_views=cancel, image_views_operation=status)
