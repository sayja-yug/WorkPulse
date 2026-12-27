import test from 'node:test';
import assert from 'node:assert/strict';
import { createLookupCache } from './lookupCache.js';

test('coalesces requests, isolates results, expires and clears after writes', async () => {
  let calls = 0, time = 0;
  const cache = createLookupCache(async () => [{ id: ++calls }], () => 'a', () => time);
  const read = () => cache.read('/branches/');
  const [a,b] = await Promise.all([read(), read()]);
  a[0].id = 10;
  assert.equal(b[0].id, 1);
  assert.equal((await read())[0].id, 1);
  time = 30000;
  assert.equal((await read())[0].id, 2);
  cache.clear();
  assert.equal((await read())[0].id, 3);
  await assert.rejects(cache.read('/payroll/payslips/'));
});

test('isolates sessions and retries failures', async () => {
  let scope = 'a', calls = 0;
  const cache = createLookupCache(async () => {
    if (++calls === 1) throw Error('offline');
    return scope;
  }, () => scope);
  const read = () => cache.read('/shifts/');
  await assert.rejects(read());
  assert.equal(await read(), 'a');
  const pending = read();
  scope = 'b';
  await assert.rejects(pending);
  assert.equal(await read(), 'b');
  assert.equal(calls, 3);
});
