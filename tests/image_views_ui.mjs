import assert from 'node:assert/strict';
import {test} from 'node:test';
import {createHash} from 'node:crypto';
import {createImageViews} from '../web/image-views.js';

const roles = ['left', 'back', 'right'];
const names = {left: 'Left', back: 'Back', right: 'Right'};
const png = Object.fromEntries(roles.map(role => [role, Buffer.from('transport fixture ' + role)]));
const hash = value => createHash('sha256').update(value).digest('hex');
const tick = () => new Promise(resolve => setImmediate(resolve));
const deferred = () => { let resolve; const promise = new Promise(done => { resolve = done; }); return {promise, resolve}; };

function fixture({apiOverride, fetchOverride, ready = true} = {}) {
  const elements = new Map();
  const ids = ['imageViewsControls','generateViews','cancelViews','previewGeneratedViews','discardGeneratedViews',
    'viewsGenerationStatus','viewsGenerationProgress','viewsGenerationHelp','viewsPreviewDialog','applyGeneratedViews',
    'closeViewsPreview','viewsReplacementNotice','viewsPreviewFront','sideAngle','profileChoice',
    'viewsZoomDialog','viewsZoomImage','viewsZoomTitle','closeViewsZoom','enlargeViewsFront',...roles.map(role=>'enlargeViews'+names[role]),
    ...roles.flatMap(role => ['useGenerated'+names[role],'viewsPreview'+names[role],'viewsAngle'+names[role]])];
  for (const id of ids) elements.set(id, {id, dataset: {}, hidden: false, disabled: false, checked: false,
    textContent: '', open: false, events: {}, addEventListener(name, callback) { this.events[name] = callback; },
    removeAttribute() {}, close() { this.open = false; this.events.close?.(); }, showModal() { this.open = true; }});
  roles.forEach(role => { elements.get('useGenerated'+names[role]).dataset.role = role; });
  globalThis.document = {getElementById: id => elements.get(id)};
  const windowEvents = {};
  globalThis.window = {addEventListener(name, callback) { windowEvents[name] = callback; }};
  globalThis.location = {origin: 'http://studio.test'};
  const source = new File(['original front bytes'], 'source.webp', {type: 'image/webp'});
  const files = Object.fromEntries(roles.map(role => [role, new File(['existing '+role], role+'.png', {type:'image/png'})]));
  const original = {...files};
  let revision = 1, profile = 'profile-a';
  const applied = [];
  const multiview = {frontFile: source, active: true, sideAngle: 90, generationContext: 'multi',
    get referenceRevision() { return revision; }, referenceFile(role) { return files[role] || null; },
    applyGeneratedViews(selected, expected) {
      assert.equal(expected.source, this.frontFile);
      assert.equal(expected.angle, this.sideAngle);
      if (expected.revision !== revision) return false;
      Object.assign(files, selected); revision++; applied.push({...selected}); return true;
    }};
  const calls = [];
  let submitted;
  const api = async (url, options) => {
    calls.push([url,options]);
    if (url.endsWith('/options')) return {ready,credit_cost:1,message:ready?'':'UltraTex is missing.'};
    if (url === '/api/image-views' && options?.method === 'POST') submitted = {id:'operation1',
      source_sha256:options.body.get('source_sha256'),source_token:options.body.get('source_token'),side_angle:Number(options.body.get('side_angle'))};
    const overridden = apiOverride?.(url, options, submitted);
    if (overridden !== undefined) return overridden;
    if (url.endsWith('/cancel')) return {state:'cancelled'};
    if (url === '/api/image-views') return {...submitted,state:'queued'};
    return {...submitted,state:'done',views:roles.map(role => ({role,azimuth:{left:submitted.side_angle,back:180,right:-submitted.side_angle}[role],
      image_url:`/api/image-views/operation1/image/${role}?source_sha256=${submitted.source_sha256}`,
      output_sha256:hash(png[role]),width:768,height:768}))};
  };
  const fetchImage = fetchOverride || (async (url, options) => {
    assert.equal(options.credentials,'same-origin'); assert.equal(options.cache,'no-store');
    const role = new URL(url).pathname.split('/').at(-1);
    return {ok:true,blob:async()=>new Blob([png[role]],{type:'image/png'})};
  });
  const tool = createImageViews({api,multiview,fetchImage,contextKey:()=>profile,pollMs:1});
  return {tool,multiview,source,files,original,applied,calls,elements,windowEvents,
    replace(role,file) { files[role] = file; revision++; }, setProfile(value) { profile=value; }};
}

test('completed views stay outside the form until explicit selection, and only chosen roles replace inputs', async () => {
  const f=fixture(); await tick(); await f.tool.start();
  assert.equal(f.tool.busy,false); assert.equal(f.elements.get('viewsPreviewDialog').open,true);
  assert.deepEqual(f.files,f.original); assert.equal(f.applied.length,0);
  roles.forEach(role=>assert.equal(f.elements.get('useGenerated'+names[role]).checked,false));
  assert.equal(f.elements.get('applyGeneratedViews').disabled,true);
  const back=f.elements.get('useGeneratedBack'); back.checked=true; back.events.change();
  assert.match(f.elements.get('viewsReplacementNotice').textContent,/replaces the current back/);
  f.tool.applySelected();
  assert.equal(f.multiview.frontFile,f.source); assert.equal(f.files.left,f.original.left); assert.equal(f.files.right,f.original.right);
  assert.deepEqual(Buffer.from(await f.files.back.arrayBuffer()),png.back); assert.equal(f.applied.length,1);
  f.tool.openPreview();
  assert.equal(f.elements.get('viewsPreviewDialog').open,true);
  roles.forEach(role=>assert.equal(f.elements.get('useGenerated'+names[role]).checked,false));
  assert.equal(f.applied.length,1);
});

test('closing or discarding a completed preview never changes existing source files', async () => {
  const f=fixture(); await tick(); await f.tool.start();
  f.elements.get('closeViewsPreview').events.click();
  assert.deepEqual(f.files,f.original);
  assert.equal(f.elements.get('previewGeneratedViews').hidden,false);
  f.tool.openPreview(); assert.equal(f.elements.get('viewsPreviewDialog').open,true);
  f.elements.get('discardGeneratedViews').events.click();
  assert.deepEqual(f.files,f.original); assert.equal(f.elements.get('previewGeneratedViews').hidden,true);
  assert.equal(f.applied.length,0);
});

test('40-degree profiles submit and review their current angle, with an enlarged view before selection', async () => {
  const f=fixture();f.multiview.sideAngle=40;
  await tick();await f.tool.start();
  const post=f.calls.find(([url])=>url==='/api/image-views')[1].body;
  assert.equal(post.get('side_angle'),'40');
  assert.equal(f.elements.get('viewsAngleLeft').textContent,'40° requested');
  assert.equal(f.elements.get('viewsAngleRight').textContent,'-40° requested');
  f.elements.get('enlargeViewsRight').events.click();
  assert.equal(f.elements.get('viewsZoomDialog').open,true);
  assert.equal(f.elements.get('viewsZoomImage').src,f.elements.get('viewsPreviewRight').src);
  assert.equal(f.applied.length,0);
  f.elements.get('closeViewsZoom').events.click();
  assert.equal(f.elements.get('viewsPreviewDialog').open,true);
  assert.equal(f.elements.get('applyGeneratedViews').disabled,true);
});

test('a manually replaced reference invalidates a completed selection before apply', async () => {
  const f=fixture(); await tick(); await f.tool.start();
  f.elements.get('useGeneratedRight').checked=true;
  const manual=new File(['manual'], 'manual.png',{type:'image/png'});
  f.replace('right',manual); f.tool.sync(); f.tool.applySelected();
  assert.equal(f.files.right,manual); assert.equal(f.applied.length,0);
  assert.equal(f.elements.get('viewsPreviewDialog').open,false);
});

test('source, profile, mode and angle changes cancel late POST replies rather than accepting stale previews', async () => {
  for (const change of [f=>{f.multiview.frontFile=new File(['new'],'new.png');},f=>{f.multiview.sideAngle=40;},
    f=>{f.multiview.active=false;},f=>{f.setProfile('profile-b');}]) {
    const posted=deferred(), reply=deferred();
    const f=fixture({apiOverride(url,options,submitted) { if(url==='/api/image-views'){posted.resolve(submitted);return reply.promise;} }});
    await tick(); const pending=f.tool.start(); const submitted=await posted.promise;
    change(f); f.tool.sync(); reply.resolve(submitted); await pending;
    assert.equal(f.applied.length,0); assert.deepEqual(f.files,f.original);
    assert.ok(f.calls.some(([url])=>url.endsWith('/operation1/cancel')));
    assert.equal(f.elements.get('viewsPreviewDialog').open,false);
  }
});

test('a manual replacement during downloads wins over all generated images', async () => {
  const downloading=deferred(), response=deferred();
  const f=fixture({fetchOverride:async()=>{downloading.resolve();return response.promise;}});
  await tick(); const pending=f.tool.start(); await downloading.promise;
  const manual=new File(['manual'],'manual.png',{type:'image/png'});
  f.replace('left',manual);f.tool.sync();
  response.resolve({ok:true,blob:async()=>new Blob([png.left],{type:'image/png'})}); await pending;
  assert.equal(f.files.left,manual); assert.equal(f.files.back,f.original.back); assert.equal(f.applied.length,0);
});

test('invalid source, angle, role set, URL or output hash cannot become selectable', async () => {
  const alterations=[value=>({...value,source_token:'wrong'}),value=>({...value,side_angle:40}),
    value=>({...value,views:value.views.slice(0,2)}),
    value=>({...value,views:value.views.map((view,i)=>i?view:{...view,image_url:'https://elsewhere.test/image'})}),
    value=>({...value,views:value.views.map((view,i)=>i?view:{...view,output_sha256:'0'.repeat(64)})})];
  for(const alter of alterations){
    const f=fixture({apiOverride(url,options,submitted){
      if(url==='/api/image-views/operation1')return alter({...submitted,state:'done',views:roles.map(role=>({role,
        azimuth:{left:90,back:180,right:-90}[role],image_url:`/api/image-views/operation1/image/${role}?source_sha256=${submitted.source_sha256}`,
        output_sha256:hash(png[role]),width:768,height:768}))});
    }});
    await tick();await f.tool.start(); assert.equal(f.applied.length,0);assert.deepEqual(f.files,f.original);
    assert.equal(f.elements.get('viewsPreviewDialog').open,false);assert.equal(f.elements.get('viewsGenerationStatus').dataset.error,'true');
  }
});

test('cancel and page departure discard late results and release busy state', async () => {
  for(const leave of [false,true]){
    const polling=deferred(), response=deferred();let submission;
    const requests=[];
    const f=fixture({apiOverride(url,options,submitted){if(url==='/api/image-views/operation1'){submission=submitted;polling.resolve();return response.promise;}},
      fetchOverride:async(url,options)=>{requests.push([url,options]);return {ok:true};}});
    await tick();const pending=f.tool.start();await polling.promise;
    if(leave)f.windowEvents.pagehide();else await f.tool.cancel();
    response.resolve({...submission,state:'done',views:[]});await pending;
    assert.equal(f.tool.busy,false);assert.deepEqual(f.files,f.original);assert.equal(f.applied.length,0);
    if(leave)assert.equal(requests[0][1].keepalive,true);
  }
});

test('single-image profiles and unavailable components cannot submit view generation', async () => {
  for(const ready of [false,true]){
    const f=fixture({ready});if(ready)f.multiview.active=false;
    await tick();await f.tool.start();assert.ok(!f.calls.some(([url])=>url==='/api/image-views'));
  }
});
