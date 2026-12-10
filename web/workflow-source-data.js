import {sourcesForProfile} from './workflow-source-map.js';

const assetRoot = new URL('./direct3d-source/', import.meta.url);
const originalsRoot = new URL('originals/', assetRoot);
const headerHeight = 32;
const sectionGap = 240;
const sourceGap = 400;

// Parse structural numbers normally and preserve exact large integer widget values.
// JSON.parse ordinarily rounds unsigned 64-bit sampler seeds before the inspector sees them.
function parseDocument(text) {
  const tokens = /"(?:\\[\s\S]|[^"\\])*"|-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
  return JSON.parse(text.replace(/^\uFEFF/, '').replace(tokens, value => {
    if (value[0] === '"' || /[eE.]/.test(value) || Number.isSafeInteger(Number(value))) return value;
    return '"' + value + '"';
  }));
}

async function documentAt(url, fetchImpl, signal) {
  const response = await fetchImpl(url.href, {credentials: 'same-origin', redirect: 'error', signal});
  if (!response.ok) throw Error('Could not load ' + decodeURIComponent(url.pathname.split('/').pop()) +
    ' (HTTP ' + response.status + ').');
  return parseDocument(await response.text());
}

function localOriginal(manifest) {
  const url = new URL(manifest.originalUrl, import.meta.url);
  if (url.origin !== originalsRoot.origin || !url.pathname.startsWith(originalsRoot.pathname)) {
    throw Error('Invalid original workflow location.');
  }
  return url;
}

function numbers(value, count, fallback) {
  const items = Array.from({length: count}, (_, i) => value?.[i]);
  return items.every(v => Number.isFinite(v)) ? items : [...fallback];
}

function extents(boxes) {
  if (!boxes.length) return [0, 0, 0, 0];
  const left = Math.min(...boxes.map(b => b[0])), top = Math.min(...boxes.map(b => b[1]));
  const right = Math.max(...boxes.map(b => b[0] + b[2]));
  const bottom = Math.max(...boxes.map(b => b[1] + b[3]));
  return [left, top, right - left, bottom - top];
}

function authorColumns(nodes) {
  const sorted = [...nodes].sort((a, b) => a.pos[0] - b.pos[0] || a.pos[1] - b.pos[1]);
  const columns = [];
  for (const n of sorted) {
    let col = columns.at(-1);
    // Source canvases often align cards approximately. Do not merge successive
    // columns transitively through intermediate x positions.
    if (!col || n.pos[0] - col.x > 90) {
      col = {x: n.pos[0], members: []};
      columns.push(col);
    }
    col.members.push(n);
  }
  return columns.map(({x, members}) => ({x, nodeIds: members
    .sort((a, b) => a.pos[1] - b.pos[1] || a.pos[0] - b.pos[0])
    .map(n => n.id)}));
}

function linkParts(link, index, normalized) {
  if (!Array.isArray(link)) {
    return [link.id ?? index, link.origin_id, link.origin_slot, link.target_id, link.target_slot, link.type];
  }
  return normalized ? [index, ...link] : link;
}

function graphParts(source, graph, overlay, subgraphId, title, offsetX, offsetY, normalized) {
  const sectionId = source.id + '/' + (subgraphId === null ? 'main' : 'sub/' + encodeURIComponent(subgraphId));
  const prefix = kind => sectionId + '/' + kind + '/';
  const nodePrefix = prefix('node'), linkPrefix = prefix('link');
  const annotations = new Map((overlay?.nodes || []).map(n => [String(n.id), n]));
  const rawNodes = [...(graph.nodes || [])];
  for (const [kind, boundary, ports] of [
    ['input', graph.inputNode, graph.inputs], ['output', graph.outputNode, graph.outputs],
  ]) {
    if (!boundary || rawNodes.some(n => n.id === boundary.id)) continue;
    const rect = numbers(boundary.bounding, 4, [0, 0, 160, 80]);
    rawNodes.push({...boundary, type: kind === 'input' ? 'SubgraphInputs' : 'SubgraphOutputs',
      title: kind === 'input' ? 'Subgraph inputs' : 'Subgraph outputs', boundary: kind,
      pos: rect.slice(0, 2), size: rect.slice(2),
      inputs: kind === 'output' ? ports : [], outputs: kind === 'input' ? ports : []});
  }
  const common = {sourceId: source.id, sectionId, subgraphId};
  const groups = (graph.groups || []).map((group, i) => {
    const sourceBox = numbers(group.bounding || group.box, 4, [0, 0, 0, 0]);
    const originalId = group.id ?? i;
    return {...group, ...common, id: prefix('group') + originalId, sourceGroupId: originalId,
      title: group.title ?? '', color: group.color ?? '', sourceBox};
  });
  const nodes = rawNodes.map(n => {
    const a = annotations.get(String(n.id)) || {};
    const sourcePos = numbers(n.pos, 2, [0, 0]), size = numbers(n.size, 2, [200, 80]);
    const cx = sourcePos[0] + size[0] / 2, cy = sourcePos[1] + size[1] / 2;
    const surrounding = groups.filter(g => {
      const [x, y, w, h] = g.sourceBox;
      return x <= cx && cx <= x + w && y <= cy && cy <= y + h;
    }).sort((g, h) => g.sourceBox[2] * g.sourceBox[3] - h.sourceBox[2] * h.sourceBox[3]);
    const ports = rows => (rows || []).map((p, index) => ({...p, index,
      ...(p.link != null ? {linkId: linkPrefix + p.link} : {}),
      ...(Array.isArray(p.links || p.linkIds) ? {sourceLinkIds: p.links || p.linkIds,
        linkIds: (p.links || p.linkIds).map(id => linkPrefix + id)} : {})}));
    return {...n, ...common, id: nodePrefix + n.id, sourceNodeId: n.id,
      title: n.title || a.title || n.type, sourcePos, size,
      inputs: ports(n.inputs), outputs: ports(n.outputs), widgets_values: n.widgets_values ?? [],
      widgets_values_named: n.widgets_values_named ?? a.widgets_values_named ?? {},
      inStudio: a.inStudio === true, selectionResolved: a.selectionResolved === true,
      studioNodeId: a.studioNodeId != null ? String(a.studioNodeId) : null, changes: a.changes ?? '',
      groupIds: surrounding.map(g => g.id), groupTitles: surrounding.map(g => g.title)};
  });
  const sourceBounds = extents([...groups.map(g => g.sourceBox), ...nodes.map(n =>
    [n.sourcePos[0], n.sourcePos[1] - headerHeight, n.size[0], headerHeight + n.size[1]])]);
  const dx = offsetX - sourceBounds[0], dy = offsetY - sourceBounds[1];
  for (const n of nodes) n.pos = [n.sourcePos[0] + dx, n.sourcePos[1] + dy];
  for (const g of groups) g.box = [g.sourceBox[0] + dx, g.sourceBox[1] + dy, ...g.sourceBox.slice(2)];
  const links = (graph.links || []).map((wire, i) => {
    const [id, from, fromSlot, to, toSlot, type] = linkParts(wire, i, normalized);
    return {...common, id: linkPrefix + id, sourceLinkId: id, kind: 'original',
      from: nodePrefix + from, fromSlot, to: nodePrefix + to, toSlot, type,
      fromDirection: 'output', toDirection: 'input', original: wire};
  });
  const section = {id: sectionId, sourceId: source.id, subgraphId, title, sourceBounds,
    canvasId: graph.id ?? null, version: graph.version ?? null, revision: graph.revision ?? null,
    widgets: graph.widgets ?? [], config: graph.config ?? {}, extra: graph.extra ?? {},
    reroutes: graph.reroutes ?? [], floatingLinks: graph.floatingLinks ?? [],
    bounds: [offsetX, offsetY, sourceBounds[2], sourceBounds[3]], offset: [dx, dy],
    nodeIds: nodes.map(n => n.id), groupIds: groups.map(g => g.id), columns: authorColumns(nodes),
    instanceNodeIds: [], inputs: graph.inputs || [], outputs: graph.outputs || [],
    inputNodeId: graph.inputNode ? nodePrefix + graph.inputNode.id : null,
    outputNodeId: graph.outputNode ? nodePrefix + graph.outputNode.id : null};
  return {section, nodes, links, groups};
}

function connectSubgraphs(source, nodes) {
  const definitions = new Map(source.sections.filter(s => s.subgraphId != null).map(s => [s.subgraphId, s]));
  const links = [];
  for (const instance of nodes) {
    const section = definitions.get(instance.type);
    if (!section) continue;
    instance.targetSectionId = section.id;
    section.instanceNodeIds.push(instance.id);
    for (const [direction, external, declared, endpoint] of [
      ['input', instance.inputs, section.inputs, section.inputNodeId],
      ['output', instance.outputs, section.outputs, section.outputNodeId],
    ]) {
      if (!endpoint) continue;
      external.forEach((port, slot) => {
        // Widget-only interface entries are not necessarily sockets on the outer instance.
        const inner = declared.findIndex(p => (p.id && p.id === port.id) || p.name === port.name);
        if (inner < 0) return;
        const outward = direction === 'output';
        links.push({id: instance.id + '/boundary/' + direction + '/' + slot, kind: 'subgraph-boundary',
          sourceId: source.id, sectionId: instance.sectionId, subgraphId: section.subgraphId,
          from: outward ? endpoint : instance.id, fromSlot: outward ? inner : slot, fromDirection: 'input',
          to: outward ? instance.id : endpoint, toSlot: outward ? slot : inner, toDirection: 'output',
          type: port.type, name: port.name});
      });
    }
  }
  return links;
}

async function loadSource(spec, fetchImpl, signal) {
  const url = new URL(encodeURIComponent(spec.id) + '.json', assetRoot);
  let manifest = {};
  let originalUrl = null;
  try {
    manifest = await documentAt(url, fetchImpl, signal);
    const raw = localOriginal(manifest);
    originalUrl = raw.href;
    const original = await documentAt(raw, fetchImpl, signal);
    return {spec, manifest, original, originalUrl};
  } catch (error) {
    if (signal?.aborted || error.name === 'AbortError') throw error;
    return {spec, manifest, original: null, originalUrl, error: error.message};
  }
}

/** Merge every source canvas into one native Studio data model. No Comfy UI or DOM is involved. */
export async function loadWorkflowSourceGraph(profileKey, {signal, fetchImpl = globalThis.fetch} = {}) {
  const specs = sourcesForProfile(profileKey);
  const rows = await Promise.all(specs.map(spec => loadSource(spec, fetchImpl, signal)));
  const graph = {profile: profileKey, sources: [], nodes: [], groups: [], links: [], complete: specs.length > 0};
  let x = 0;
  for (const {spec, manifest, original, originalUrl, error} of rows) {
    const source = {...spec, file: manifest.file, originalUrl, sourceUrl: manifest.sourceUrl,
      revision: manifest.revision, sha256: manifest.sha256, description: manifest.description ?? '',
      studioAdded: manifest.studioAdded || [], sections: [], available: Boolean(original), error: error ?? null};
    graph.sources.push(source);
    if (!original) graph.complete = false;
    const sourceNodes = [];
    let y = 0;
    function append(canvas, overlay, id, label, normalized = false) {
      const part = graphParts(source, canvas, overlay, id, label, x, y, normalized);
      source.sections.push(part.section);
      sourceNodes.push(...part.nodes); graph.nodes.push(...part.nodes);
      graph.groups.push(...part.groups); graph.links.push(...part.links);
      y = part.section.bounds[1] + part.section.bounds[3] + sectionGap;
    }
    if (original) {
      append(original, manifest, null, source.label);
      const noteById = new Map((manifest.subgraphs || []).map(s => [s.id, s]));
      const visited = new Set();
      function definitions(canvas) {
        for (const sub of canvas.definitions?.subgraphs || []) {
          if (visited.has(sub.id)) continue;
          visited.add(sub.id);
          append(sub, noteById.get(sub.id), sub.id, sub.name || sub.id);
          definitions(sub);
        }
      }
      definitions(original);
    } else if (manifest.nodes?.length && manifest.nodes.every(n => n.pos && n.size && n.type)) {
      // Keep other installed source sections usable when an original file is missing.
      // The GGUF annotations alone contain no authored canvas to render.
      append(manifest, manifest, null, source.label, true);
      for (const sub of manifest.subgraphs || []) append(sub, sub, sub.id, sub.name || sub.id, true);
    }
    graph.links.push(...connectSubgraphs(source, sourceNodes));
    source.bounds = source.sections.length ? extents(source.sections.map(s => s.bounds)) : [x, 0, 0, 0];
    x += source.bounds[2] + sourceGap;
  }
  graph.bounds = extents(graph.sources.filter(s => s.sections.length).map(s => s.bounds));
  return graph;
}
