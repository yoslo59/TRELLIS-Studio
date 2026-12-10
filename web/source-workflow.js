const profiles = {
  direct3d_max_detail: 'Direct3D V3 · Max Detail',
  direct3d_multiview: 'Direct3D V3 · Multiview',
  direct3d_low_poly: 'Direct3D V3 · Low Poly',
  direct3d_low_vram: 'Direct3D V3 · Low VRAM',
};
const ns = 'http://www.w3.org/2000/svg';
const host = document.getElementById('source-workflow');
const params = new URLSearchParams(location.search);
const profile = params.get('profile');
const embedded = params.get('embedded') === '1';
const make = (name, text, className) => {
  const item = document.createElement(name);
  if (className) item.className = className;
  if (text !== undefined) item.textContent = text;
  return item;
};
function svg(name, attributes = {}, value) {
  const item = document.createElementNS(ns, name);
  for (const [key, val] of Object.entries(attributes)) item.setAttribute(key, String(val));
  if (value !== undefined) item.textContent = String(value);
  return item;
}
function button(label, title, action) {
  const b = make('button', label);
  b.type = 'button';
  b.title = title;
  b.setAttribute('aria-label', title);
  b.addEventListener('click', action);
  return b;
}
function choice(labelText, optionText) {
  const label = make('label',labelText);
  const select = make('select');
  select.append(new Option(optionText,''));
  label.append(select);
  return [label,select];
}
const clamp = (value, min, max) => Math.min(max,Math.max(min,value));
const colour = value => /^#[0-9a-f]{3}([0-9a-f]{3})?$/i.test(value || '') ? value : '#78979a';
function state(node) {
  return node.inStudio ? 'Studio operator' : node.selectionResolved ? 'Selection resolved in Studio' : 'Source canvas only';
}
function portColour(type) {
  const t = String(type).toUpperCase();
  if (t.includes('MESH') || t === 'TRIMESH') return '#b4c681';
  if (/IMAGE|MASK/.test(t)) return '#85c5db';
  if (/CONDITION|CLIP/.test(t)) return '#dfac7d';
  if (/MODEL|VAE|LATENT/.test(t)) return '#b6a1d9';
  return '#8d9f9e';
}
function displayValue(value) {
  return typeof value === 'string' ? value : JSON.stringify(value);
}
function shorten(value, width, fontSize) {
  const text = String(value);
  const max = Math.max(4,Math.floor(width/(fontSize*.58)));
  return text.length > max ? text.slice(0,max-1) + '…' : text;
}
function render(model, original) {
  const originalNodes = new Map((original?.nodes || []).map(n=>[String(n.id),n]));
  const originalGroups = original?.groups || [];
  host.classList.toggle('source-embedded',embedded);
  const nodes = new Map(model.nodes.map(node => [String(node.id),node]));
  const header = make('header',undefined,'source-header');
  const back = make('a','Studio','source-brand');
  back.href = '/';
  const mark = make('img');
  Object.assign(mark,{src:'trellis-mark.svg',width:27,height:27,alt:''});
  back.prepend(mark);
  const heading = make('div',undefined,'source-title');
  const sourceTitle = model.label || profiles[profile] || model.file?.replace(/\.json$/i,'').replaceAll('_',' ') || profile;
  heading.append(make('p','PixelArtistry · source workflow'),make('h1',sourceTitle));
  const link = make('a','Publisher’s workflow ↗','source-link');
  const sourceURL = new URL(model.sourceUrl);
  if (!['https://github.com','https://drive.google.com'].includes(sourceURL.origin)) throw Error('Invalid workflow source link.');
  Object.assign(link,{href:sourceURL.href,target:'_blank',rel:'noopener noreferrer'});
  if (!embedded) header.append(back);
  header.append(heading);
  if (model.originalUrl) {
    const file = make('a','Original JSON','source-link');
    file.href = model.originalUrl;
    file.download = model.file;
    header.append(file);
  }
  header.append(link);
  document.title = sourceTitle+' · Source workflow';

  const tools = make('div',undefined,'source-tools');
  const [groupLabel,groupPicker] = choice('Group','Entire canvas');
  const [nodeLabel,nodePicker] = choice('Node','Select a node');
  model.groups.forEach((g,i) => groupPicker.append(new Option(g.title,String(i))));
  [...nodes.values()].sort((a,b) => Number(a.id)-Number(b.id)).forEach(n => {
    nodePicker.append(new Option('#'+n.id+' · '+(n.title || n.type),String(n.id)));
  });
  const [canvasLabel,canvasPicker] = choice('Canvas','Main canvas');
  for (const sub of model.nested || []) canvasPicker.append(new Option(sub.name,sub.id));
  canvasPicker.value = model.currentSub || '';
  canvasPicker.addEventListener('change',()=>location.assign(subUrl(canvasPicker.value)));
  const zoom = make('div',undefined,'source-zoom');
  const percentage = make('output');
  percentage.setAttribute('aria-label','Canvas zoom');
  zoom.append(button('−','Zoom out',() => zoomAt(scale/1.35)),percentage,
              button('+','Zoom in',() => zoomAt(scale*1.35)),button('Fit canvas','Fit entire canvas',fitAll));
  const stats = make('p',model.nodes.length+' nodes · '+model.links.length+' connections · '+model.groups.length+' groups',
                     'source-stats');
  if (model.nested?.length) tools.append(canvasLabel);
  tools.append(groupLabel,nodeLabel,zoom,stats);
  const layout = make('div',undefined,'source-layout');
  const view = make('section',undefined,'source-view');
  view.setAttribute('aria-label','Original ComfyUI canvas');
  const canvas = svg('svg',{class:'source-canvas',role:'group','aria-label':'Workflow canvas',
                            'aria-describedby':'source-help',tabindex:'0'});
  const defs = svg('defs');
  const grid = svg('pattern',{id:'source-grid',width:24,height:24,patternUnits:'userSpaceOnUse'});
  grid.append(svg('circle',{cx:3,cy:3,r:1,fill:'#42524c'}));
  defs.append(grid);
  const gridRect = svg('rect',{width:'100%',height:'100%',fill:'url(#source-grid)'});
  const world = svg('g');
  const groupLayer = svg('g',{'pointer-events':'none','aria-hidden':'true'});
  const lineLayer = svg('g',{'pointer-events':'none','aria-hidden':'true'});
  const nodeLayer = svg('g');
  world.append(groupLayer,lineLayer,nodeLayer);
  canvas.append(defs,gridRect,world);
  const help = make('p','Drag to pan. Scroll to zoom. With the canvas focused, use the arrows to pan, + or − to zoom and Home to fit.','source-help');
  help.id = 'source-help';
  view.append(canvas,help);
  const inspector = make('aside',undefined,'source-inspector');
  inspector.setAttribute('aria-label','Node details');
  const info = make('div');
  info.setAttribute('aria-live','polite');
  const visual = make('div',undefined,'source-visuals');
  inspector.append(info,visual);
  let live = {};
  let visualTag = null;
  const dialog = make('dialog',undefined,'source-image-dialog');
  const dialogLabel = make('h2','Stage preview');
  dialogLabel.id = 'source-image-title';
  dialog.setAttribute('aria-labelledby',dialogLabel.id);
  const expanded = make('img');
  dialog.append(dialogLabel,expanded,button('Close','Close enlarged preview',()=>dialog.close()));
  dialog.addEventListener('click',event=>{ if (event.target === dialog) dialog.close(); });
  layout.append(view,inspector);
  host.replaceChildren(header,tools,layout,dialog);

  // Source positions are the top-left of each Comfy body; its 30-unit header extends upwards.
  const rowY = i => 10 + i*20;
  const frame = n => [Number(n.pos[0]),Number(n.pos[1])-30,Math.max(28,Number(n.size[0])),n.flags?.collapsed ? 30 : Math.max(22,Number(n.size[1]))+30];
  const frames = [...nodes.values()].map(frame).concat(model.groups.map(g => g.box.map(Number)));
  const left = Math.min(...frames.map(b=>b[0])), top = Math.min(...frames.map(b=>b[1]));
  const bounds = [left,top,Math.max(...frames.map(b=>b[0]+b[2]))-left,Math.max(...frames.map(b=>b[1]+b[3]))-top];
  const incoming = new Set(model.links.map(([, , id, port])=>String(id)+'/'+port));
  function visibleInputs(node) {
    const raw = originalNodes.get(String(node.id));
    return (node.inputs || []).map((p,i)=>({...p,index:i})).filter(p=>
      !raw?.inputs?.[p.index]?.widget || incoming.has(String(node.id)+'/'+p.index));
  }
  function widgets(node) {
    const raw = originalNodes.get(String(node.id));
    const values = raw?.widgets_values || node.widgets_values || [];
    const named = raw?.widgets_values_named;
    if (named && !Array.isArray(named) && Object.keys(named).length === values.length) {
      return Object.entries(named).map(([name,value])=>[name,displayValue(value)]);
    }
    const names = (raw?.inputs || []).filter(p=>p.widget).map(p=>p.widget.name || p.name);
    const rows = [];
    let index = 0;
    for (const name of names) {
      if (index >= values.length) break;
      rows.push([name,displayValue(values[index++])]);
      if ((name === 'seed' || name === 'noise_seed') && ['fixed','randomize','increment','decrement'].includes(values[index])) {
        rows.push(['control_after_generate',values[index++]]);
      }
    }
    while (index < values.length) rows.push(['',displayValue(values[index++])]);
    return rows;
  }
  const domNodes = new Map();
  const lines = [];
  let scale = 1, tx = 0, ty = 0, fitted = null, selected = null, drag = null;

  function update() {
    world.setAttribute('transform','translate('+tx+' '+ty+') scale('+scale+')');
    percentage.value = Math.round(scale*100)+'%';
  }
  function fit(box, mode) {
    const {width,height} = canvas.getBoundingClientRect();
    if (width <= 0 || height <= 0) return;
    scale = clamp(Math.min((width-44)/Math.max(1,box[2]),(height-44)/Math.max(1,box[3])),.008,2.25);
    tx = width/2 - (box[0]+box[2]/2)*scale;
    ty = height/2 - (box[1]+box[3]/2)*scale;
    fitted = {box,mode};
    update();
  }
  function fitAll() {
    groupPicker.value = '';
    fit(bounds,'all');
  }
  function zoomAt(next, x, y) {
    const rect = canvas.getBoundingClientRect();
    x ??= rect.width/2; y ??= rect.height/2;
    const value = clamp(next,.008,3.8);
    tx = x-(x-tx)*value/scale; ty = y-(y-ty)*value/scale;
    scale = value; fitted = null;
    update();
  }

  model.groups.forEach((g,index) => {
    const [x,y,w,h] = g.box;
    const c = colour(g.color);
    const font = Number(originalGroups[index]?.font_size) || 24;
    groupLayer.append(svg('rect',{x,y,width:w,height:h,fill:c,'fill-opacity':.10,stroke:c,'stroke-width':2,'stroke-opacity':.70}),
                      svg('text',{x:x+9,y:y+font,fill:c,'font-size':font,'font-weight':600},shorten(g.title,w-16,font)));
  });
  for (const [fromKey,output,toKey,input,type] of model.links) {
    const from = nodes.get(String(fromKey)), to = nodes.get(String(toKey));
    if (!from || !to) continue;
    const x1 = from.pos[0]+from.size[0]-9, y1 = from.pos[1]+(from.flags?.collapsed ? -15 : rowY(output));
    const slot = visibleInputs(to).findIndex(p=>p.index === Number(input));
    const x2 = to.pos[0]+9, y2 = to.pos[1]+(to.flags?.collapsed ? -15 : rowY(Math.max(0,slot)));
    const bend = clamp(Math.abs(x2-x1)*.45,35,340);
    const line = svg('path',{d:'M'+x1+' '+y1+' C'+(x1+bend)+' '+y1+', '+(x2-bend)+' '+y2+', '+x2+' '+y2,
                            fill:'none',stroke:portColour(type),class:'source-wire'});
    lineLayer.append(line);
    lines.push({line,from:String(fromKey),to:String(toKey)});
  }
  for (const n of nodes.values()) {
    const key = String(n.id), [x,y,width,height] = frame(n);
    const label = n.title || n.type;
    const group = svg('g',{transform:'translate('+x+' '+y+')',class:'source-node',role:'button',
                           'aria-label':'Node '+key+' · '+label+' · '+state(n),'aria-pressed':'false',tabindex:'-1'});
    group.dataset.id = group.dataset.nodeId = key;
    const raw = originalNodes.get(key);
    group.append(svg('title',{},'#'+key+' · '+label+' · '+n.type+' · '+state(n)),
                 svg('rect',{class:'node-shell',width,height,rx:5}),
                 svg('rect',{class:'node-bar',width,height:29,rx:5}),
                 svg('circle',{cx:12,cy:14,r:4.5,fill:n.inStudio ? '#a9db7c' : n.selectionResolved ? '#e2ba7e' : '#829690'}),
                 svg('text',{x:23,y:19,class:'node-title'},shorten(label,width-32,14)));
    if (raw?.bgcolor) group.querySelector('.node-shell').style.fill = colour(raw.bgcolor);
    if (raw?.color) group.querySelector('.node-bar').style.fill = colour(raw.color);
    for (const [ports, isInput] of n.flags?.collapsed ? [] : [[visibleInputs(n),true],[n.outputs || [],false]]) {
      ports.forEach((port,i) => {
        const cy = 30+rowY(i);
        const cx = isInput ? 9 : width-9;
        group.append(svg('circle',{cx,cy,r:3.5,fill:portColour(port.type)}),
                     svg('text',{x:cx+(isInput ? 8 : -8),y:cy+4,'text-anchor':isInput?'start':'end',class:'node-port'},
                         shorten(port.name || port.type,width*.45-15,11)));
      });
    }
    const rows = widgets(n);
    const note = !n.flags?.collapsed && /^(Note|MarkdownNote)$/.test(n.type);
    if (note && rows.length) {
      const area = svg('foreignObject',{x:10,y:36,width:Math.max(1,width-20),height:Math.max(1,height-44)});
      const content = make('div',rows.map(([,v])=>v).join('\n'),'node-note');
      area.append(content);
      group.append(area);
    }
    const start = 36 + Math.max(visibleInputs(n).length,(n.outputs || []).length)*20;
    const limit = note ? 0 : Math.max(0,Math.min(rows.length,Math.floor((height-start-4)/21)));
    for (let i=0;i<limit;i++) {
      const row = start+i*21;
      group.append(svg('rect',{x:8,y:row,width:width-16,height:18,rx:7,class:'node-widget'}),
                   svg('text',{x:15,y:row+13,class:'node-value'},shorten(rows[i].filter(Boolean).join('     '),width-33,11)));
    }
    group.append(svg('circle',{class:'source-has-image',cx:width-9,cy:14,r:5,'aria-hidden':'true'}));
    nodeLayer.append(group);
    domNodes.set(key,group);
  }

  function detailList(title, values) {
    const part = make('section');
    part.append(make('h3',title));
    const list = make('ul',undefined,'source-port-list');
    for (const [a,b] of values) {
      const li = make('li');
      li.append(make('span',a),make('code',b));
      list.append(li);
    }
    part.append(list);
    return part;
  }
  function publish(name,detail={}) {
    document.dispatchEvent(new CustomEvent(name,{detail,bubbles:true}));
  }
  function previewUrl(url) {
    if (typeof url !== 'string' || !url) return null;
    try {
      const resolved = new URL(url,location.href);
      return resolved.origin === location.origin && ['http:', 'https:', 'blob:'].includes(resolved.protocol) ? resolved.href : null;
    } catch { return null; }
  }
  function packets(node) {
    if (!node?.inStudio) return null;
    return live.visuals?.[String(node.studioNodeId ?? node.studioId ?? node.id)];
  }
  function fillVisual() {
    const item = nodes.get(selected);
    const packet = packets(item);
    const tag = JSON.stringify([selected,packet || null]);
    if (tag === visualTag) return;
    visualTag = tag;
    visual.replaceChildren();
    if (!packet) return;
    if (packet.notice) visual.append(make('p',packet.notice));
    for (const group of packet.groups || []) {
      const thumbs = make('div',undefined,'source-thumbs');
      for (const image of group.images || []) {
        const url = previewUrl(image.url);
        if (!url) continue;
        const label = image.label || group.label || 'Stage preview';
        const thumbnail = button('', 'Enlarge '+label,()=>{
          dialogLabel.textContent=label;
          Object.assign(expanded,{src:url,alt:label});
          if (!dialog.open) dialog.showModal();
        });
        const picture = make('img');
        Object.assign(picture,{src:url,alt:label,loading:'lazy',decoding:'async'});
        thumbnail.append(picture);
        thumbs.append(thumbnail);
      }
      if (thumbs.childElementCount) visual.append(make('h3',group.label || 'Previews'),thumbs);
    }
    if (packet.openModel) visual.append(button('Open model','Open final model in Studio',()=>publish('source-workflow-open-model')));
  }
  function select(key, centre=false) {
    const n = nodes.get(key);
    if (!n) return;
    if (selected !== null) domNodes.get(selected).setAttribute('aria-pressed','false');
    selected = key;
    domNodes.get(key).setAttribute('aria-pressed','true');
    nodePicker.value = key;
    for (const item of lines) item.line.classList.toggle('connected',item.from === key || item.to === key);
    const meta = make('p','#'+key+' · '+state(n),'source-status');
    info.replaceChildren(meta,make('h2',n.title || n.type),make('code',n.type,'source-type'));
    const definition = model.nested?.find(g=>g.id === n.type);
    if (definition) {
      const go = make('a','Open subgraph · '+definition.name,'source-sub-link');
      go.href = subUrl(definition.id);
      info.append(go);
    }
    if (n.changes) info.append(make('p',n.changes,'source-change'));
    info.append(button('Fit node','Fit selected node in canvas',() => fit(frame(n),'node')));
    for (const [label,ports] of [['Inputs',n.inputs],['Outputs',n.outputs]]) {
      if (ports?.length) info.append(detailList(label,ports.map(p=>[p.name || 'Unnamed port',p.type || 'Any'])));
    }
    const rows = widgets(n);
    if (rows.length) {
      const section = make('section');
      section.append(make('h3','Saved widget values'));
      const list = make('ol',undefined,'source-values');
      rows.forEach(([name,value])=>list.append(make('li',name ? name+' = '+value : value)));
      section.append(list);
      info.append(section);
    }
    fillVisual();
    if (centre) {
      groupPicker.value = '';
      fit(frame(n),'node');
    }
  }

  info.append(make('h2','Original canvas'),make('p','Select a node to inspect its ports, saved settings and its role in the Studio recipe.'));
  const legend = make('ul',undefined,'source-legend');
  for (const [key,label] of [['operator','Studio operator'],['resolved','Selection resolved in Studio'],['other','Source canvas only']]) {
    const li = make('li',label);
    li.dataset.kind = key;
    legend.append(li);
  }
  info.append(legend);
  groupPicker.addEventListener('change',() => {
    if (groupPicker.value === '') fitAll();
    else fit(model.groups[Number(groupPicker.value)].box,'group');
  });
  nodePicker.addEventListener('change',() => select(nodePicker.value,true));
  canvas.addEventListener('wheel',event=>{
    event.preventDefault();
    const box = canvas.getBoundingClientRect();
    const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? box.height : 1;
    zoomAt(scale*Math.exp(-clamp(event.deltaY*unit,-900,900)*.0015),event.clientX-box.left,event.clientY-box.top);
  },{passive:false});
  canvas.addEventListener('pointerdown',event=>{
    if (event.button !== 0 || !event.isPrimary) return;
    canvas.focus({preventScroll:true});
    canvas.setPointerCapture(event.pointerId);
    drag={id:event.pointerId,x:event.clientX,y:event.clientY,tx,ty,moved:false,node:event.target.closest('[data-id]')?.dataset.id};
  });
  canvas.addEventListener('pointermove',event=>{
    if (!drag || drag.id !== event.pointerId) return;
    const dx = event.clientX-drag.x, dy=event.clientY-drag.y;
    if (Math.hypot(dx,dy)>3) drag.moved = true;
    if (drag.moved) { tx=drag.tx+dx; ty=drag.ty+dy; fitted=null; update(); }
  });
  canvas.addEventListener('pointerup',event=>{
    if (!drag || drag.id !== event.pointerId) return;
    if (!drag.moved && drag.node) select(drag.node);
    drag=null;
    canvas.releasePointerCapture(event.pointerId);
  });
  canvas.addEventListener('lostpointercapture',()=>{ drag=null; });
  nodeLayer.addEventListener('click',event=>{
    // Keyboard/assistive activation has no corresponding pointer sequence.
    const key = event.target.closest('[data-id]')?.dataset.id;
    if (event.detail === 0 && key) select(key);
  });
  canvas.addEventListener('keydown',event=>{
    const moves={ArrowLeft:[50,0],ArrowRight:[-50,0],ArrowUp:[0,50],ArrowDown:[0,-50]};
    if (moves[event.key]) { tx+=moves[event.key][0]; ty+=moves[event.key][1]; fitted=null; update(); }
    else if (['+','='].includes(event.key)) zoomAt(scale*1.35);
    else if (event.key === '-') zoomAt(scale/1.35);
    else if (event.key === 'Home') fitAll();
    else return;
    event.preventDefault();
  });
  document.addEventListener('source-workflow-select',event=>select(String(event.detail?.id),Boolean(event.detail?.fit)));
  document.addEventListener('source-workflow-state',event=>{
    const previous = String(live.activeNode ?? '');
    live = event.detail || {};
    const active = String(live.activeNode ?? '');
    for (const [key,node] of nodes) {
      const target = domNodes.get(key);
      const current = Boolean(node.inStudio && active && String(node.studioNodeId ?? node.studioId ?? key) === active);
      target.classList.toggle('is-running',current && live.runState === 'running');
      const packet = packets(node);
      target.classList.toggle('has-previews',Boolean(packet?.groups?.some(g=>g.images?.length) || packet?.openModel));
      if (live.follow && active !== previous && current) select(key,true);
    }
    fillVisual();
  });
  document.addEventListener('keydown',event=>{
    if (event.key === 'Escape' && embedded && !dialog.open) { event.preventDefault(); publish('source-workflow-close'); }
  });
  nodeLayer.addEventListener('dblclick',event=>{
    const key = event.target.closest('[data-node-id]')?.dataset.nodeId;
    if (packets(nodes.get(key))?.openModel) publish('source-workflow-open-model');
  });
  new ResizeObserver(()=>{ if (fitted) fit(fitted.box,fitted.mode); }).observe(canvas);
  fitAll();
  publish('source-workflow-ready',{profile,subgraph:model.currentSub || null});
}
function subUrl(id) {
  const page = new URL(location.href);
  if (id) page.searchParams.set('subgraph',id);
  else page.searchParams.delete('subgraph');
  return page.href;
}
function subCanvas(model,sub) {
  const nodes = sub.nodes.map(n=>({...n,title:n.title || n.type,inputs:n.inputs || [],outputs:n.outputs || []}));
  function boundary(key,title,ports,isInput) {
    const n=sub[key];
    if (!n?.bounding || nodes.some(item=>String(item.id) === String(n.id))) return;
    const [x,y,w,h]=n.bounding;
    nodes.push({id:n.id,pos:[x,y+30],size:[w,Math.max(h-30,20)],title,type:title,
                inputs:isInput ? [] : ports,outputs:isInput ? ports : [],inStudio:false});
  }
  boundary('inputNode','Subgraph inputs',sub.inputs || [],true);
  boundary('outputNode','Subgraph outputs',sub.outputs || [],false);
  return {...model,nodes,groups:(sub.groups || []).map(g=>({...g,box:g.box || g.bounding})),
         links:(sub.links || []).map(l=>Array.isArray(l) ? (l.length === 6 ? l.slice(1) : l)
                 : [l.origin_id,l.origin_slot,l.target_id,l.target_slot,l.type]),
         label:sub.name};
}
// The publisher's JSON owns the canvas. Studio supplies only per-node execution annotations.
function authoredCanvas(raw, annotations) {
  const hints = new Map((annotations?.nodes || []).map(node=>[String(node.id),node]));
  return {...raw,
    nodes:raw.nodes.map(node=>{
      const hint = hints.get(String(node.id));
      return {...node,inStudio:hint?.inStudio === true,selectionResolved:hint?.selectionResolved === true,
              studioNodeId:hint?.studioNodeId,changes:hint?.changes};
    }),
    groups:(raw.groups || []).map(group=>({...group,box:group.bounding})),
    links:(raw.links || []).map(link=>Array.isArray(link) ? link.slice(1) :
      [link.origin_id,link.origin_slot,link.target_id,link.target_slot,link.type]),
  };
}
async function boot() {
  try {
    if (!profile || !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,100}$/.test(profile)) throw Error('Choose a source workflow in Studio.');
    const response = await fetch('./direct3d-source/'+profile+'.json',{credentials:'same-origin'});
    if (!response.ok) throw Error('The saved original workflow is unavailable.');
    const model = await response.json();
    let original = null;
    if (model.originalUrl) {
      const path = new URL(model.originalUrl,location.href);
      if (path.origin !== location.origin) throw Error('The saved original workflow must be served by Studio.');
      const raw = await fetch(path,{credentials:'same-origin'});
      if (!raw.ok) throw Error('The original ComfyUI canvas could not be read.');
      // Preserve authored 64-bit sampler seeds when displaying widget values.
      const content = await raw.text();
      const tokens = /"(?:\\.|[^"\\])*"|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
      original = JSON.parse(content.replace(tokens,value=>{
        if (/^-?\d{16,}$/.test(value) && !Number.isSafeInteger(Number(value))) return JSON.stringify(value);
        return value;
      }));
    }
    const definitions = original?.definitions?.subgraphs || [];
    const nested = definitions.map(definition=>authoredCanvas(definition,
      model.subgraphs?.find(item=>item.id === definition.id)));
    const subId = params.get('subgraph');
    const sub = subId ? nested.find(item=>item.id === subId) : null;
    if (subId && !sub) throw Error('Unknown source subgraph.');
    const graph = sub ? subCanvas(model,sub) : {...model,...authoredCanvas(original,model)};
    graph.nested = nested;
    graph.currentSub = subId;
    render(graph,sub ? definitions.find(item=>item.id === subId) || sub : original);
  } catch (error) {
    const back = make('a','Return to Studio');
    back.href = '/';
    const message = make('section',undefined,'source-error');
    message.setAttribute('role','alert');
    message.append(make('h1','Source workflow'),make('p',error.message),back);
    host.replaceChildren(message);
  }
}
boot();
