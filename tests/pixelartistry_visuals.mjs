import assert from 'node:assert/strict';
import test from 'node:test';
import {sheetCrops} from '../web/turnaround-sheet.js';
import {generationVisuals} from '../web/workflow-visuals.js';
import {hasGenerationGraph, runningNode} from '../web/workflow-run.js';

test('four-view crops follow the selected horizontal layout', () => {
  const example = sheetCrops(4096, 1088, 'pixelartistry');
  assert.deepEqual(example.map(c => [c.left, c.right]), [[0,1024],[1179,1925],[1973,3122],[3225,3977]]);
  const equal = sheetCrops(1025, 256);
  assert.equal(equal[0].left, 0);
  assert.equal(equal.at(-1).right, 1025);
  for (let i=1;i<equal.length;i++) assert.equal(equal[i-1].right, equal[i].left);
  assert.throws(() => sheetCrops(256, 1024));
});

test('Direct3D results attach actual inputs and previews to their operator', () => {
  const job = {id:'sample', state:'running', stage:'Direct3D · 407 · Direct3DRefineConnectedClean',
    settings:{workflow_id:'direct3d_max_detail', direct3d_inputs:{front:'workflow-input.webp',clay:'workflow-clay.png'},
      direct3d_nodes:{inputs:{front:'1',clay:'439'}, previews:['407'],output:'388'}},
    workflow_previews:[{stage:'407',file:'workflow-refined-surface.png',label:'Refined surface'},
      {stage:'999',file:'workflow-fake.png'}]};
  assert.equal(hasGenerationGraph(job), true);
  assert.equal(runningNode(job), '407');
  const media = generationVisuals(job);
  assert.match(media['439'].groups[0].images[0].url, /workflow-clay\.png$/);
  assert.equal(media['407'].groups[0].images[0].label, 'Refined surface');
  assert.equal(media['999'], undefined);
  assert.equal(media['388'], undefined);
  assert.equal(generationVisuals({...job,state:'done'})['388'].openModel, true);
});
