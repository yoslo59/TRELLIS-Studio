import {editSheet} from './turnaround-sheet.js';
import {direct3dRoles, savedDirect3dReferences, writeDirect3dReferences} from './direct3d-inputs.js';
const $ = id => document.getElementById(id);
const roles = ['front', 'left', 'back', 'right'];
const limit = 25 * 1024 * 1024;
const methods = {
  trellis2: {label: 'TRELLIS.2 · Single image', detail: 'Standard generation'},
  pixal3d_single: {label: 'Pixal3D · Single image', detail: 'Automatic camera estimation with MoGe'},
  pixal3d: {label: 'Pixal3D · Multi-view', detail: 'Front plus one to three matching views'},
};

export const highDetailMultiviewProfile = 'high_detail_pixal3d_multiview';
export const gameAssetMultiviewProfile = 'game_asset_pixal3d_multiview';
export const turnaroundProfile = 'high_detail_pixal3d_turnaround';
export const characterPartProfile = 'game_asset_character_part';
export const pixalComfyProfiles = [highDetailMultiviewProfile, gameAssetMultiviewProfile, turnaroundProfile];
export const isComfyAssetWorkflow = id => id === characterPartProfile || pixalComfyProfiles.includes(id);
export const nativeMultiviewProfile = workflow => ({high_detail_native: highDetailMultiviewProfile,
  game_asset_native: gameAssetMultiviewProfile})[workflow];
export const savedPixalMultiview = settings => settings?.view_mode === 'multi' &&
  (pixalComfyProfiles.includes(settings.workflow_id) || Boolean(nativeMultiviewProfile(settings.workflow_id)));
export const requiresMultiview = profile => profile?.settings?.multiview_only === true ||
  profile?.workflow?.multiview_only === true || direct3dRoles(profile?.workflow)?.length === 4;

export function createMultiviewInputs({ changed, invalid }) {
  const chooser = $('generationMethod');
  const methodButtons = [...chooser.querySelectorAll('button')];
  const addView = $('addReferenceView');
  const swapSides = $('swapReferenceSides');
  const pickReference = $('pickReference');
  const reprojectFace = $('reprojectFace');
  const slots = new Map([...roles, 'clay'].map(role => {
    const area = document.querySelector(`[data-reference-slot="${role}"]`);
    return [role, {
      input: area.querySelector('input'),
      drop: area.querySelector('label'),
      image: area.querySelector('img'),
      prompt: area.querySelector('[data-slot-prompt]'),
      remove: area.querySelector('.reference-slot-remove'),
      file: null,
      url: null,
    }];
  }));
  let method = 'trellis2';
  let status = {};
  let workflowMode = null;
  let comfyWorkflow = false;
  let directRoles = null;
  let orthogonalViews = false;
  let referenceRevision = 0;

  const activeMethod = () => workflowMode === 'multi' ? 'pixal3d' : workflowMode === 'single' ? 'trellis2' : method;
  const isMulti = () => activeMethod() === 'pixal3d';
  const usesPixal = () => !directRoles && activeMethod() !== 'trellis2';
  const activeRoles = () => directRoles || (isMulti() ? roles : ['front']);
  const methodLabel = () => directRoles ? (isMulti() ? 'Direct3D · Four views' : 'Direct3D · Clay and color')
    : methods[activeMethod()].label;
  const countViews = () => activeRoles().filter(role => slots.get(role).file).length;

  function capability(value) {
    const explicit = status.generation_methods?.[value];
    if (explicit) return explicit;
    if (value === 'pixal3d') return status.pixal3d;
    if (value === 'pixal3d_single') return status.pixal3d?.single_image;
    return status.ready === undefined ? null : {ready: status.ready, message: status.message};
  }

  function syncPicker(slot) {
    const transfer = new DataTransfer();
    if (slot.file) transfer.items.add(slot.file);
    slot.input.files = transfer.files;
    slot.input.setCustomValidity('');
  }

  function setFile(role, file) {
    referenceRevision++;
    const slot = slots.get(role);
    if (slot.url) URL.revokeObjectURL(slot.url);
    slot.file = file || null;
    slot.url = file ? URL.createObjectURL(file) : null;
    syncPicker(slot);
    if (slot.url) slot.image.src = slot.url;
    else slot.image.removeAttribute('src');
    slot.image.hidden = !file;
    slot.prompt.hidden = !!file;
    slot.remove.hidden = !file;
  }

  function renderReferences() {
    const count = countViews();
    $('referenceMode').textContent = directRoles ? `${count} / ${directRoles.length} references`
      : isMulti() ? `${count} / 4 views` : `${count} ${count === 1 ? 'image' : 'images'}`;
    const hasFront = !!slots.get('front').file;
    pickReference.querySelector('span').textContent = hasFront ? 'Replace image' : 'Add image';
    $('mainViewBadge').hidden = !isMulti() || !hasFront;
    const help = orthogonalViews && count < 4 ? 'Add all four matching views: front, left, back and right.'
      : !slots.get('front').file ? 'Add a front view and at least one additional view.'
      : count < 2 ? 'Add a side or back view.' : '';
    $('viewRequirements').textContent = help;
    $('viewRequirements').hidden = !help;
    swapSides.disabled = !(slots.get('left').file || slots.get('right').file);
    $('directInputHint').hidden = !directRoles;
    if (directRoles) $('directInputHint').textContent = isMulti()
      ? 'Add matching front, left, back and right views of the same subject. The front supplies the UltraTex color reference.'
      : 'Use a clay render for geometry and its matching colored front image for UltraTex.';
  }

  function accept(role, file) {
    const slot = slots.get(role);
    if (!slot || !activeRoles().includes(role)) return;
    if (file && (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > limit || !file.size)) {
      syncPicker(slot);
      invalid(file.size > limit ? 'Each image is limited to 25 MB.' : 'Choose a non-empty PNG, JPEG or WebP image.');
      return;
    }
    setFile(role, file);
    renderReferences();
    changed({role, file});
  }

  for (const [role, slot] of slots) {
    slot.input.addEventListener('change', () => accept(role, slot.input.files[0]));
    for (const type of ['dragenter', 'dragover']) {
      slot.drop.addEventListener(type, event => {
        event.preventDefault();
        slot.drop.classList.add('drag');
      });
    }
    for (const type of ['dragleave', 'drop']) {
      slot.drop.addEventListener(type, event => {
        event.preventDefault();
        slot.drop.classList.remove('drag');
        if (type === 'drop' && event.dataTransfer?.files.length) accept(role, event.dataTransfer.files[0]);
      });
    }
    slot.remove.addEventListener('click', () => {
      accept(role, null);
      slot.input.focus();
    });
  }

  function renderMode() {
    $('supplementalViews').hidden = $('supplementalViews').disabled = !isMulti();
    $('pixalViewAngles').hidden = $('pixalViewAngles').disabled = !isMulti() || !!directRoles;
    $('directClayField').hidden = $('directClayField').disabled = !directRoles?.includes('clay');
    $('pickTurnaroundSheet').hidden = !!directRoles;
    const locked = Boolean(workflowMode) || usesPixal();
    $('generationEngine').hidden = Boolean(workflowMode);
    $('generationSampling').hidden = $('generationSampling').disabled = locked;
    $('resolution').closest('label').hidden = $('resolution').disabled = locked;
    $('removeBgField').hidden = $('removeBg').disabled = locked;
    addView.hidden = Boolean(workflowMode) || isMulti();
    addView.setAttribute('aria-expanded', String(isMulti()));
    $('frontDropTitle').textContent = directRoles ? 'Colored front view' : isMulti() ? 'Front view' : 'Drop your reference image';
    slots.get('front').input.setAttribute('aria-label', directRoles ? 'Colored front reference' :
      isMulti() ? 'Front reference image' : 'Reference image');
    $('generationMethodLabel').textContent = methodLabel();
    for (const button of methodButtons) button.setAttribute('aria-pressed', String(button.value === activeMethod()));
    renderReferences();
  }

  function sync(textureSize = Number($('textureSize').value)) {
    const projection = status.pixal3d?.face_projection;
    const canShowFace = !workflowMode && usesPixal() && $('assetType').value === 'humanoid';
    $('faceProjectionField').hidden = !canShowFace;
    reprojectFace.disabled = !canShowFace || !capability(activeMethod())?.ready || !projection?.ready;
    if (canShowFace) {
      $('reprojectFaceHelp').textContent = projection?.ready
        ? 'Blends the reference face into the finished texture.'
        : projection?.message || 'Face reprojection is unavailable.';
    }
    const notice = $('generationMethodNotice');
    const hiddenViews = !isMulti() && roles.slice(1).some(role => slots.get(role).file);
    const selected = capability(activeMethod());
    const messages = [];
    if (status.message) messages.push(status.message);
    else if (usesPixal() && !selected?.ready) messages.push(selected?.message || 'This Pixal3D mode needs its optional runtime.');
    else if (selected && !selected.ready) messages.push(selected.message || 'Install the TRELLIS.2 model weights to generate.');
    if (usesPixal() && textureSize > 2048) messages.push('Choose 1K or 2K textures in Advanced for Pixal3D.');
    if (hiddenViews) messages.push('Additional references are available in Multi-view.');
    notice.textContent = messages.join(' ');
    notice.hidden = Boolean(workflowMode) || !messages.length;
  }

  function setWorkflow(workflow, multiview = workflow?.multiview_only === true) {
    comfyWorkflow = workflow?.engine === 'ComfyUI';
    const nextRoles = direct3dRoles(workflow);
    const rolesChanged = nextRoles !== directRoles;
    directRoles = nextRoles;
    if (directRoles) multiview = directRoles.length === 4;
    const next = workflow ? (multiview ? 'multi' : 'single') : null;
    const strict = Boolean(workflow?.pixal3d_recipe);
    if (next === workflowMode && orthogonalViews === strict && !rolesChanged) return;
    orthogonalViews = strict;
    $('sideAngle').disabled = strict;
    if (strict) $('sideAngle').value = '90';
    workflowMode = next;
    renderMode();
  }

  function applyMethod(value) {
    if (workflowMode) return;
    if (value !== method) {
      method = value;
      renderMode();
      changed({mode: true});
    }
  }

  function selectMethod(value) {
    applyMethod(value);
    chooser.open = false;
    chooser.querySelector('summary').focus();
  }

  for (const button of methodButtons) button.addEventListener('click', () => selectMethod(button.value));
  chooser.addEventListener('toggle', () => {
    if (!chooser.open) return;
    const panel = chooser.closest('.creation');
    if (panel.scrollHeight <= panel.clientHeight) return;
    const dock = $('generationSummary').closest('.generation-dock');
    const visibleBottom = Math.min(panel.getBoundingClientRect().bottom, dock.getBoundingClientRect().top);
    const overlap = chooser.getBoundingClientRect().bottom - visibleBottom;
    if (overlap > 0) panel.scrollBy(0, overlap + 8);
  });
  chooser.addEventListener('keydown', event => {
    if (event.key !== 'Escape' || !chooser.open) return;
    chooser.open = false;
    chooser.querySelector('summary').focus();
  });
  pickReference.addEventListener('click', () => slots.get('front').input.click());
  const sheetFile = $('turnaroundSheetFile');
  $('pickTurnaroundSheet').onclick = () => sheetFile.click();
  sheetFile.onchange = async () => {
    const file = sheetFile.files[0];
    sheetFile.value = '';
    if (!file) return;
    if (!/^image\/(png|jpeg|webp)$/.test(file.type) || !file.size || file.size > limit) {
      invalid('Choose a non-empty PNG, JPEG or WebP sheet up to 25 MB.');
      return;
    }
    try {
      const crops = await editSheet(file);
      if (!crops || !isMulti() || directRoles) return;
      $('sideAngle').value = '90';
      for (const [role, view] of crops) setFile(role, view);
      renderReferences();
      for (const [role, view] of crops) changed({role, file: view});
    } catch (e) { invalid(e.message); }
  };
  addView.addEventListener('click', () => {
    selectMethod('pixal3d');
    slots.get('left').input.focus();
  });
  swapSides.addEventListener('click', () => {
    const left = slots.get('left').file;
    setFile('left', slots.get('right').file);
    setFile('right', left);
    renderReferences();
    changed({swap: true});
  });

  function setCapabilities(value) {
    status = value || {};
    for (const button of methodButtons) {
      const info = capability(button.value);
      const available = !!info?.ready;
      button.disabled = button.value !== 'trellis2' && !available;
      const detail = button.querySelector('[data-method-status]');
      const label = available || (button.value === 'trellis2' && !info)
        ? methods[button.value].detail : info?.message || 'Optional runtime required';
      if (detail.textContent !== label) detail.textContent = label;
    }
    const multi = capability('pixal3d');
    addView.disabled = !multi?.ready;
    addView.title = addView.disabled ? multi?.message || 'Pixal3D Multi-view runtime required.' : '';
    sync();
  }

  function referenceRequest() {
    const form = new FormData();
    for (const role of activeRoles()) {
      const file = slots.get(role).file;
      if (file) form.set(role === 'front' ? 'image' : `${role}_image`, file);
    }
    return form;
  }

  function appendRequest(form) {
    if (directRoles) {
      writeDirect3dReferences(form, directRoles, role => slots.get(role).file);
      return;
    }
    for (const [name, file] of referenceRequest()) form.set(name, file);
    if (isMulti()) {
      form.set('side_angle', $('sideAngle').value);
      if (!form.get('profile_id')) form.delete('profile_id');
    } else if (!workflowMode) {
      form.set('engine', method);
    }
    if (!workflowMode && reprojectFace.checked && !reprojectFace.disabled) form.set('reproject_face', 'true');
    if (!workflowMode && usesPixal()) form.set('resolution', '1024');
  }

  async function restore(job) {
    const settings = job.settings;
    const direct = savedDirect3dReferences(settings);
    const nativeMultiview = savedPixalMultiview(settings);
    const single = settings.view_mode === 'single' || settings.pipeline_type === 'pixal3d_1024_monoview'
      || settings.engine === 'pixal3d_single';
    const restoredMethod = nativeMultiview ? 'pixal3d' : settings.workflow_id ? 'trellis2' : single ? 'pixal3d_single'
      : settings.engine === 'pixal3d' ? 'pixal3d' : 'trellis2';
    const sourceFile = settings.workflow_id && settings.workflow_input ? settings.workflow_input : 'input.png';
    const references = direct || (restoredMethod === 'pixal3d' ? settings.views : [{role: 'front', file: sourceFile}]);
    if (!Array.isArray(references) || !references.some(view => view.role === 'front')
        || (restoredMethod === 'pixal3d' && references.length < 2)) {
      throw Error('The saved reference list is incomplete.');
    }
    const restored = await Promise.all(references.map(async ({role, file: recordedFile}) => {
      const file = nativeMultiview && role === 'front' ? sourceFile : recordedFile;
      if ((!roles.includes(role) && !(direct && role === 'clay')) || typeof file !== 'string') throw Error('The saved reference list is invalid.');
      const response = await fetch(`/api/jobs/${job.id}/files/${encodeURIComponent(file)}`);
      if (!response.ok) throw Error(`Saved ${role} reference is unavailable.`);
      const blob = await response.blob();
      const extension = file.split('.').at(-1);
      const type = {jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp'}[extension.toLowerCase()] || 'image/png';
      return [role, new File([blob], `${settings.name}-${role}.${extension}`, {type})];
    }));
    const files = new Map(restored);
    for (const role of slots.keys()) setFile(role, files.get(role));
    directRoles = direct && direct3dRoles({direct3d_inputs: direct.map(view => view.role)});
    workflowMode = settings.workflow_id ? (nativeMultiview || directRoles?.length === 4 ? 'multi' : 'single') : null;
    if (!workflowMode) method = restoredMethod;
    reprojectFace.checked = !workflowMode && usesPixal() && settings.reproject_face === true;
    $('sideAngle').value = String(settings.side_angle ?? 40);
    renderMode();
  }

  renderMode();
  setCapabilities();
  return {
    accept, restore, referenceRequest, appendRequest, setCapabilities, setWorkflow, sync, applyMethod,
    referenceFile(role) { return slots.get(role)?.file || null; },
    applyGeneratedViews(files, expected) {
      const entries = Object.entries(files);
      if (!isMulti() || slots.get('front').file !== expected.source || referenceRevision !== expected.revision
          || (directRoles ? 90 : Number($('sideAngle').value)) !== expected.angle || !entries.length
          || entries.some(([role, file]) => !roles.slice(1).includes(role) || !activeRoles().includes(role)
            || !file || file.type !== 'image/png' || !file.size || file.size > limit)) return false;
      // Validate the entire selection first, then change all slots before notifying consumers.
      for (const [role, file] of entries) setFile(role, file);
      renderReferences();
      for (const [role, file] of entries) changed({role, file});
      return true;
    },
    discardClay(file) {
      if (slots.get('clay').file !== file) return;
      setFile('clay', null);
      renderReferences();
      changed({role: 'clay', file: null});
    },
    referencePreviews() {
      const angle = directRoles ? 90 : Number($('sideAngle').value);
      const azimuths = {front: 0, left: angle, back: 180, right: -angle};
      return activeRoles().filter(role => slots.get(role).url).map(role => ({
        role, azimuth: isMulti() ? azimuths[role] : undefined, url: slots.get(role).url,
      }));
    },
    get active() { return isMulti(); },
    get referenceRevision() { return referenceRevision; },
    get sideAngle() { return directRoles ? 90 : Number($('sideAngle').value); },
    get generationContext() { return [workflowMode, activeMethod(), directRoles?.join(','), orthogonalViews].join('|'); },
    get direct3d() { return Boolean(directRoles); },
    get usesPixal() { return usesPixal(); },
    get method() { return activeMethod(); },
    get methodLabel() { return methodLabel(); },
    get viewCount() { return countViews(); },
    get hasFront() { return !!slots.get('front').file; },
    get frontFile() { return slots.get('front').file; },
    get clayFile() { return slots.get('clay').file; },
    get needsClay() { return directRoles?.includes('clay') === true; },
    get ready() { return directRoles ? countViews() === directRoles.length
      : (comfyWorkflow || !!capability(activeMethod())?.ready) && (!isMulti() || countViews() >= (orthogonalViews ? 4 : 2)); },
    pasteRole(target) {
      const role = target.closest('[data-reference-slot]')?.dataset.referenceSlot;
      return activeRoles().includes(role) ? role : 'front';
    },
  };
}
