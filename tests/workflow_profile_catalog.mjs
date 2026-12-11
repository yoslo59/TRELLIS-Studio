import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {test} from 'node:test';
import {standardWorkflowDefinition} from '../web/standard-workflow-graph.js';
import {hasGenerationGraph, runningNode} from '../web/workflow-run.js';
import {workflowTopology} from '../web/workflow-topology.js';
import {defaultCreateProfile, isSelectableCreateProfile, syncCreateProfileChoice,
  recordedProfileWorkflow, restoredNativePixalProfile} from '../web/profiles.js';

const highDetail = 'high_detail_native';
const gameAsset = 'game_asset_native';
const multiHighDetail = 'high_detail_pixal3d_multiview';
const custom = 'user_0123456789abcdef0123456789abcdef';

test('restored native Pixal3D profiles do not relabel saved Comfy jobs or copy their settings', () => {
  const ids=['high_detail_pixal3d_multiview','game_asset_pixal3d_multiview','high_detail_pixal3d_turnaround'];
  const profiles=ids.map((id,index)=>({id,settings:{preset:index===1?gameAsset:highDetail,multiview_only:true},
    workflow:{advanced:[{id:'44',fields:[]}],topology:{columns:[['44']],links:[]},multiview_only:true}}));
  for(const profile of profiles){
    const saved={workflow_id:profile.id,view_mode:'multi',workflow_options:{'7324':{fov:20}}};
    const original=structuredClone(saved);
    assert.equal(recordedProfileWorkflow(profiles,profile.id,saved),undefined);
    assert.equal(restoredNativePixalProfile(profiles,saved),profile);
    assert.deepEqual(saved,original);
    const native={workflow_id:profile.settings.preset,view_mode:'multi'};
    assert.ok(recordedProfileWorkflow(profiles,profile.id,native)?.advanced);
    assert.equal(restoredNativePixalProfile(profiles,native),undefined);
  }
  const direct={id:'direct3d_multiview',settings:{preset:'direct3d_multiview'},workflow:{advanced:[{id:'430'}]}};
  assert.equal(recordedProfileWorkflow([direct],direct.id,{workflow_id:direct.id,view_mode:'multi'}),direct.workflow);
  assert.equal(restoredNativePixalProfile([direct],{workflow_id:direct.id}),undefined);
  assert.equal(recordedProfileWorkflow([],gameAsset,{workflow_id:gameAsset,view_mode:'multi'}).advanced
    .some(stage=>stage.id==='316'),true);
});

function nativeRecipe(profile, workflow, settings = {}) {
  return {preset: workflow, workflow_id: workflow, profile: {id: profile}, engine: 'studio_workflow', ...settings};
}

async function graphFor(settings) {
  if (!settings.workflow_id) {
    const {stages, topology} = standardWorkflowDefinition(settings.preset, []);
    return workflowTopology(stages, topology);
  }
  const file = new URL(`../native_workflows/${settings.workflow_id}.json`, import.meta.url);
  const definition = JSON.parse(await readFile(file, 'utf8'));
  if(settings.pixal3d_recipe) definition.stages.find(stage => stage.id === '44').pixal3d_recipe = settings.pixal3d_recipe;
  return workflowTopology(definition.stages, definition.topology);
}

async function assertTracked(settings, reports) {
  const graph = await graphFor(settings);
  for (const [stage, progress, node] of reports) {
    const job = {state: 'running', settings, stage, progress};
    assert.ok(hasGenerationGraph(job), settings.profile?.id || settings.preset);
    assert.equal(runningNode(job), node, stage);
    assert.ok(graph.columns.some(column => column.includes(node)), node);
  }
}

test('all standard generation presets and saved copies can be followed', async () => {
  for (const preset of ['game_d', 'high_detail', 'figure_master', 'humanoid_experimental',
    'dense_master', 'fast', 'balanced', 'detail']) {
    await assertTracked({preset}, [
      ['Preparing image', 3, 'reference'], ['Loading model weights', 8, 'weights'],
      ['Building volume', 20, 'structure'], ['Generating geometry', 40, 'shape'],
      ['Unwrapping the surface and baking native materials', 87, 'uv'], ['Finalizing model', 99, 'export'],
    ]);
  }
  await assertTracked({preset: 'dense_master', profile: {id: 'detail_study'}}, [
    ['Refining the decoded surface with Hi3D 1024', 84, 'finish'],
  ]);
  await assertTracked({preset: 'high_detail', profile: {id: custom}, parent_id: 'prior-model'}, [
    ['Generating geometry', 40, 'shape'],
  ]);
  for (const [preset, view_mode] of [['character_pixal', 'multi'], ['high_detail', 'single'], ['high_detail', 'multi']]) {
    await assertTracked({preset, engine: 'pixal3d', view_mode, profile: {id: view_mode === 'single' ? custom : preset}}, [
      ['Encoding Pixal3D reference views', 12, 'reference'],
      ['Reconstructing Pixal3D geometry', 44, 'pixal3d'], ['Generating Pixal3D materials', 66, 'texture'],
    ]);
  }
});

test('native built-in, multiview alias and saved copies use the recorded workflow', async () => {
  await assertTracked(nativeRecipe(highDetail, highDetail, {geometry_backend: 'trellis2_gguf'}), [
    ['Loading TRELLIS.2 GGUF model weights', 13, '44'],
    ['Generating dense TRELLIS.2 geometry', 18, '17'],
  ]);
  await assertTracked(nativeRecipe(custom, highDetail, {workflow_options: {'44': {geometry_backend: 'pixal3d'}}}), [
    ['Removing the reference background with BiRefNet', 12, 'reference'],
    ['Sampling the first shape latent (4/20)', 30, 'pixal'],
    ['Refining the TRELLIS.2 mesh', 56, '20'],
  ]);
  for (const id of [multiHighDetail, custom]) {
    await assertTracked(nativeRecipe(id, highDetail, {view_mode: 'multi', geometry_backend: 'pixal3d'}), [
      ['Building Pixal3D volume', 17, 'pixal'],
      ['Unwrapping the mesh for UltraTex · Computing charts (45/100)', 90, '25'],
    ]);
  }
  for (const [id, options, loader] of [[gameAsset, {value: false}, '319'], [custom, {value: true}, '40']]) {
    await assertTracked(nativeRecipe(id, gameAsset, {workflow_options: {'316': options}}), [
      ['Loading native structure_model weights', 23, loader],
      ['Sampling the first shape latent (4/20)', 30, '18'],
      ['Baking the 2048px UltraTex albedo and material maps', 84, '377'],
    ]);
  }
});

test('four-view turnaround follows its calibrated geometry stages and native finishing', async () => {
  const settings = nativeRecipe('high_detail_pixal3d_turnaround', highDetail, {view_mode:'multi',
    pixal3d_recipe:'turnaround_1536_v1', geometry_backend:'pixal3d', texture_method:'ultratex'});
  const graph = await graphFor(settings);
  assert.ok(!graph.nodes.has('17'));
  assert.match(graph.nodes.get('turn-cameras').title,/4 views.*90°.*20°/);
  assert.match(graph.nodes.get('turn-low').title,/512.*20/);
  assert.match(graph.nodes.get('turn-high').title,/1536.*12/);
  assert.ok(graph.links.some(([from,to])=>from==='turn-high' && to==='pixal'));
  assert.ok(graph.links.some(([from,to])=>from==='pixal' && to==='41'));
  await assertTracked(settings, [
    ['Encoding Pixal3D reference views', 11, 'turn-cameras'], ['Loading Pixal3D model',15,'turn-checkpoint'],
    ['Sampling Pixal3D turnaround structure',17,'turn-structure'], ['Sampling Pixal3D turnaround shape at 512',22,'turn-low'],
    ['Upsampling Pixal3D turnaround shape to 1536',26,'turn-upsample'], ['Sampling Pixal3D turnaround shape at 1536',28,'turn-high'],
    ['Decoding Pixal3D turnaround surface',35,'pixal'], ['Refining the TRELLIS.2 mesh',56,'20'],
    ['Baking the 4096px UltraTex albedo and material maps',95,'hd-ultratex'],
  ]);
});

test('queued and historical generations have graphs without a live highlight', () => {
  for (const settings of [{preset: 'game_d'}, nativeRecipe(multiHighDetail, highDetail, {view_mode: 'multi'})]) {
    for (const state of ['queued', 'done', 'error', 'cancelled']) {
      const job = {state, settings, stage: 'Finalizing model', progress: 99};
      assert.equal(hasGenerationGraph(job), true);
      assert.equal(runningNode(job), null);
    }
  }
});

test('Hi3D built-ins, saved copies and historical fixed recipes follow their actual operators', async () => {
  for (const workflow of ['hi3d_comfy_1024', 'hi3d_comfy_1536']) {
    for (const profile of [workflow, custom]) {
      await assertTracked(nativeRecipe(profile, workflow, {workflow_options: {}}), [
        ['Isolating the reference with BiRefNet', 8, '3'],
        ['Sampling the TRELLIS.2 shape at 1024', 28, '31'],
        ['Refining the surface with Hi3D 1024', 47, '46'],
        ['Unwrapping the complete Hi3D surface', 60, '337'],
        ['Generating UltraTex color views', 70, '358'],
        ['Baking the UltraTex atlas', 94, '377'],
        ['Writing the Studio GLB', 99, '386'],
      ]);
    }
  }
});

test('derived operations and unsupported workflows are outside generation tracking', () => {
  const settings = {preset: 'high_detail'};
  const sources = ['refinish', 'face_refinement', 'import', 'animation_copy', 'print'];
  const jobs = [
    ...sources.map(source_kind => ({settings: {...settings, source_kind}})),
    ...['animation', 'rig_refinement'].map(operation => ({settings, operation})),
    {settings: {preset: 'unknown'}},
    ...['game_asset_comfy', 'high_detail_comfy']
      .map(workflow => ({settings: nativeRecipe(workflow, workflow)})),
  ];
  for (const job of jobs) {
    const running = {...job, state: 'running', stage: 'Finalizing model', progress: 99};
    assert.equal(hasGenerationGraph(running), false);
    assert.equal(runningNode(running), null);
  }
});

test('Create picker shows the current server catalogue and eligible personal copies', () => {
  const visible = ['high_detail_native', 'hi3d_comfy_1024', 'hi3d_comfy_1536', 'hi3d_comfy_lowpoly_1024',
    'high_detail_pixal3d_multiview', 'game_asset_pixal3d_multiview', 'high_detail_pixal3d_turnaround',
    'game_asset_character_part', 'direct3d_max_detail', 'direct3d_multiview', 'direct3d_low_poly', 'direct3d_low_vram'];
  const copy = {id: custom, builtin: false, settings: {preset: 'direct3d_low_poly'}};
  const catalogue = visible.map(id => ({id, builtin: true}));
  catalogue.push(copy, {id: 'game_d', builtin: true, retired: true});
  assert.deepEqual(catalogue.filter(isSelectableCreateProfile).map(({id}) => id), [...visible, copy.id]);
});

test('a guided or restored hidden preset can be displayed but never selected from the menu', () => {
  const options = [{value: 'hi3d_comfy_1024', disabled: false, dataset: {}}];
  const choice = {
    options,
    value: '',
    querySelector: () => options.find(option => option.dataset.currentSettings),
    append(option) {
      options.push(option);
      option.remove = () => options.splice(options.indexOf(option), 1);
    },
  };
  const oldOption = globalThis.Option;
  globalThis.Option = class {
    constructor(label, value) { Object.assign(this, {label, value, disabled: false, dataset: {}}); }
  };
  try {
    syncCreateProfileChoice(choice, null);
    assert.equal(choice.value, '');
    assert.equal(options.at(-1).disabled, true);
    assert.equal(options.at(-1).label, 'Choose a profile');
    syncCreateProfileChoice(choice, {id: 'high_detail'});
    assert.equal(choice.value, 'high_detail');
    assert.equal(options.at(-1).disabled, true);
    assert.equal(options.at(-1).label, 'Current profile settings');
    syncCreateProfileChoice(choice, {id: 'game_asset_native'});
    assert.equal(choice.value, 'game_asset_native');
    assert.equal(options.length, 2);
    syncCreateProfileChoice(choice, {id: 'hi3d_comfy_1024'});
    assert.equal(choice.value, 'hi3d_comfy_1024');
    assert.equal(options.length, 1);
  } finally {
    if (oldOption === undefined) delete globalThis.Option;
    else globalThis.Option = oldOption;
  }
});

test('Create starts on the ready Hi3D 1024 preset, otherwise keeps the server fallback', () => {
  const native={id:'high_detail_native',builtin:true,workflow:{available:true}};
  const hi3d={id:'hi3d_comfy_1024',builtin:true,workflow:{available:true}};
  assert.equal(defaultCreateProfile([native,hi3d],native.id,'game_d'),hi3d.id);
  assert.equal(defaultCreateProfile([native,{...hi3d,workflow:{available:false}}],native.id,'game_d'),native.id);
  assert.equal(defaultCreateProfile([native],native.id,'game_d'),native.id);
});

test('a Workshop-only installation starts without a profile until a current workflow is ready', () => {
  const retired = {id: 'game_d', builtin: true, retired: true};
  const hi3d = {id: 'hi3d_comfy_1024', builtin: true, workflow: {available: false}};
  const direct = {id: 'direct3d_max_detail', builtin: true, workflow: {available: false}};
  assert.equal(defaultCreateProfile([retired, hi3d, direct], null, null), undefined);
  assert.equal(defaultCreateProfile([retired, hi3d, direct], 'high_detail', 'game_d'), undefined);
  assert.equal(isSelectableCreateProfile(hi3d), true);
  const ready = {...direct, workflow: {available: true}};
  assert.equal(defaultCreateProfile([retired, hi3d, ready], null, null), ready.id);
});
