import assert from 'node:assert/strict';
import test from 'node:test';
import axios from 'axios';
import { clearCredentials, installSession, saveLogin, sessionScope } from './session.js';

function credentials() {
  const items = new Map();
  const storage = {
    getItem: key => items.get(key) ?? null,
    removeItem: key => items.delete(key),
    setItem: (key, value) => items.set(key, value),
  };
  saveLogin(storage, { access: 'old', refresh: 'first', active_business_id: 'one' }, 'login1');
  return storage;
}

const expired = config => Promise.reject({ config, response: { status: 401 } });
const ok = config => ({ config, data: 'ok', status: 200 });
const tokens = { access: 'new', refresh: 'second' };

function setup(rotate, adapter, storage = credentials(), lock = undefined) {
  const requests = [];
  const client = axios.create({ adapter: async config => {
    requests.push([config.url, config.headers.Authorization, config.headers['X-Business-ID']]);
    if (adapter) return adapter(config);
    return config.headers.Authorization === 'Bearer new' ? ok(config) : expired(config);
  }});
  installSession(client, { rotate, storage, lock, expire: () => clearCredentials(storage) });
  return { client, storage, requests };
}

function deferred() {
  let resolve;
  const promise = new Promise(done => { resolve = done; });
  return { promise, resolve };
}

test('parallel unauthorized responses share rotation and store the replacement pair', async () => {
  let calls = 0;
  const { client, storage, requests } = setup(async token => {
    calls++;
    assert.equal(token, 'first');
    return tokens;
  });
  const before = sessionScope(storage);
  await Promise.all(Array.from({ length: 8 }, () => client.get('/employees/')));
  assert.equal(calls, 1);
  assert.equal(requests.length, 16);
  assert.ok(requests.every(r => r[2] === 'one'));
  assert.equal(storage.getItem('refresh_token'), 'second');
  assert.equal(storage.getItem('access_token'), 'new');
  assert.equal(sessionScope(storage), before);
});

test('a delayed unauthorized response uses the existing replacement without another rotation', async () => {
  const hold = deferred();
  let calls = 0;
  const { client } = setup(async () => { calls++; return tokens; }, async config => {
    if (config.headers.Authorization === 'Bearer new') return ok(config);
    if (config.url === '/slow/') await hold.promise;
    return expired(config);
  });
  const slow = client.get('/slow/');
  await client.get('/fast/');
  hold.resolve();
  await slow;
  assert.equal(calls, 1);
});

test('separate tabs share the browser lock and recheck credentials', async () => {
  const storage = credentials();
  let queue = Promise.resolve(), calls = 0;
  const lock = fn => (queue = queue.then(fn));
  const tab = () => setup(async () => { calls++; return tokens; }, null, storage, lock).client;
  await Promise.all([tab().get('/one/'), tab().get('/two/')]);
  assert.equal(calls, 1);
});

test('login errors never trigger an old session refresh and retries stop after one attempt', async () => {
  let calls = 0;
  const { client, requests } = setup(async () => { calls++; return tokens; }, expired);
  await assert.rejects(client.post('/auth/login/', {}));
  assert.deepEqual(requests[0], ['/auth/login/', undefined, undefined]);
  assert.equal(calls, 0);
  await assert.rejects(client.get('/protected/'));
  assert.equal(calls, 1);
  assert.equal(requests.length, 3);
});

test('logout or a new sign-in during rotation cannot restore the previous account', async () => {
  for (const replace of [false, true]) {
    const started = deferred(), hold = deferred();
    const { client, storage, requests } = setup(async () => {
      started.resolve();
      await hold.promise;
      return tokens;
    });
    const request = client.post('/save/');
    await started.promise;
    clearCredentials(storage);
    if (replace) saveLogin(storage, { access: 'other', refresh: 'other-refresh' }, 'login2');
    hold.resolve();
    await assert.rejects(request, /changed/);
    assert.equal(storage.getItem('access_token'), replace ? 'other' : null);
    assert.equal(requests.length, 1);
  }
});

test('a company change blocks stale results and prevents writes replaying in the new company', async () => {
  for (const success of [true, false]) {
    const started = deferred(), hold = deferred();
    const { client, storage, requests } = setup(() => assert.fail('unexpected refresh'), async config => {
      started.resolve();
      await hold.promise;
      return success ? ok(config) : expired(config);
    });
    const request = client.patch('/change/');
    await started.promise;
    storage.setItem('active_business_id', 'two');
    hold.resolve();
    await assert.rejects(request, /changed/);
    await assert.rejects(client.get('/old/', { businessId: 'one' }), /changed/);
    assert.equal(requests.length, 1);
  }
});

test('temporary failures preserve the session and revoked credentials sign out', async () => {
  for (const status of [429, 503, 401]) {
    let calls = 0;
    const { client, storage } = setup(async () => {
      if (++calls === 1) throw { response: { status } };
      return tokens;
    });
    await assert.rejects(client.get('/load/'));
    assert.equal(storage.getItem('refresh_token'), status === 401 ? null : 'first');
    if (status !== 401) await client.get('/load/');
  }
});
