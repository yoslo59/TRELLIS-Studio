import {referenceDigest, referenceToken} from './reference-integrity.js';
const byId = id => document.getElementById(id);
const terminal = new Set(['done', 'error', 'cancelled']);

/** Generate a reference without allowing an old request to replace newer inputs. */
export function createImageClay({api, multiview, blocked = () => false, changed = () => {}, fetchImage = fetch, pollMs = 1400}) {
  const generate = byId('generateClay');
  const cancel = byId('cancelClay');
  const preview = byId('previewClay');
  const status = byId('clayGenerationStatus');
  const progress = byId('clayGenerationProgress');
  const dialog = byId('clayPreviewDialog');
  let availability = null;
  let operation = null;
  let epoch = 0;
  let timer = null;
  let source = multiview.frontFile;
  let generatedFile = null;
  let previewUrls = [];
  let checking = null;
  let checkedAt = 0;

  function refreshAvailability(force = false) {
    if (checking || !force && Date.now() - checkedAt < 30000) return checking;
    checkedAt = Date.now();
    checking = api('/api/image-clay/options').then(value => { availability = value; })
      .catch(error => { availability = {ready: false, message: error.message}; })
      .finally(() => { checking = null; render(); });
    return checking;
  }

  function message(text, error = false) {
    status.textContent = text;
    status.dataset.error = String(error);
    status.hidden = !text;
  }

  function render() {
    const active = Boolean(operation);
    generate.textContent = (multiview.clayFile ? 'Regenerate clay' : 'Generate clay')
      + (availability?.credit_cost ? ` · ${availability.credit_cost} credit` : '');
    generate.disabled = active || blocked() || !multiview.needsClay || !multiview.frontFile || !availability?.ready;
    generate.title = !multiview.frontFile ? 'Add a colored front image first.'
      : !availability?.ready ? availability?.message || 'Checking clay generation availability…' : '';
    cancel.hidden = !active;
    cancel.disabled = Boolean(operation?.cancelling);
    preview.hidden = !multiview.clayFile;
    preview.disabled = blocked();
    progress.hidden = !active;
    byId('clayGenerationHelp').textContent = availability && !availability.ready
      ? availability.message || 'Install the UltraTex component to generate clay references.'
      : 'Create a neutral clay reference from the color image. Fine details may change.';
  }

  async function cancelId(id) {
    if (!id) return false;
    try { await api(`/api/image-clay/${encodeURIComponent(id)}/cancel`, {method: 'POST'}); return true; }
    catch { return false; }
  }

  function discard(text, cancelRemote = true) {
    const old = operation;
    operation = null;
    epoch++;
    clearTimeout(timer);
    timer = null;
    if (cancelRemote && old?.id) void cancelId(old.id);
    if (text) message(text);
    if (old) changed();
  }

  function sync() {
    const next = multiview.frontFile;
    if (next !== source) {
      source = next;
      if (dialog.open) dialog.close();
      discard('Color image changed. Generate a matching clay reference.');
      if (generatedFile && multiview.clayFile === generatedFile) {
        const stale = generatedFile;
        generatedFile = null;
        multiview.discardClay(stale);
      } else generatedFile = null;
    }
    if (operation && (!multiview.needsClay || multiview.clayFile !== operation.previousClay)) {
      discard(multiview.needsClay ? 'Clay reference changed. The previous request will not replace it.' : '');
    }
    if (!multiview.needsClay && dialog.open) dialog.close();
    if (multiview.needsClay) void refreshAvailability();
    render();
  }

  function current(op) {
    return operation === op && op.epoch === epoch && multiview.needsClay
      && multiview.frontFile === op.source && multiview.clayFile === op.previousClay;
  }

  async function applyResult(op, result) {
    if (result.source_sha256 !== op.hash || result.source_token !== op.token) {
      throw new Error('This clay result does not match the current color image. Generate it again.');
    }
    const expected = `/api/image-clay/${encodeURIComponent(op.id)}/image`;
    const url = new URL(result.image_url, location.origin);
    if (url.origin !== location.origin || url.pathname !== expected) throw new Error('Invalid clay image URL.');
    const response = await fetchImage(url.href, {credentials: 'same-origin', cache: 'no-store'});
    if (!response.ok) throw new Error('The generated clay image is unavailable. Generate it again.');
    const blob = await response.blob();
    if (!blob.size || blob.size > 25 * 1024 * 1024 || blob.type.split(';')[0] !== 'image/png') {
      throw new Error('The generated clay image is invalid.');
    }
    const bytes = await blob.arrayBuffer();
    const hash = await referenceDigest(bytes);
    if (result.output_sha256 !== hash) throw new Error('The clay image failed its integrity check.');
    if (!current(op)) return;
    generatedFile = new File([bytes], `${op.source.name.replace(/\.[^.]+$/, '')}-clay.png`, {type: 'image/png'});
    operation = null;
    multiview.accept('clay', generatedFile);
    message('Clay ready. Review the reference before adding the model to the queue.');
  }

  async function poll(op) {
    try {
      const result = await api(`/api/image-clay/${encodeURIComponent(op.id)}`);
      if (!current(op)) return;
      progress.value = Math.max(0, Math.min(100, Number(result.progress) || 0));
      message(result.state === 'queued' ? 'Clay queued. Waiting for the current computation to finish.'
        : result.stage || 'Generating clay…');
      if (result.state === 'done') await applyResult(op, result);
      else if (terminal.has(result.state)) {
        operation = null;
        message(result.state === 'cancelled' ? 'Clay generation cancelled.' : result.message || result.error || 'Clay generation failed.', result.state === 'error');
        changed();
      } else timer = setTimeout(() => void poll(op), pollMs);
    } catch (error) {
      if (!current(op)) return;
      operation = null;
      void cancelId(op.id);
      message(error.message, true);
      changed();
    } finally { render(); }
  }

  async function start() {
    sync();
    if (generate.disabled) return;
    let token;
    try { token = referenceToken(); }
    catch (error) { message(error.message, true); return; }
    const op = {epoch: ++epoch, source: multiview.frontFile, previousClay: multiview.clayFile,
      token, id: null};
    operation = op;
    changed();
    progress.value = 0;
    message('Preparing color reference…');
    render();
    try {
      const bytes = await op.source.arrayBuffer();
      op.hash = await referenceDigest(bytes);
      if (!current(op)) return;
      const form = new FormData();
      form.set('image', op.source);
      form.set('source_sha256', op.hash);
      form.set('source_token', op.token);
      const result = await api('/api/image-clay', {method: 'POST', body: form});
      op.id = result.id;
      if (!current(op)) {
        const confirmed = await cancelId(op.id);
        if (op.cancelling && !operation && epoch === op.epoch + 1) {
          message(confirmed ? 'Clay request closed.' : 'Clay result discarded. Cancellation could not be confirmed.', !confirmed);
        }
        return;
      }
      if (!op.id || result.source_sha256 !== op.hash || result.source_token !== op.token) {
        throw new Error('The clay request could not be linked to this color image.');
      }
      await poll(op);
    } catch (error) {
      if (!current(op)) return;
      operation = null;
      void cancelId(op.id);
      message(error.message, true);
      changed();
    } finally { render(); }
  }

  async function cancelCurrent() {
    if (!operation || operation.cancelling) return;
    const op = operation;
    op.cancelling = true;
    // Discard immediately so a late successful response cannot replace the input.
    discard(op.id ? 'Cancelling clay generation…' : 'Request discarded. Waiting to cancel its queued calculation.', false);
    const cancellationEpoch = epoch;
    render();
    if (op.id) {
      const confirmed = await cancelId(op.id);
      if (epoch === cancellationEpoch && !operation) {
        message(confirmed ? 'Clay request closed.' : 'Clay result discarded. Cancellation could not be confirmed.', !confirmed);
      }
    }
  }

  function clearPreview() {
    for (const url of previewUrls) URL.revokeObjectURL(url);
    previewUrls = [];
    for (const id of ['clayPreviewColor', 'clayPreviewImage']) byId(id).removeAttribute('src');
  }

  function openPreview() {
    if (!multiview.frontFile || !multiview.clayFile) return;
    clearPreview();
    previewUrls = [multiview.frontFile, multiview.clayFile].map(file => URL.createObjectURL(file));
    byId('clayPreviewColor').src = previewUrls[0];
    byId('clayPreviewImage').src = previewUrls[1];
    dialog.showModal();
  }

  generate.addEventListener('click', () => void start());
  cancel.addEventListener('click', () => void cancelCurrent());
  preview.addEventListener('click', openPreview);
  byId('closeClayPreview').addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', clearPreview);
  window.addEventListener('pagehide', () => {
    const leaving = operation;
    discard(leaving ? 'Clay result discarded after leaving this page. Generate it again.' : '', false);
    if (dialog.open) dialog.close();
    clearPreview();
    render();
    if (leaving?.id) void fetchImage(`/api/image-clay/${encodeURIComponent(leaving.id)}/cancel`,
      {method: 'POST', credentials: 'same-origin', keepalive: true}).catch(() => {});
  });
  window.addEventListener('pageshow', () => { if (multiview.needsClay) void refreshAvailability(true); });
  void refreshAvailability(true);
  render();
  return {sync, start, cancel: cancelCurrent, get busy() { return Boolean(operation); }};
}
