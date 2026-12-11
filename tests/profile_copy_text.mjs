import assert from 'node:assert/strict';
import {test} from 'node:test';
import {displayProfileText} from '../web/profile-copy.js';

test('presentation removes repeated author decoration and keeps the useful wording', () => {
  for (const [source, expected] of [
    ['PixelArtistry · 1 Watertight High-Poly', '1 Watertight High-Poly'],
    ['PixelArtistry - Settings (low-poly)', 'Settings (low-poly)'],
    ["The PixelArtistry installer checks files.", 'The installer checks files.'],
    ['Reconstruct one isolated character part with PixelArtistry workflow 08, baked normals and UltraTex materials.',
      'Reconstruct one isolated character part with baked normals and UltraTex materials.'],
    ['### PixelArtistry · Start here', '### Start here'],
    ['By PixelArtistry', ''],
    ['PixelArtistry_Hi3D_01', 'Hi3D_01'],
  ]) assert.equal(displayProfileText(source), expected);
  assert.equal(displayProfileText(undefined), '');
});

test('original URLs, unrelated engine names and numeric content are preserved', () => {
  const text = 'PixelArtistry · Source https://github.com/pixelartistry/ComfyUI/workflow.json\nTRELLIS.2, Pixal3D, WTiVo, UltraTex · seed 18446744073709551615';
  assert.equal(displayProfileText(text), 'Source https://github.com/pixelartistry/ComfyUI/workflow.json\nTRELLIS.2, Pixal3D, WTiVo, UltraTex · seed 18446744073709551615');
});
