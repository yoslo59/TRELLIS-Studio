import {icon} from './card-menu.js';
import {displayProfileText} from './profile-copy.js';

const phaseIcons = {reference: 'image', geometry: 'cube', mesh: 'wire', texture: 'layers', output: 'download'};
const seedModes = new Set(['fixed', 'randomize', 'increment', 'decrement']);
// Newer serialized controls are absent from the source editors' named snapshots.
// The pinned executable prompt in comfy_workflows/direct3d-v3.json declares these fields in order.
const extraRefinerWidgets = ['start_resolution', 'guidance_mode', 'apg_eta', 'apg_norm_threshold',
  'fdg_high_scale', 'cfg_skip_last_steps', 'surface_extraction'];
const extraPreparationWidgets = ['normal_view_resolution', 'camera_fit', 'image_margin_percent',
  'image_padding_pixels', 'reference_zoom'];

function element(tag, className, text) {
  const item = document.createElement(tag);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}

function valueText(value) {
  return typeof value === 'string' ? value : JSON.stringify(value);
}

function savedWidgets(node) {
  const values = node.widgets_values;
  const named = Object.entries(node.widgets_values_named || {});
  if (values == null) return named;
  if (!Array.isArray(values)) return Object.entries(values);
  const names = [];
  for (const input of node.inputs || []) {
    if (!input.widget) continue;
    const name = input.widget.name || input.name;
    names.push(name);
    if (['seed', 'noise_seed'].includes(name) && seedModes.has(values[names.length])) {
      names.push('control_after_generate');
    }
  }
  // Some files have stale named values. Use only their labels and preserve the actual saved values.
  const labels = names.length === values.length ? names : named.map(([key]) => key);
  if (['Direct3DRefineConnectedClean', 'Direct3DRefineMultiviewClean'].includes(node.type)
      && values.length === labels.length + extraRefinerWidgets.length && labels.includes('accel_mode')) {
    labels.splice(labels.indexOf('accel_mode') + 1, 0, ...extraRefinerWidgets);
  }
  if (node.type === 'UTXPrepareTextureV25' && values.length === 8 && labels.join() === 'alignment,mask_polarity,normal_mode') {
    labels.push(...extraPreparationWidgets);
  }
  return values.map((value, i) => [labels[i] || `Widget ${i + 1}`, value]);
}

function addValue(list, label, value) {
  const entry = element('dd');
  for (const [index, line] of String(value).split(/\r?\n/).entries()) {
    if (index) entry.append(document.createElement('br'));
    entry.append(line);
  }
  list.append(element('dt', '', label), entry);
}

function pin(direction, slot) {
  const item = element('span', direction === 'input' ? 'workflow-graph-inlet' : 'workflow-graph-outlet');
  item.setAttribute('aria-hidden', 'true');
  if (slot !== undefined) item.dataset.slot = String(slot);
  return item;
}

function appendPorts(card, ports, direction, headerPin) {
  const slots = new Map();
  if (!ports?.length) return slots;
  const list = element('dl', 'workflow-saved-values');
  list.dataset.direction = direction;
  const heading = direction === 'input' ? 'Inputs' : 'Outputs';
  list.setAttribute('aria-label', heading);
  for (const [index, port] of ports.entries()) {
    const slot = Number.isInteger(port.slot_index) ? port.slot_index : index;
    const socket = pin(direction, slot);
    const connected = direction === 'input'
      ? port.link != null || port.linkId != null
      : Boolean(port.links?.length || port.linkIds?.length);
    if (connected) {
      socket.classList.add('connected');
      headerPin.classList.add('connected');
    }
    const name = displayProfileText(port.localized_name || port.label || port.name) || `Port ${slot + 1}`;
    const term = element('dt');
    term.append(socket, name);
    const type = Array.isArray(port.type) ? port.type.join(', ') : String(port.type ?? '*');
    list.append(term, element('dd', '', type));
    slots.set(slot, socket);
  }
  card.append(element('h4', 'option-help-heading', heading), list);
  return slots;
}

/** Build one Studio card from an authored node and its executable-stage annotation. */
export function sourceGraphCard(node, {mountFields, mountMedia} = {}) {
  const id = String(node.id);
  const sourceId = String(node.sourceNodeId ?? id);
  const title = displayProfileText(node.title) || node.type || `Node ${sourceId}`;
  const phase = Object.hasOwn(phaseIcons, node.phaseType) ? node.phaseType : 'geometry';
  const card = element('details', 'workflow-graph-node');
  card.dataset.node = id;
  card.dataset.type = phase;
  card.setAttribute('aria-label', title);
  const mapped = node.inStudio === true && node.studioNodeId != null;
  if (mapped) card.dataset.studioNode = String(node.studioNodeId);
  const head = element('summary', 'workflow-graph-node-title');
  const label = element('span', 'workflow-graph-node-label', title);
  const stamp = element('small', 'workflow-time-stamp');
  stamp.hidden = true;
  label.append(stamp);
  const inlet = pin('input'), outlet = pin('output');
  head.append(icon(phaseIcons[phase]), label);
  const media = mapped ? mountMedia?.(node) : null;
  if (media?.marker) head.append(media.marker);
  head.append(inlet, outlet);
  card.append(head);
  if (media?.element) card.append(media.element);
  const fields = mapped ? mountFields?.(node) : null;
  if (fields) card.append(fields);

  const description = element('dl', 'workflow-saved-values');
  addValue(description, 'Operator', node.type ? `#${sourceId} · ${node.type}` : `#${sourceId}`);
  if (!node.inStudio && !node.selectionResolved && !['Note','MarkdownNote'].includes(node.type)) addValue(description,'Execution','Source workflow only');
  const groups = [...new Set((node.groupTitles || []).map(displayProfileText).filter(Boolean))];
  if (groups.length) addValue(description, groups.length === 1 ? 'Group' : 'Groups', groups.join(' · '));
  if (node.changes) addValue(description, 'Studio adaptation', displayProfileText(node.changes));
  else if (node.selectionResolved) addValue(description, 'Studio adaptation', 'Selection resolved in Studio');
  card.append(description);

  const inputs = appendPorts(card, node.inputs, 'input', inlet);
  const outputs = appendPorts(card, node.outputs, 'output', outlet);
  const widgets = savedWidgets(node);
  const isNote = ['Note', 'MarkdownNote'].includes(node.type);
  if (widgets.length) {
    const rows = element('dl', 'workflow-saved-values');
    rows.setAttribute('aria-label', isNote ? 'Note' : 'Source widget values');
    for (const [name, value] of widgets) {
      addValue(rows, isNote ? 'Note' : name, isNote ? displayProfileText(valueText(value)) : valueText(value));
    }
    if (!isNote) card.append(element('h4', 'option-help-heading', 'Source widget values'));
    card.append(rows);
  }

  function socket(direction, slot) {
    if (direction === 'input') return (card.open && inputs.get(Number(slot))) || inlet;
    if (direction === 'output') return (card.open && outputs.get(Number(slot))) || outlet;
    throw new TypeError('Unknown workflow port direction.');
  }

  return {node, card, head, label, inlet, outlet, inputs, outputs, socket, stamp};
}
