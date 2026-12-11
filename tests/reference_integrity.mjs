import assert from 'node:assert/strict';
import {test} from 'node:test';
import {createHash, randomBytes} from 'node:crypto';
import {referenceDigest, referenceToken} from '../web/reference-integrity.js';

test('LAN fallback matches standard SHA-256 across empty, padding boundaries and large inputs', async () => {
  for (const data of [Buffer.alloc(0), Buffer.from('abc'), Buffer.from('Référence clay'),
    ...[55,56,63,64,65,127,128,1000000,1048577].map(size => randomBytes(size))]) {
    const expected = createHash('sha256').update(data).digest('hex');
    const before = Buffer.from(data);
    assert.equal(await referenceDigest(data, null), expected);
    assert.equal(await referenceDigest(data), expected);
    assert.deepEqual(data, before);
  }
});

test('source tokens work without randomUUID or subtle and reject a missing random generator', () => {
  const minimal = {getRandomValues(array) { return array.fill(15); }};
  assert.equal(referenceToken(minimal), '0f'.repeat(16));
  assert.match(referenceToken(), /^[a-f0-9]{32}$/);
  assert.throws(() => referenceToken(null), /current browser/);
});
