import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
import {loadWorkflowSourceGraph} from '../web/workflow-source-data.js';
import {sourceGraphCard} from '../web/workflow-source-cards.js';
import {mountSourceGraph} from '../web/workflow-source-layout.js';
import {createWorkflowVisuals} from '../web/workflow-visuals.js';
import {createGraphTimers} from '../web/workflow-timings.js';

// Render the real graph cards and source layout while retaining attributes,
// option identities, socket maps and preview interactions for assertions.
class Text {
  constructor(value) { this.textContent=String(value); }
  remove() { if(this.parentElement)this.parentElement.children.splice(this.parentElement.children.indexOf(this),1);this.parentElement=null; }
}
class Element {
  constructor(tag) {
    this.tagName=tag;this.children=[];this.className='';this.dataset={};this.attributes={};this.events={};this.hidden=false;this.open=false;
    const names=()=>new Set(this.className.split(/\s+/).filter(Boolean));
    this.classList={
      add:(...values)=>{this.className=[...new Set([...names(),...values])].join(' ');},
      contains:value=>names().has(value),
      toggle:(value,force)=>{const set=names(),enabled=force??!set.has(value);if(enabled)set.add(value);else set.delete(value);this.className=[...set].join(' ');return enabled;},
    };
  }
  append(...values) { for(const value of values){const node=typeof value==='string'?new Text(value):value;node.remove?.();node.parentElement=this;this.children.push(node);} }
  prepend(...values) { const previous=[...this.children];this.replaceChildren(...values,...previous); }
  replaceChildren(...values) { for(const node of this.children)node.parentElement=null;this.children=[];this.append(...values); }
  set textContent(value) { this.replaceChildren(new Text(value)); }
  get textContent() { return this.children.map(node=>node.textContent).join(''); }
  get options() { return descendants(this,node=>node.tagName==='option'); }
  get childElementCount() { return this.children.filter(node=>node instanceof Element).length; }
  setAttribute(name,value) { this.attributes[name]=String(value); }
  getAttribute(name) { return this.attributes[name]??null; }
  hasAttribute(name) { return Object.hasOwn(this.attributes,name); }
  removeAttribute(name) { delete this.attributes[name]; }
  matches(selector) { return selector.split(',').some(value=>value.startsWith('.')?this.classList.contains(value.slice(1)):this.tagName===value); }
  querySelectorAll(selector) {
    if(selector.startsWith(':scope > '))return this.children.filter(node=>node instanceof Element&&node.matches(selector.slice(9)));
    return descendants(this,node=>node.matches(selector));
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0]??null; }
  remove() { if(this.parentElement)this.parentElement.children.splice(this.parentElement.children.indexOf(this),1);this.parentElement=null; }
  addEventListener(type,callback) { (this.events[type]??=[]).push(callback); }
  showModal() { this.open=true; }
  close() { this.open=false;for(const callback of this.events.close??[])callback(); }
  focus() {}
}
function descendants(root,predicate) { return root.children.flatMap(node=>node instanceof Element?[...(predicate(node)?[node]:[]),...descendants(node,predicate)]:[]); }
function fixture() {
  globalThis.document={
    createElement:tag=>new Element(tag),createTextNode:value=>new Text(value),
    createElementNS(namespace,tag){const node=new Element(tag);node.namespaceURI=namespace;return node;},
  };
  globalThis.Option=function(label,value){const node=new Element('option');node.textContent=label;node.value=value;return node;};
}
function prose(value) { return value.replace(/https?:\/\/[^\s<>"')\]]+/gi,''); }
function namedValues(card) {
  const rows=descendants(card,node=>node.tagName==='dl').flatMap(list=>list.children);
  return new Map(rows.flatMap((row,index)=>row.tagName==='dt'?[[row.textContent,rows[index+1].textContent]]:[]));
}

test('source cards clean visible labels while retaining saved widget and port identities',()=>{
  fixture();
  const node={id:'source/main/node/350',sourceNodeId:350,type:'SaveGLB',title:'PixelArtistry · Settings (low-poly)',
    groupTitles:['PixelArtistry · 3 Low-Poly + Bake'],changes:'PixelArtistry · Use Studio export',
    inputs:[{name:'mesh',localized_name:'PixelArtistry · Surface',type:'MESH',slot_index:2,link:9}],
    outputs:[{name:'mesh',type:'MESH',slot_index:4,links:[10]}],
    widgets_values:['PixelArtistry/output.glb','18446744073709551615',4500],
    widgets_values_named:{filename:'',seed:0,target_tris:0},phaseType:'mesh'};
  const before=JSON.stringify(node),item=sourceGraphCard(node),rows=namedValues(item.card);
  assert.equal(item.label.textContent,'Settings (low-poly)');
  assert.equal(item.card.getAttribute('aria-label'),'Settings (low-poly)');
  assert.equal(rows.get('Group'),'3 Low-Poly + Bake');
  assert.equal(rows.get('Studio adaptation'),'Use Studio export');
  assert.equal(rows.get('Operator'),'#350 · SaveGLB');
  assert.equal(rows.get('filename'),'PixelArtistry/output.glb');
  assert.equal(rows.get('seed'),'18446744073709551615');
  assert.equal(rows.get('target_tris'),'4500');
  assert.equal(rows.get('Surface'),'MESH');
  assert.equal(item.card.dataset.node,node.id);
  assert.deepEqual([...item.inputs.keys()],[2]);assert.deepEqual([...item.outputs.keys()],[4]);
  item.card.open=true;assert.equal(item.socket('input',2),item.inputs.get(2));assert.equal(item.socket('output',4),item.outputs.get(4));
  assert.equal(JSON.stringify(node),before);

  const note={id:'note',type:'MarkdownNote',title:'PixelArtistry',widgets_values:['PixelArtistry · Start here\nKeep this mesh watertight. https://github.com/pixelartistry/workflow']};
  const rendered=sourceGraphCard(note);
  assert.equal(rendered.label.textContent,'MarkdownNote');
  assert.doesNotMatch(prose(namedValues(rendered.card).get('Note')),/pixelartistry/i);
  assert.match(namedValues(rendered.card).get('Note'),/https:\/\/github.com\/pixelartistry\/workflow/);
  assert.equal(note.title,'PixelArtistry');
});

const profileKeys=['direct3d_low_poly','direct3d_low_vram','direct3d_max_detail','direct3d_multiview',
  'hi3d_comfy_1024','hi3d_comfy_1536','hi3d_comfy_lowpoly_1024','game_asset_character_part',
  'game_asset_native','high_detail_native','high_detail_pixal3d_multiview','game_asset_pixal3d_multiview','high_detail_pixal3d_turnaround'];
const fetchImpl=async url=>({ok:true,text:()=>readFile(new URL(url),'utf8')});

test('all bundled source graphs present neutral headings without changing sources or wiring',async()=>{
  fixture();
  let brandedHeadings=0,renderedNodes=0;
  const checkedSources=new Set();
  for(const key of profileKeys){
    const data=await loadWorkflowSourceGraph(key,{fetchImpl});
    // The pinned GGUF canvas is optional in source checkouts; other sources
    // remain inspectable through the controller's existing partial-load path.
    assert.ok(data.nodes.length,key);
    assert.ok(data.sources.every(source=>source.available||source.file==='High_Quality_GGUF.json'),key+' source availability');
    const before=JSON.stringify(data),flow=new Element('div'),lines=new Element('svg'),phaseNav=new Element('nav'),cables=[];
    const source=mountSourceGraph({data,flow,lines,phaseNav,nodes:new Map(),cables,center(){},observe(){}});
    assert.equal(JSON.stringify(data),before,key+' original graph data');
    const cards=descendants(flow,node=>node.classList.contains('workflow-graph-node'));
    assert.equal(cards.length,data.nodes.length,key);renderedNodes+=cards.length;
    for(const node of data.nodes)if(/pixelartistry/i.test([node.title,...node.groupTitles].join(' ')))brandedHeadings++;
    for(const node of descendants(flow,node=>['workflow-graph-section-name','workflow-graph-group-name','workflow-graph-node-label'].some(name=>node.classList.contains(name)))){
      assert.doesNotMatch(prose(node.textContent),/pixelartistry/i,key+' heading');
    }
    for(const card of cards){
      assert.doesNotMatch(prose(card.getAttribute('aria-label')),/pixelartistry/i,key+' accessible title');
      for(const[label,value]of namedValues(card))if(['Group','Groups','Studio adaptation','Note'].includes(label))assert.doesNotMatch(prose(value),/pixelartistry/i,key+' '+label);
    }
    for(const node of descendants(phaseNav,node=>['option','optgroup'].includes(node.tagName))){
      assert.doesNotMatch(prose(node.label??node.textContent),/pixelartistry/i,key+' jump label');
    }
    assert.deepEqual(cables.map(cable=>[cable.from.node.id,cable.to.node.id,cable.fromSlot,cable.toSlot,cable.fromDirection,cable.toDirection]),
      data.links.map(link=>[link.from,link.to,link.fromSlot,link.toSlot,link.fromDirection??'output',link.toDirection??'input']),key+' authored connections');
    for(const original of data.sources){
      if(!original.available)continue;
      if(checkedSources.has(original.originalUrl))continue;
      checkedSources.add(original.originalUrl);
      const bytes=await readFile(new URL(original.originalUrl));
      assert.equal(createHash('sha256').update(bytes).digest('hex'),original.sha256,original.file+' pinned hash');
      const download=descendants(flow,node=>node.classList.contains('workflow-source-download')).find(node=>node.href===original.originalUrl);
      assert.ok(download,original.file);assert.equal(download.download,original.file);assert.equal(download.title,'Download original workflow JSON');
    }
    assert.ok(source.firstForPhase('geometry')||source.firstForPhase('texture')||source.firstForPhase('mesh')||source.firstForPhase('reference'));
  }
  assert.ok(brandedHeadings>100,'exercise real authored labels');assert.ok(renderedNodes>1000,'exercise the source catalog');
});

test('preview labels are neutral while raw gallery selection and download targets remain intact',()=>{
  fixture();
  const stage={id:'350',title:'PixelArtistry · Texture preview'},visuals=createWorkflowVisuals(['350']);
  const media=visuals.mount(stage),parent=new Element('details');parent.append(media.element);
  const value={'350':{groups:[
    {label:'PixelArtistry · Albedo',images:[{label:'PixelArtistry · Front',url:'/files/PixelArtistry/front.png'}]},
    {label:'Albedo',images:[{label:'Back',url:'/files/back.png'}]},
  ]}};
  const before=JSON.stringify(value);visuals.update(value);
  const modes=descendants(media.element,node=>node.classList.contains('workflow-preview-mode'));
  assert.deepEqual(modes.map(node=>node.textContent),['Albedo','Albedo']);
  assert.deepEqual(modes.map(node=>node.getAttribute('aria-pressed')),['true','false']);
  modes[1].onclick();assert.deepEqual(modes.map(node=>node.getAttribute('aria-pressed')),['false','true']);
  modes[0].onclick();
  const tile=media.element.querySelector('.workflow-preview-tile');
  assert.equal(tile.textContent,'Front');assert.equal(tile.getAttribute('aria-label'),'Enlarge front');
  tile.onclick();assert.equal(visuals.dialog.querySelector('strong').textContent,'Texture preview · Albedo');
  assert.equal(visuals.dialog.querySelector('.workflow-preview-caption').textContent,'Front');
  assert.equal(visuals.dialog.querySelector('img').alt,'Front');
  assert.equal(visuals.dialog.querySelector('.workflow-preview-download').href,'/files/PixelArtistry/front.png');
  assert.equal(JSON.stringify(value),before);assert.equal(stage.title,'PixelArtistry · Texture preview');
});

test('historical timing rows clean their display without rewriting recorded stage labels',()=>{
  fixture();
  const el=(tag,className,text)=>{const node=document.createElement(tag);node.className=className??'';if(text!==undefined)node.textContent=text;return node;};
  const timers=createGraphTimers(el,new Map(),new Map());
  const snapshot={elapsed:2,partial:false,entries:[{label:'PixelArtistry · Surface repair',node:'350',start:0,duration:2,state:'done'}]};
  const before=JSON.stringify(snapshot);timers.timing.open=true;
  timers.update({state:'done',elapsed:2},snapshot);
  assert.equal(timers.timing.querySelector('ol').querySelector('span').textContent,'Surface repair');
  assert.equal(timers.timing.querySelector('.workflow-time-total').textContent,'Total 2s');
  assert.equal(JSON.stringify(snapshot),before);timers.stop();
});
