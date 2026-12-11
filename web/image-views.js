import {referenceDigest, referenceToken} from './reference-integrity.js';
const byId = id => document.getElementById(id);
const roles = ['left', 'back', 'right'];
const names = {left: 'Left', back: 'Back', right: 'Right'};
const terminal = new Set(['done', 'error', 'cancelled']);

/** Keep generated views outside the form until the user selects and applies them. */
export function createImageViews({api, multiview, blocked = () => false, contextKey = () => '',
  changed = () => {}, fetchImage = fetch, pollMs = 1400}) {
  const controls = byId('imageViewsControls');
  const generate = byId('generateViews'), cancel = byId('cancelViews');
  const preview = byId('previewGeneratedViews'), discardButton = byId('discardGeneratedViews');
  const status = byId('viewsGenerationStatus'), progress = byId('viewsGenerationProgress');
  const dialog = byId('viewsPreviewDialog'), applyButton = byId('applyGeneratedViews');
  const choices = roles.map(role => byId('useGenerated' + names[role]));
  let availability = null, checking = null, checkedAt = 0;
  let operation = null, completed = null, epoch = 0, timer = null, applying = false;
  let previewUrls = [];

  const angle = () => Number(multiview.sideAngle);
  const context = () => String(contextKey()) + '|' + multiview.generationContext;
  const capture = () => ({source: multiview.frontFile, angle: angle(), context: context(),
    revision: multiview.referenceRevision});
  const matches = batch => Boolean(batch && multiview.active && multiview.frontFile === batch.source
    && angle() === batch.angle && context() === batch.context && multiview.referenceRevision === batch.revision);
  const current = op => operation === op && op.epoch === epoch && matches(op);

  function message(text, error = false) {
    status.textContent = text;
    status.dataset.error = String(error);
    status.hidden = !text;
  }
  function refreshAvailability(force = false) {
    if (checking || !force && Date.now() - checkedAt < 30000) return checking;
    checkedAt = Date.now();
    checking = api('/api/image-views/options').then(value => { availability = value; })
      .catch(error => { availability = {ready: false, message: error.message}; })
      .finally(() => { checking = null; render(); });
    return checking;
  }
  function renderSelection() {
    const selected = choices.filter(choice => choice.checked).map(choice => choice.dataset.role);
    applyButton.disabled = !selected.length || !matches(completed) || blocked();
    applyButton.textContent = selected.length ? `Use ${selected.length} selected ${selected.length === 1 ? 'view' : 'views'}` : 'Use selected views';
    const replacing = selected.filter(role => multiview.referenceFile(role));
    byId('viewsReplacementNotice').textContent = replacing.length
      ? 'Applying these views replaces the current ' + replacing.map(role => names[role].toLowerCase()).join(', ') + ' references.'
      : 'Only the selected views will be added. Your original front image is kept.';
  }
  function render() {
    controls.hidden = !multiview.active;
    const busy = Boolean(operation);
    generate.textContent = (completed ? 'Generate new views' : 'Generate views')
      + (availability?.credit_cost ? ` · ${availability.credit_cost} credit` : '');
    generate.disabled = busy || blocked() || !multiview.active || !multiview.frontFile || !availability?.ready;
    generate.title = !multiview.frontFile ? 'Add a front image first.'
      : !availability?.ready ? availability?.message || 'Checking view generation availability…' : '';
    cancel.hidden = !busy;
    cancel.disabled = Boolean(operation?.cancelling);
    preview.hidden = discardButton.hidden = !completed;
    preview.disabled = discardButton.disabled = blocked();
    progress.hidden = !busy;
    byId('viewsGenerationHelp').textContent = availability && !availability.ready
      ? availability.message || 'Install the UltraTex component to generate views.'
      : 'Create left, back and right views from your original front image, then choose which ones to use.';
    renderSelection();
  }
  async function cancelId(id) {
    if (!id) return false;
    try { await api(`/api/image-views/${encodeURIComponent(id)}/cancel`, {method: 'POST'}); return true; }
    catch { return false; }
  }
  function clearPreview() {
    if (byId('viewsZoomDialog').open) byId('viewsZoomDialog').close();
    byId('viewsZoomImage').removeAttribute('src');
    for (const url of previewUrls) URL.revokeObjectURL(url);
    previewUrls = [];
    for (const id of ['viewsPreviewFront', ...roles.map(role => 'viewsPreview' + names[role])]) byId(id).removeAttribute('src');
  }
  function clearCompleted() {
    completed = null;
    if (dialog.open) dialog.close();
    clearPreview();
    choices.forEach(choice => { choice.checked = false; });
  }
  function invalidate(text = '', cancelRemote = true) {
    const old = operation;
    operation = null;
    epoch++;
    clearTimeout(timer); timer = null;
    clearCompleted();
    if (old?.id && cancelRemote) void cancelId(old.id);
    if (text) message(text);
    if (old) changed();
  }
  function sync(forceInvalidate = false) {
    if (!applying && (forceInvalidate || operation && !matches(operation) || completed && !matches(completed))) {
      invalidate(multiview.active ? 'References, profile or angle changed. Generate matching views again.' : '');
    }
    if (!multiview.active && dialog.open) dialog.close();
    if (multiview.active) void refreshAvailability();
    render();
  }
  async function downloadViews(op, result) {
    if (result.source_sha256 !== op.hash || result.source_token !== op.token || Number(result.side_angle) !== op.angle) {
      throw new Error('These generated views do not match the current front image and angle. Generate them again.');
    }
    if (!Array.isArray(result.views) || result.views.length !== 3 || new Set(result.views.map(view => view.role)).size !== 3
        || !roles.every(role => result.views.some(view => view.role === role))) throw new Error('The generated view set is incomplete.');
    const files = Object.fromEntries(await Promise.all(result.views.map(async view => {
      const expected = `/api/image-views/${encodeURIComponent(op.id)}/image/${view.role}`;
      const url = new URL(view.image_url, location.origin);
      const azimuth = {left: op.angle, back: 180, right: -op.angle}[view.role];
      if (url.origin !== location.origin || url.pathname !== expected || url.searchParams.get('source_sha256') !== op.hash
          || Number(view.azimuth) !== azimuth || view.width !== 768 || view.height !== 768) throw new Error('Invalid generated view reference.');
      const response = await fetchImage(url.href, {credentials: 'same-origin', cache: 'no-store'});
      if (!response.ok) throw new Error('A generated view is unavailable. Generate the views again.');
      const blob = await response.blob();
      if (!blob.size || blob.size > 25 * 1024 * 1024 || blob.type.split(';')[0] !== 'image/png') throw new Error('A generated view is invalid.');
      const bytes = await blob.arrayBuffer();
      if (view.output_sha256 !== await referenceDigest(bytes)) throw new Error('A generated view failed its integrity check.');
      return [view.role, new File([bytes], `${op.source.name.replace(/\.[^.]+$/, '')}-${view.role}.png`, {type: 'image/png'})];
    })));
    if (!current(op)) return;
    operation = null;
    completed = {...op, files};
    message('Views ready to review. Choose the views you want before applying them.');
    changed();
    openPreview();
  }
  async function poll(op) {
    try {
      const result = await api(`/api/image-views/${encodeURIComponent(op.id)}`);
      if (!current(op)) return;
      progress.value = Math.max(0, Math.min(100, Number(result.progress) || 0));
      message(result.state === 'queued' ? 'Views queued. Waiting for the current computation to finish.' : result.stage || 'Generating views…');
      if (result.state === 'done') await downloadViews(op, result);
      else if (terminal.has(result.state)) {
        operation = null;
        message(result.state === 'cancelled' ? 'View generation cancelled.' : result.error || result.message || 'View generation failed.', result.state === 'error');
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
    clearCompleted();
    const op = {...capture(), epoch: ++epoch, token, id: null};
    operation = op;
    changed();
    progress.value = 0;
    message('Preparing the front reference…');
    render();
    try {
      op.hash = await referenceDigest(await op.source.arrayBuffer());
      if (!current(op)) return;
      const form = new FormData();
      form.set('image', op.source); form.set('source_sha256', op.hash); form.set('source_token', op.token); form.set('side_angle', String(op.angle));
      const result = await api('/api/image-views', {method: 'POST', body: form});
      op.id = result.id;
      if (!current(op)) {
        const confirmed = await cancelId(op.id);
        if (op.cancelling && !operation && epoch === op.epoch + 1) {
          message(confirmed ? 'View request closed.' : 'Views discarded. Cancellation could not be confirmed.', !confirmed);
        }
        return;
      }
      if (!op.id || result.source_sha256 !== op.hash || result.source_token !== op.token || Number(result.side_angle) !== op.angle) {
        throw new Error('The view request could not be linked to this front image and angle.');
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
    invalidate(op.id ? 'Cancelling view generation…' : 'Request discarded. Waiting to cancel its queued calculation.', false);
    const cancellationEpoch = epoch;
    render();
    if (op.id) {
      const confirmed = await cancelId(op.id);
      if (epoch === cancellationEpoch && !operation) message(confirmed ? 'View request closed.' : 'Views discarded. Cancellation could not be confirmed.', !confirmed);
    }
  }
  function openPreview() {
    sync();
    if (!matches(completed) || blocked()) return;
    clearPreview();
    const files = [completed.source, ...roles.map(role => completed.files[role])];
    previewUrls = files.map(file => URL.createObjectURL(file));
    byId('viewsPreviewFront').src = previewUrls[0];
    roles.forEach((role, index) => {
      byId('viewsPreview' + names[role]).src = previewUrls[index + 1];
      byId('viewsAngle' + names[role]).textContent = (role === 'back' ? 180 : role === 'left' ? completed.angle : -completed.angle) + '° requested';
    });
    choices.forEach(choice => { choice.checked = false; });
    renderSelection();
    dialog.showModal();
  }
  function applySelected() {
    sync();
    if (!matches(completed) || blocked()) return;
    const selected = Object.fromEntries(choices.filter(choice => choice.checked).map(choice => [choice.dataset.role, completed.files[choice.dataset.role]]));
    if (!Object.keys(selected).length) return;
    const batch = completed;
    applying = true;
    try {
      if (!multiview.applyGeneratedViews(selected, {source: batch.source, angle: batch.angle, revision: batch.revision})) {
        invalidate('The references changed. Generate matching views again.');
        return;
      }
      completed = {...batch, ...capture()};
      dialog.close();
      message(`${Object.keys(selected).length} selected ${Object.keys(selected).length === 1 ? 'view applied' : 'views applied'}. Your front image is kept.`);
    } finally { applying = false; render(); changed(); }
  }
  generate.addEventListener('click', () => void start());
  cancel.addEventListener('click', () => void cancelCurrent());
  preview.addEventListener('click', openPreview);
  discardButton.addEventListener('click', () => { invalidate('Generated previews discarded. Your references are kept.'); render(); });
  byId('closeViewsPreview').addEventListener('click', () => dialog.close());
  for (const role of ['front', ...roles]) {
    const name = role === 'front' ? 'Front' : names[role];
    byId('enlargeViews' + name).addEventListener('click', () => {
      byId('viewsZoomImage').src = byId('viewsPreview' + name).src;
      byId('viewsZoomTitle').textContent = role === 'front' ? 'Original front reference' : names[role] + ' generated view';
      byId('viewsZoomDialog').showModal();
    });
  }
  byId('closeViewsZoom').addEventListener('click', () => byId('viewsZoomDialog').close());
  applyButton.addEventListener('click', applySelected);
  choices.forEach(choice => choice.addEventListener('change', renderSelection));
  byId('sideAngle').addEventListener('change', () => sync(true));
  byId('profileChoice').addEventListener('change', () => sync(true));
  dialog.addEventListener('close', clearPreview);
  window.addEventListener('pagehide', () => {
    const leaving = operation;
    invalidate('', false); render();
    if (leaving?.id) void fetchImage(`/api/image-views/${encodeURIComponent(leaving.id)}/cancel`,
      {method: 'POST', credentials: 'same-origin', keepalive: true}).catch(() => {});
  });
  window.addEventListener('pageshow', () => { if (multiview.active) void refreshAvailability(true); });
  void refreshAvailability(true); render();
  return {sync, start, cancel: cancelCurrent, openPreview, applySelected, get busy() { return Boolean(operation); }};
}
