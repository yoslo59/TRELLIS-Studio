import assert from 'node:assert/strict';
import {test} from 'node:test';
import {direct3dRoles, savedDirect3dReferences, writeDirect3dReferences} from '../web/direct3d-inputs.js';
import {requiresMultiview} from '../web/multiview-inputs.js';

test('Direct3D pair and four-view requests submit each original file under its role', async () => {
  for (const roles of [['front','clay'], ['front','left','back','right']]) {
    const workflow = {direct3d_inputs: roles};
    assert.deepEqual(direct3dRoles(workflow), roles);
    assert.equal(requiresMultiview({workflow}), roles.length === 4);
    const files = Object.fromEntries(roles.map(role => [role, new Blob([role], {type:'image/png'})]));
    const form = new FormData();
    assert.throws(() => writeDirect3dReferences(form, roles, role => role === 'front' && files.front));
    assert.deepEqual([...form.keys()], []);
    writeDirect3dReferences(form, roles, role => files[role]);
    assert.deepEqual([...form.keys()], roles.map(role => role === 'front' ? 'image' : role + '_image'));
    for (const role of roles) assert.equal(await form.get(role === 'front' ? 'image' : role + '_image').text(), role);
  }
  assert.equal(direct3dRoles({pixal3d_recipe:true}), null);
});

test('restoring a Direct3D job requires every original role, even for custom profiles', () => {
  const saved = {workflow_id:'direct3d_low_poly', profile:{id:'user_copy'},
    direct3d_inputs:{clay:'workflow-clay.webp',front:'workflow-input.jpg'}};
  assert.deepEqual(savedDirect3dReferences(saved), [
    {role:'front',file:'workflow-input.jpg'}, {role:'clay',file:'workflow-clay.webp'},
  ]);
  assert.deepEqual(savedDirect3dReferences({...saved,workflow_id:'direct3d_low_vram'}), savedDirect3dReferences(saved));
  const files = {front:'workflow-input.png',left:'workflow-left.png',back:'workflow-back.png',right:'workflow-right.png'};
  assert.equal(savedDirect3dReferences({workflow_id:'direct3d_multiview',direct3d_inputs:files}).length, 4);
  assert.throws(() => savedDirect3dReferences({...saved,workflow_id:'direct3d_multiview'}));
  assert.throws(() => savedDirect3dReferences({...saved,direct3d_inputs:{front:'workflow-clay.png',clay:'workflow-input.png'}}));
  assert.throws(() => savedDirect3dReferences({...saved,direct3d_inputs:{front:'a.png',clay:'../settings.json'}}));
  assert.equal(savedDirect3dReferences({workflow_id:'game_asset_native'}), null);
});
