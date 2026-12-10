import assert from 'node:assert/strict';
import {test} from 'node:test';
import {createGoals, recommendCreateGoal} from '../web/create-guide.js';

const profile = (id, fields = {}) => ({id, name: id, builtin: true,
  settings: {texture_method: 'trellis'}, workflow: {available: true}, ...fields});

test('multi-view recommendations use the required input roles and the preferred installed profile', () => {
  const pixal = profile('game_asset_pixal3d_multiview', {settings: {multiview_only: true}});
  const turnaround = profile('high_detail_pixal3d_turnaround', {workflow: {available: true, multiview_only: true}});
  const four = profile('direct3d_multiview', {workflow: {available: true, direct3d_inputs: ['front', 'left', 'back', 'right']}});
  const pair = profile('direct3d_max_detail', {workflow: {available: true, direct3d_inputs: ['front', 'clay']}});
  const missing = profile('high_detail_pixal3d_multiview', {settings: {multiview_only: true}, workflow: {available: false}});
  const catalogue = [pair, missing, pixal, four, turnaround];
  const result = recommendCreateGoal('multiview', catalogue, four.id);
  assert.deepEqual(result.choices, [pixal, four, turnaround]);
  assert.equal(result.profile, four);
  assert.equal(recommendCreateGoal('multiview', catalogue, missing.id).profile, pixal);
});

test('goals recommend existing built-ins and import reuses the model route', () => {
  const game = profile('hi3d_comfy_lowpoly_1024');
  const direct = profile('direct3d_low_poly');
  const part = profile('game_asset_character_part');
  const multi = profile('game_asset_pixal3d_multiview');
  const detail = profile('high_detail_native');
  const catalogue = [multi, part, direct, detail, game];
  assert.equal(recommendCreateGoal('game', catalogue).profile, game);
  assert.deepEqual(recommendCreateGoal('game', catalogue).choices, [game, direct, multi, part]);
  assert.equal(recommendCreateGoal('character', catalogue).profile, multi);
  assert.equal(recommendCreateGoal('character', catalogue, part.id).profile, part);
  assert.equal(recommendCreateGoal('detail', catalogue).profile, detail);
  assert.equal(recommendCreateGoal('improve', []).action, 'import');
  assert.equal(recommendCreateGoal('unknown', catalogue), null);
  assert.match(createGoals.find(goal => goal.id === 'character').help, /separate steps/);
});

test('missing components keep their real reason and retired or personal recipes are excluded', () => {
  const catalogue = [profile('game_d'), profile('game_asset_native'),
    profile('user_game', {builtin: false, settings: {preset: 'game_asset_pixal3d_multiview'}}),
    profile('game_asset_pixal3d_multiview', {workflow: {available: false, reason: 'Pixal3D weights are missing.'}})];
  const result = recommendCreateGoal('game', catalogue);
  assert.equal(result.profile.id, 'game_asset_pixal3d_multiview');
  assert.equal(result.available, false);
  assert.equal(result.reason, 'Pixal3D weights are missing.');
  assert.equal(recommendCreateGoal('detail', catalogue).profile, null);
  assert.equal(recommendCreateGoal('game', [profile('direct3d_low_poly', {retired: true})]).profile, null);
  assert.equal(recommendCreateGoal('game', [profile('direct3d_low_poly', {builtin: false})]).profile, null);
});

test('unknown readiness is not presented as available or as a confirmed installation failure', () => {
  const result = recommendCreateGoal('detail', [profile('high_detail_native', {workflow: {}})]);
  assert.equal(result.available, undefined);
  assert.equal(result.reason, '');
});

test('native UltraTex information follows saved workflow and current catalogue defaults', () => {
  const native = profile('high_detail_native', {settings: {texture_method: 'trellis'}, workflow: {
    available: true, advanced: [{id: '25', fields: [{name: 'texture_method', default: 'ultratex'}]}]}});
  assert.equal(recommendCreateGoal('detail', [native]).ultratex, true);
  const saved = {...native, settings: {workflow_options: {'25': {texture_method: 'trellis'}}}};
  assert.equal(recommendCreateGoal('detail', [saved]).ultratex, false);
  assert.equal(recommendCreateGoal('game', [profile('game_asset_character_part', {
    settings: {texture_method: 'ultratex'}})]).ultratex, true);
});

test('previewing any goal leaves catalogue, settings, seeds and startup metadata untouched', () => {
  const catalogue = [profile('direct3d_low_poly', {settings: {seed: 56}}), profile('high_detail_native')];
  const before = structuredClone(catalogue);
  for (const goal of createGoals) recommendCreateGoal(goal.id, catalogue);
  assert.deepEqual(catalogue, before);
});
