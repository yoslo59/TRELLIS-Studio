"""Private, temporary image-to-clay operations on Studio's existing compute queue."""
import asyncio
from pathlib import Path
import re
import shutil
from tempfile import TemporaryDirectory
import time
import uuid

from fastapi import File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps

from studio_workspace import ID, read, write
from image_clay_storage import (DIRECTORY, KIND, MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS,
                                OUTPUT, SCRIPT, SOURCE, TTL, discard_outputs, file_hash)

TOKEN = re.compile(r'^[A-Za-z0-9_-]{1,80}$')
SHA256 = re.compile(r'^[a-f0-9]{64}$')
TERMINAL = {'done', 'error', 'cancelled'}


def prune(g, now):
    """Expire temporary operations after 24 hours, without interrupting active work."""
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
            # Windows may still have a completed download open; retry next pass.
            pass


async def receive_image(image, destination):
    try:
        size = 0
        with destination.open('wb') as stream:
            while block := await image.read(1024**2):
                size += len(block)
                if size > MAX_IMAGE_BYTES:
                    raise HTTPException(413, 'Choose an image smaller than 25 MB.')
                stream.write(block)
        with Image.open(destination) as source:
            if (source.format not in ('PNG', 'JPEG', 'WEBP') or getattr(source, 'is_animated', False)
                    or source.width * source.height > MAX_IMAGE_PIXELS or min(source.size) < 16
                    or max(source.size) / min(source.size) > 8):
                raise ValueError()
            source.verify()
        with Image.open(destination) as source:
            oriented = ImageOps.exif_transpose(source)
            return oriented.size
    except (ValueError, OSError, Image.DecompressionBombError):
        raise HTTPException(400, 'Choose a still PNG, JPEG or WebP image up to 40 megapixels, at least 16 px on each side and at most 8:1.') from None
    finally:
        await image.close()


def install(app, g):
    import image_clay as engine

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
            raise HTTPException(404, 'Clay image no longer available.')
        info = read(folder / 'settings.json', {})
        if info.get('source_kind') != KIND:
            raise HTTPException(404)
        if info.get('expires_at', 0) <= time.time():
            raise HTTPException(410, 'This temporary clay image has expired. Generate it again.')
        return folder, info

    def state(folder, info):
        data = read(folder / 'status.json', {})
        pending = g.get('WORKSPACE_CONFIG', {}).get('publication_pending')
        active = g['active_job'](folder.name)
        publishing = active or pending and pending(folder.name)
        if data.get('state') == 'done' and publishing:
            data = dict(state='running', stage='Finishing clay image', progress=99)
        elif data.get('state') == 'running' and not publishing:
            data = dict(state='error', stage='Clay generation interrupted', progress=0,
                        error='The calculation stopped. Generate the clay image again.')
        result = dict(data, id=folder.name, source_sha256=info['source_sha256'], source_token=info['source_token'],
                      created=info['created'], expires_at=info['expires_at'], credit_cost=info['credit_cost'])
        if result.get('state') == 'done':
            report = read(folder / 'result.json', {})
            result.update(image_url=f'/api/image-clay/{folder.name}/image?source_sha256={info["source_sha256"]}',
                          output_sha256=report.get('output_sha256'), width=report.get('width'), height=report.get('height'))
        return result

    @app.get('/api/image-clay/options')
    async def options():
        cap = await asyncio.to_thread(engine.availability, g['ROOT'])
        busy = bool(g.get('TERRAIN_ACTIVE') or g.get('PROCESS') is not None and g['PROCESS'].poll() is None)
        return dict(cap, ready=bool(cap.get('available')), message=cap.get('reason', ''),
                    credit_cost=credit_cost(), busy=busy,
                    queued=sum(not item.get('cancelled') and read(studio.job_folder(item['id']) / 'status.json', {}).get('state') == 'queued'
                               for item in studio.workspace.ordered()),
                    paused=bool(studio.workspace.queue.get('paused')), retention_seconds=TTL)

    @app.post('/api/image-clay', status_code=202)
    async def create(image: UploadFile = File(...), source_sha256: str = Form(...), source_token: str = Form(...)):
        if not SHA256.fullmatch(source_sha256) or not TOKEN.fullmatch(source_token):
            await image.close()
            raise HTTPException(400, 'Refresh the source image before generating clay.')
        async with g['LOCK']:
            if g.get('SHUTTING_DOWN'):
                raise HTTPException(503, 'Studio is stopping.')
            cap = await asyncio.to_thread(engine.availability, g['ROOT'])
            if not cap.get('available'):
                await image.close()
                raise HTTPException(503, cap.get('reason') or 'Clay generation is unavailable.')
            checked_root()
            identifier = uuid.uuid4().hex
            candidate = root / identifier
            with TemporaryDirectory(prefix='.clay-', dir=root) as temporary:
                staged = Path(temporary)
                dimensions = await receive_image(image, staged / SOURCE)
                actual = await asyncio.to_thread(file_hash, staged / SOURCE)
                if actual != source_sha256:
                    raise HTTPException(409, 'The source image changed during upload. Generate clay from the current image.')
                now = time.time()
                info = dict(source_kind=KIND, name='Clay image', created=now, expires_at=now + TTL,
                            source_sha256=actual, source_token=source_token,
                            width=dimensions[0], height=dimensions[1], credit_cost=credit_cost())
                write(staged / 'settings.json', info)
                write(staged / 'clay-request.json', dict(source_sha256=actual, seed=12345))
                write(staged / 'status.json', dict(state='queued', stage='Waiting to generate clay', progress=0, operation=KIND))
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
                        status_url=f'/api/image-clay/{identifier}', credit_cost=info['credit_cost'],
                        expires_at=info['expires_at'])

    @app.get('/api/image-clay/{identifier}')
    async def status(identifier: str):
        folder, info = lookup(identifier)
        return state(folder, info)

    @app.get('/api/image-clay/{identifier}/image')
    async def image_file(identifier: str, source_sha256: str = ''):
        folder, info = lookup(identifier)
        if source_sha256 != info['source_sha256']:
            raise HTTPException(409, 'This clay image belongs to a different source image.')
        if state(folder, info).get('state') != 'done':
            raise HTTPException(409, 'The clay image is not ready.')
        source, target = folder / SOURCE, folder / OUTPUT
        report = read(folder / 'result.json', {})
        if (source.is_symlink() or target.is_symlink() or not source.is_file() or not target.is_file()
                or source.resolve() != source or target.resolve() != target
                or await asyncio.to_thread(file_hash, source) != info['source_sha256']
                or await asyncio.to_thread(file_hash, target) != report.get('output_sha256')):
            raise HTTPException(409, 'The saved source or clay image changed. Generate it again.')
        return FileResponse(target, media_type='image/png', filename='clay-reference.png',
                            headers={'Cache-Control': 'private, no-store', 'ETag': '"' + report['output_sha256'] + '"'})

    @app.post('/api/image-clay/{identifier}/cancel')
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
            write(folder / 'status.json', dict(state='cancelled', stage='Clay generation cancelled', progress=0, operation=KIND))
            return dict(ok=True)

    g.update(cancel_image_clay=cancel, image_clay_operation=status)
