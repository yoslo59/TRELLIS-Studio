import {sourceGraphCard} from './workflow-source-cards.js';
import {displayProfileText} from './profile-copy.js';

function element(tag, className, text) {
  const item = document.createElement(tag);
  item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
}

function phase(node, runtime) {
  if (runtime) return runtime.card.dataset.type;
  const text = [node.type,node.title,...(node.groupTitles || [])].join(' ');
  if (/Save(GLB|3D)|Export(Mesh|GLB)/i.test(node.type)) return 'output';
  if (/UltraTex|UTX|textur|material|albedo|roughness|normal map|UV|bak(e|ing)/i.test(text)) return 'texture';
  if (/reduc|simplif|reconstruct|retop|post.process|meshlib|WTiVo|QuadDC|remesh/i.test(text)) return 'mesh';
  if (/LoadImage|PreviewImage|BiRef|reference|foreground|mask|crop|camera|MoGe/i.test(text)) return 'reference';
  return 'geometry';
}

function wireType(type) {
  const value = String(type);
  if (/IMAGE|MASK/i.test(value)) return 'image';
  if (/MODEL|VAE/i.test(value)) return 'model';
  if (/LATENT/i.test(value)) return 'latent';
  if (/CONDITION|CLIP/i.test(value)) return 'condition';
  if (/TEXTURE|MATERIAL/i.test(value)) return 'texture';
  return 'mesh';
}

function sourceSection(label, raw, flow) {
  const section = element('section','workflow-graph-source-section');
  const heading = element('h3','workflow-graph-section-name',displayProfileText(label) || 'Workflow source');
  if (raw) {
    const download = element('a','workflow-source-download','JSON');
    download.href = raw.originalUrl;
    download.download = raw.file;
    download.title = 'Download original workflow JSON';
    heading.append(download);
  }
  section.append(heading);
  const columns = element('div','workflow-graph-source-columns');
  section.append(columns);
  flow.append(section);
  return columns;
}

// Keep the live editor controls, thumbnail elements and timers on the original Studio stage.
function bindStage(original) {
  if (!original) return {};
  return {
    mountFields() {
      const fields = document.createDocumentFragment();
      for (const child of [...original.card.children]) {
        if (!child.matches('.workflow-graph-node-title,.workflow-node-media')) fields.append(child);
      }
      return fields.childElementCount ? fields : null;
    },
    mountMedia() {
      const marker = original.card.querySelector('.workflow-graph-media-mark');
      return marker ? {marker,element:original.card.querySelector(':scope > .workflow-node-media')} : null;
    },
  };
}

export function mountSourceGraph({data,flow,lines,phaseNav,nodes,cables,center,observe}) {
  const effectiveLinks = [...cables];
  const mapped = new Set(), byOrigin = new Map(), primary = new Map();
  const sources = new Map(data.nodes.map(node=>[node.id,node]));
  const targets = new Map();
  const authoredPairs = new Map();
  const picker = element('select','workflow-graph-group-jump');
  picker.setAttribute('aria-label','Go to workflow group');
  picker.append(new Option('Go to group…',''));
  const allCards = [];
  function target(group, label, key, card) {
    if (!card) return;
    group.append(new Option(displayProfileText(label) || 'Workflow group',key));
    targets.set(key,card);
  }

  for (const lane of flow.querySelectorAll(':scope > .workflow-graph-lane')) lane.remove();
  flow.classList.add('workflow-graph-complete');
  lines.replaceChildren();
  cables.length = 0;
  function connect(from,to,kind,fromSlot,toSlot,type,fromDirection='output',toDirection='input') {
    if (!from || !to) return;
    const path = document.createElementNS('http://www.w3.org/2000/svg','path');
    path.dataset.type = type;
    if (kind) path.dataset.kind = kind;
    (fromDirection === 'input' ? from.inlet : from.outlet).classList.add('connected');
    (toDirection === 'output' ? to.outlet : to.inlet).classList.add('connected');
    lines.append(path);
    cables.push({from,to,path,fromSlot,toSlot,fromDirection,toDirection});
  }

  for (const source of data.sources) {
    for (const section of source.sections) {
      const label = section.subgraphId ? source.label + ' · ' + section.title : source.label;
      const columns = sourceSection(label, section.subgraphId || !source.available ? null : source, flow);
      const optionGroup = document.createElement('optgroup');
      optionGroup.label = displayProfileText(label) || 'Workflow source';
      const groupCards = new Map();
      for (const column of section.columns) {
        const lane = element('div','workflow-graph-lane');
        let previousGroup;
        for (const id of column.nodeIds) {
          const node = sources.get(id);
          if (!node) continue;
          const stageId = node.inStudio ? String(node.studioNodeId ?? node.sourceNodeId) : null;
          const original = stageId === null ? null : nodes.get(stageId);
          const owner = original && !mapped.has(stageId) ? original : null;
          const name = node.groupTitles?.[0];
          if (name && name !== previousGroup) lane.append(element('h4','workflow-graph-group-name',displayProfileText(name) || 'Workflow group'));
          previousGroup = name;
          const card = sourceGraphCard({...node,phaseType:phase(node,original)},bindStage(owner));
          if (owner) {
            const hadPreview = card.card.querySelector('.workflow-node-media:not([hidden])');
            card.card.open = Boolean(hadPreview);
            if (owner.stamp) card.stamp.replaceWith(owner.stamp);
            if (owner.card.hasAttribute('aria-current')) card.card.setAttribute('aria-current','step');
            if (owner.card.classList.contains('is-inactive')) card.card.classList.add('is-inactive');
            Object.assign(owner,{card:card.card,inlet:card.inlet,outlet:card.outlet,socket:card.socket});
            primary.set(stageId,{card:owner,source:section.id});
            mapped.add(stageId);
          }
          const displayed = owner || card;
          lane.append(displayed.card);
          byOrigin.set(node.id,displayed);
          allCards.push(displayed);
          for (const groupId of node.groupIds || []) if (!groupCards.has(groupId)) groupCards.set(groupId,displayed.card);
        }
        columns.append(lane);
      }
      target(optionGroup,label,section.id,columns.querySelector('.workflow-graph-node'));
      for (const group of data.groups.filter(item=>item.sectionId === section.id)) {
        target(optionGroup,group.title,group.id,groupCards.get(group.id) || columns);
      }
      picker.append(optionGroup);
    }
  }

  for (const link of data.links) {
    const from = byOrigin.get(link.from), to = byOrigin.get(link.to);
    connect(from,to,link.kind,link.fromSlot,link.toSlot,wireType(link.type),link.fromDirection,link.toDirection);
    if (from && to) {
      if (!authoredPairs.has(from)) authoredPairs.set(from,new Set());
      authoredPairs.get(from).add(to);
    }
  }

  // Include Studio-specific inputs, outputs, finishing stages and their real hand-offs.
  const extra = [...nodes].filter(([id])=>!mapped.has(id));
  if (extra.length) {
    const columns = sourceSection('Studio stages',null,flow);
    const lane = element('div','workflow-graph-lane');
    for (const [,node] of extra) {
      lane.append(node.card);
      allCards.push(node);
    }
    columns.append(lane);
    target(picker,'Studio stages','studio-stages',extra[0][1].card);
  }
  for (const link of effectiveLinks) {
    if (authoredPairs.get(link.from)?.has(link.to)) continue;
    const from = primary.get(link.from.stage.id), to = primary.get(link.to.stage.id);
    // Shortcuts within one source are already represented by its original operators and wiring.
    if (from && to && from.source === to.source) continue;
    connect(link.from,link.to,'studio-handoff',undefined,undefined,link.path.dataset.type);
  }
  picker.onchange = () => {
    center(targets.get(picker.value));
    picker.value = '';
  };
  if (picker.options.length > 1) phaseNav.append(picker);
  for (const item of allCards) observe(item.card);
  return {
    firstForPhase(type) {
      return allCards.find(node=>node.card.dataset.type === type && !node.card.classList.contains('is-inactive'))?.card;
    },
    observeAll() { for (const item of allCards) observe(item.card); },
  };
}
