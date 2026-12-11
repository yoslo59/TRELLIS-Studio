import assert from 'node:assert/strict';
import {test} from 'node:test';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {createImageClay} from '../web/image-clay.js';

const digest = value => createHash('sha256').update(value).digest('hex');
const png = Buffer.from('fake PNG payload for transport-only UI tests');
const deferred = () => {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return {promise, resolve};
};
const tick = () => new Promise(resolve => setImmediate(resolve));

function fixture({apiOverride, fetchOverride, ready = true} = {}) {
  const elements = new Map();
  const ids = ['generateClay', 'cancelClay', 'previewClay', 'clayGenerationStatus',
    'clayGenerationProgress', 'clayPreviewDialog', 'clayGenerationHelp', 'closeClayPreview',
    'clayPreviewColor', 'clayPreviewImage'];
  for (const id of ids) elements.set(id, {id, dataset: {}, hidden: false, disabled: false,
    textContent: '', open: false, events: {}, addEventListener(name, callback) { this.events[name] = callback; },
    removeAttribute() {}, close() { this.open = false; this.events.close?.(); }, showModal() { this.open = true; }});
  globalThis.document = {getElementById: id => elements.get(id)};
  const windowEvents = {};
  globalThis.window = {addEventListener(name, callback) { windowEvents[name] = callback; }};
  globalThis.location = {origin: 'http://studio.test'};
  const source = new File(['original color bytes'], 'source.webp', {type: 'image/webp'});
  const multiview = {frontFile: source, clayFile: null, needsClay: true,
    accept(role, file) { assert.equal(role, 'clay'); if (this.needsClay) this.clayFile = file; },
    discardClay(file) { if (this.clayFile === file) this.clayFile = null; }};
  const calls = [];
  let submitted;
  const api = async (url, options) => {
    calls.push([url, options]);
    if (url.endsWith('/options')) return {ready, credit_cost: 1, message: ready ? '' : 'UltraTex is missing.'};
    if (url === '/api/image-clay' && options?.method === 'POST') {
      submitted = {id: 'operation1', source_sha256: options.body.get('source_sha256'), source_token: options.body.get('source_token')};
    }
    const overridden = apiOverride?.(url, options, submitted);
    if (overridden !== undefined) return overridden;
    if (url.endsWith('/cancel')) return {state: 'cancelled'};
    if (url === '/api/image-clay') return {...submitted, state: 'queued'};
    return {...submitted, state: 'done', image_url: '/api/image-clay/operation1/image', output_sha256: digest(png)};
  };
  const fetchImage = fetchOverride || (async (url, options) => {
    assert.equal(url, 'http://studio.test/api/image-clay/operation1/image');
    assert.equal(options.credentials, 'same-origin');
    return {ok: true, blob: async () => new Blob([png], {type: 'image/png'})};
  });
  const tool = createImageClay({api, multiview, fetchImage, pollMs: 1});
  return {tool, multiview, calls, source, elements, windowEvents};
}

test('a completed operation checks source identity and output integrity, then fills only clay', async () => {
  const f = fixture();
  await tick();
  assert.match(f.elements.get('generateClay').textContent, /1 credit/);
  await f.tool.start();
  assert.equal(f.multiview.frontFile, f.source);
  assert.equal(f.multiview.clayFile.name, 'source-clay.png');
  assert.deepEqual(Buffer.from(await f.multiview.clayFile.arrayBuffer()), png);
  const post = f.calls.find(([url]) => url === '/api/image-clay')[1].body;
  assert.equal(post.get('source_sha256'), digest('original color bytes'));
  assert.equal(f.tool.busy, false);
  // The generated clay is invalidated when its source is replaced.
  f.multiview.frontFile = new File(['new source'], 'new.png', {type: 'image/png'});
  f.tool.sync();
  assert.equal(f.multiview.clayFile, null);
});

test('changing source while POST is in flight cancels the returned operation and never applies it', async () => {
  const posted = deferred(), response = deferred();
  const f = fixture({apiOverride(url, options, submitted) {
    if (url === '/api/image-clay') { posted.resolve(submitted); return response.promise; }
  }});
  await tick();
  const pending = f.tool.start();
  const submitted = await posted.promise;
  f.multiview.frontFile = new File(['other'], 'other.png', {type: 'image/png'});
  f.tool.sync();
  response.resolve(submitted);
  await pending;
  assert.equal(f.multiview.clayFile, null);
  assert.ok(f.calls.some(([url]) => url === '/api/image-clay/operation1/cancel'));
});

test('a manual clay replacement during image download wins over the generated result', async () => {
  const downloading = deferred(), image = deferred();
  const f = fixture({fetchOverride: async () => { downloading.resolve(); return image.promise; }});
  await tick();
  const pending = f.tool.start();
  await downloading.promise;
  const manual = new File(['manual'], 'manual.png', {type: 'image/png'});
  f.multiview.clayFile = manual;
  f.tool.sync();
  image.resolve({ok: true, blob: async () => new Blob([png], {type: 'image/png'})});
  await pending;
  assert.equal(f.multiview.clayFile, manual);
  assert.ok(f.calls.some(([url]) => url.endsWith('/cancel')));
});

test('cancellation prevents a late successful poll from replacing an existing reference', async () => {
  const polling = deferred(), status = deferred();
  let result;
  const f = fixture({apiOverride(url, options, submitted) {
    if (url === '/api/image-clay/operation1') { result = submitted; polling.resolve(); return status.promise; }
  }});
  await tick();
  const manual = new File(['existing clay'], 'old.png', {type: 'image/png'});
  f.multiview.clayFile = manual;
  const pending = f.tool.start();
  await polling.promise;
  await f.tool.cancel();
  status.resolve({...result, state: 'done', image_url: '/api/image-clay/operation1/image', output_sha256: digest(png)});
  await pending;
  assert.equal(f.multiview.clayFile, manual);
  assert.equal(f.tool.busy, false);
});

test('a mismatched source or modified output is rejected without replacing the input', async () => {
  for (const altered of [{source_token: 'wrong-token'}, {output_sha256: '0'.repeat(64)}]) {
    const f = fixture({apiOverride(url, options, submitted) {
      if (url === '/api/image-clay/operation1') return {...submitted, state: 'done',
        image_url: '/api/image-clay/operation1/image', output_sha256: digest(png), ...altered};
    }});
    await tick();
    await f.tool.start();
    assert.equal(f.multiview.clayFile, null);
    assert.equal(f.elements.get('clayGenerationStatus').dataset.error, 'true');
    assert.equal(f.tool.busy, false);
  }
});

test('unavailable runtime and profiles without a clay slot cannot submit', async () => {
  for (const ready of [false, true]) {
    const f = fixture({ready});
    if (ready) f.multiview.needsClay = false;
    await tick();
    await f.tool.start();
    assert.ok(!f.calls.some(([url]) => url === '/api/image-clay'));
  }
});

test('changing color in another profile also clears the previously generated clay', async () => {
  const f = fixture();
  await tick();
  await f.tool.start();
  assert.ok(f.multiview.clayFile);
  f.multiview.needsClay = false;
  f.tool.sync();
  f.multiview.frontFile = new File(['replacement in another workflow'], 'other.png', {type: 'image/png'});
  f.tool.sync();
  f.multiview.needsClay = true;
  f.tool.sync();
  assert.equal(f.multiview.clayFile, null);
});

test('leaving a page releases UI busy state and rejects late results after a cache restore', async () => {
  const polling = deferred(), status = deferred();
  let result;
  const requests = [];
  const f = fixture({apiOverride(url, options, submitted) {
    if (url === '/api/image-clay/operation1') { result = submitted; polling.resolve(); return status.promise; }
  }, fetchOverride: async (url, options) => { requests.push([url, options]); return {ok: true}; }});
  await tick();
  const pending = f.tool.start();
  await polling.promise;
  f.windowEvents.pagehide();
  assert.equal(f.tool.busy, false);
  assert.equal(f.elements.get('generateClay').disabled, false);
  assert.equal(requests[0][0], '/api/image-clay/operation1/cancel');
  assert.equal(requests[0][1].keepalive, true);
  status.resolve({...result, state: 'done', image_url: '/api/image-clay/operation1/image', output_sha256: digest(png)});
  await pending;
  assert.equal(f.multiview.clayFile, null);
});

test('the real Studio button refresh computes readiness after a reentrant clay invalidation', () => {
  const source = readFileSync(new URL('../web/studio.js', import.meta.url), 'utf8');
  const body = source.slice(source.indexOf('function updateButtons(){'), source.indexOf("\n$('copyReferencePrompt')"));
  const nodes = new Map();
  const $ = id => {
    if (!nodes.has(id)) nodes.set(id, {options: [], hidden: false, disabled: false});
    return nodes.get(id);
  };
  let clayPresent = true;
  const scope = {$, profileControls: {workflow: {available: true}, budget: () => ({texture_size: 2048, resolution: 1024})},
    jobOf: () => null, multiview: {direct3d: true, active: false, usesPixal: false, hasFront: true,
      sync() {}, get ready() { return clayPresent; }},
    availableTextures: [2048], availableResolutions: [1024], referencePreview: {sync() {}},
    updateRefinishTool() {}, shutDown: false, submittingGeneration: false, restoringReferences: false,
    busy: false, activeId: null, features: true, imageViewsTool: null,
    clayTool: {busy: false, sync() { if (clayPresent) { clayPresent = false; scope.updateButtons(); } }}};
  runInNewContext(body + '\nupdateButtons();', scope);
  assert.equal(clayPresent, false);
  assert.equal($('generate').disabled, true);
});
