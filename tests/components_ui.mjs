import assert from 'node:assert/strict';
import {test} from 'node:test';

// Small DOM adapter: execute the real component controller without a browser,
// retaining its asynchronous API, dialog and timer behavior.
class Element {
  constructor(tag) { this.tagName=tag;this.children=[];this.className='';this.events={};this.hidden=false;this.disabled=false;this.open=false;this.attributes={};this.classList={add:name=>{this.className+=' '+name;}}; }
  append(...nodes) { this.children.push(...nodes.map(node=>typeof node==='string'?new Text(node):node)); }
  replaceChildren(...nodes) { this.children=[];this.append(...nodes); }
  set textContent(value) { this.children=[new Text(String(value))]; }
  get textContent() { return this.children.map(node=>node.textContent).join(''); }
  get lastChild() { return this.children.at(-1); }
  setAttribute(name,value) { this.attributes[name]=value; }
  addEventListener(name,fn) { (this.events[name]??=[]).push(fn); }
  dispatchEvent(event) { for(const fn of this.events[event.type]||[])fn(event); }
  querySelector(tag) { return all(this,node=>node.tagName===tag)[0]||null; }
  showModal() { this.open=true; }
  close() { this.open=false;this.dispatchEvent({type:'close'}); }
  click() { if(!this.disabled)this.onclick?.(); }
}
class Text { constructor(value) { this.textContent=value; } }
function all(node,predicate) { return node.children.flatMap(child=>child instanceof Element?[...(predicate(child)?[child]:[]),...all(child,predicate)]:[]); }
function documentFixture() { return {body:new Element('body'),events:[],getElementById(){return null;},createElement:tag=>new Element(tag),createElementNS(namespace,tag){const node=new Element(tag);node.namespaceURI=namespace;return node;},createTextNode:value=>new Text(value),dispatchEvent(event){this.events.push(event.type);}}; }
globalThis.document=documentFixture();
const {createComponentsPanel}=await import('../web/components.js');
const flush=async()=>{for(let i=0;i<12;i++)await Promise.resolve();};
const inventory=(name='Workshop',status='ready')=>({components:[{id:'workshop',name,status}],can_manage:true,local_actions:false,busy:false});

function fixture(t,{delay=null,timeoutMs=30000}={}) {
  t.mock.timers.enable({apis:['setTimeout']});
  globalThis.document=documentFixture();const doc=document;
  const requests=[];
  const api=(path,body,{signal}={})=>new Promise((resolve,reject)=>{
    const row={path,body,signal,done:false,resolve(value){this.done=true;resolve(value);},reject(error){this.done=true;reject(error);}};
    requests.push(row);
    if(delay!==null)setTimeout(()=>row.resolve(inventory()),delay);
  });
  const panel=createComponentsPanel({api,timeoutMs});
  const find=name=>all(panel.element,node=>node.className.split(' ').includes(name))[0];
  const state=()=>({rows:all(panel.element,node=>node.tagName==='h3').map(node=>node.textContent),summary:find('components-summary').querySelector('strong')?.textContent||'',
    status:find('components-status').textContent,notice:find('wb-notice').textContent});
  const rescan=()=>all(find('studio-dialog-actions'),node=>node.tagName==='button')[0].click();
  t.after(()=>panel.close());
  return {panel,requests,find,state,rescan,doc,async tick(ms){t.mock.timers.tick(ms);await flush();}};
}

test('slow inventories complete before the next poll and never overlap',async t=>{
  const f=fixture(t,{delay:5000});
  assert.equal(f.find('component-transfer').hidden,true);
  assert.equal(f.find('component-experiments').hidden,true);
  assert.equal(f.find('components-summary').hidden,true);
  f.panel.open();await flush();
  await f.tick(4200);assert.equal(f.requests.length,1);assert.deepEqual(f.state().rows,[]);
  await f.tick(800);assert.deepEqual(f.state().rows,['Workshop']);assert.equal(f.state().summary,'1 / 1 ready');
  await f.tick(1999);assert.equal(f.requests.length,1);
  await f.tick(1);assert.equal(f.requests.length,2);
  assert.deepEqual(f.state().rows,['Workshop']);assert.equal(f.requests.filter(row=>!row.done).length,1);
  await f.tick(5000);assert.equal(f.state().status,'Latest installation inventory');
});

test('close and reopen ignore old successes and old errors without losing the new view',async t=>{
  const f=fixture(t);f.panel.open();await flush();
  const old=f.requests[0];f.panel.element.open=false;f.panel.open();await flush();
  assert.equal(old.signal.aborted,true);assert.equal(f.requests.length,2);
  // A queued close event from the previous opening must not close the new view.
  f.panel.element.dispatchEvent({type:'close'});
  f.requests[1].resolve(inventory('New view'));await flush();
  old.reject(Error('Stale failure'));await flush();
  assert.deepEqual(f.state().rows,['New view']);assert.equal(f.state().notice,'');assert.equal(f.state().status,'Latest installation inventory');
});

test('a late GET cannot overwrite a completed manual rescan',async t=>{
  const f=fixture(t);f.panel.open();await flush();f.requests[0].resolve(inventory('Original'));await flush();
  const get=f.panel.refresh();await flush();const old=f.requests[1];
  f.rescan();await flush();assert.equal(f.requests[2].path,'/rescan');assert.equal(old.signal.aborted,true);
  f.requests[2].resolve(inventory('Fresh rescan'));await flush();
  old.resolve(inventory('Stale GET','missing'));await get;await flush();
  assert.deepEqual(f.state().rows,['Fresh rescan']);assert.equal(f.state().summary,'1 / 1 ready');
});

test('failed rescans retain the inventory and the error until a successful retry',async t=>{
  const f=fixture(t);f.panel.open();await flush();f.requests[0].resolve(inventory('Existing'));await flush();
  f.rescan();await flush();f.requests[1].reject(Error('Rescan failed'));await flush();
  assert.deepEqual(f.state().rows,['Existing']);assert.equal(f.state().notice,'Rescan failed');
  assert.match(f.state().status,/previous inventory is retained/);
  await f.tick(2000);assert.equal(f.requests[2].path,'');assert.deepEqual(f.state().rows,['Existing']);
  f.requests[2].resolve(inventory('Recovered'));await flush();assert.deepEqual(f.state().rows,['Recovered']);assert.equal(f.state().notice,'');
});

test('a hung initial GET times out, aborts its transport and can recover',async t=>{
  const f=fixture(t,{timeoutMs:10000});f.panel.open();await flush();const old=f.requests[0];
  await f.tick(10000);assert.equal(old.signal.aborted,true);assert.equal(f.requests.length,1);
  assert.match(f.state().notice,/timed out/);assert.match(f.state().status,/could not be checked/);
  assert.equal(f.find('components-summary').hidden,true);
  await f.tick(2000);assert.equal(f.requests.length,2);
  f.requests[1].resolve(inventory('Recovered after timeout'));await flush();
  old.resolve(inventory('Old timed-out GET'));await flush();
  assert.deepEqual(f.state().rows,['Recovered after timeout']);assert.equal(f.state().notice,'');
});

test('a rescan completed after reopening triggers a fresh read without painting stale data',async t=>{
  const f=fixture(t);f.panel.open();await flush();f.requests[0].resolve(inventory('Original'));await flush();
  f.rescan();await flush();f.panel.close();f.panel.open();await flush();
  assert.equal(f.requests.length,2);
  f.requests[1].resolve(inventory('Closed-view response'));await flush();
  await f.tick(0);assert.equal(f.requests.length,3);assert.equal(f.requests[2].path,'');
  assert.deepEqual(f.state().rows,['Original']);
  f.requests[2].resolve(inventory('Reopened current inventory'));await flush();
  assert.deepEqual(f.state().rows,['Reopened current inventory']);assert.ok(f.doc.events.includes('installation-changed'));
});
