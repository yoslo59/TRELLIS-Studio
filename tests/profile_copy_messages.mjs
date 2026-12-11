import assert from 'node:assert/strict';
import {test} from 'node:test';
import {workflowProfileNotice} from '../web/profiles.js';

const profile=(preset,workflow={},id=preset)=>({
  id,description:'Reconstruct the reference with baked normals and PBR materials.',
  settings:{preset,workflow_options:{'1':{seed:12345}}},
  workflow:{available:true,...workflow},
});

test('ready workflows and their saved copies keep their description out of the status paragraph',()=>{
  for(const preset of ['direct3d_max_detail','direct3d_low_poly','direct3d_low_vram',
    'game_asset_character_part','game_asset_pixal3d_multiview','high_detail_pixal3d_multiview']){
    for(const id of [preset,'user_saved_copy']){
      const value=profile(preset,{},id),before=structuredClone(value);
      assert.equal(workflowProfileNotice(value),'');
      assert.deepEqual(value,before);
    }
  }
});

test('unavailable workflows retain the actual component reason, without repeating the description',()=>{
  const value=profile('game_asset_character_part',{available:false,reason:'Install the required shape component.'});
  assert.equal(workflowProfileNotice(value),'Install the required shape component.');
  value.workflow.reason=value.description;
  assert.equal(workflowProfileNotice(value),'Required components are unavailable.');
  delete value.workflow.reason;
  assert.equal(workflowProfileNotice(value),'Required components are unavailable.');
  delete value.workflow.available;
  assert.equal(workflowProfileNotice(value),'Checking profile availability…');
});

test('qualification warnings remain distinct from the profile purpose and avoid a repeated qualifier',()=>{
  const value=profile('game_asset_pixal3d_multiview',{experimental:true,qualified:false,
    experimental_warning:'Review the texture seams before keeping the result.'});
  assert.equal(workflowProfileNotice(value),'Not qualified locally. Review the texture seams before keeping the result.');
  value.workflow.experimental_warning='Not qualified locally. Review the texture seams.';
  assert.equal(workflowProfileNotice(value),'Not qualified locally. Review the texture seams.');
  value.workflow.experimental_warning=value.description;
  assert.equal(workflowProfileNotice(value),'Not qualified locally.');
});

test('an unavailable experimental workflow retains both a distinct reason and its useful warning',()=>{
  const value=profile('direct3d_max_detail',{available:false,reason:'The model component is missing.',
    experimental:true,qualified:false,experimental_warning:'Inspect thin parts.'});
  assert.equal(workflowProfileNotice(value),'The model component is missing. Not qualified locally. Inspect thin parts.');
  assert.equal(workflowProfileNotice({description:'A regular preset.'}),'');
});
