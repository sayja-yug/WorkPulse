// A session ID survives token rotation, but changes on every new sign-in.
export function sessionScope(storage) {
  return JSON.stringify([
    storage.getItem('workpulse_session') || (storage.getItem('access_token') ? 'legacy' : null),
    storage.getItem('active_business_id'),
  ]);
}

export function clearCredentials(storage) {
  for (const key of ['access_token', 'refresh_token', 'active_business_id', 'workpulse_session']) {
    storage.removeItem(key);
  }
}

export function saveLogin(storage, payload, sessionId) {
  if (!payload?.access || !payload?.refresh) throw new Error('Incomplete login response.');
  storage.setItem('access_token', payload.access);
  storage.setItem('refresh_token', payload.refresh);
  if (payload.active_business_id) storage.setItem('active_business_id', payload.active_business_id);
  else storage.removeItem('active_business_id');
  storage.setItem('workpulse_session', sessionId);
}

const unlocked = work => work();

export function installSession(client, { storage, rotate, expire, lock = unlocked }) {
  let pending;
  const scope = () => sessionScope(storage);
  const access = () => storage.getItem('access_token');
  const refresh = () => storage.getItem('refresh_token');
  const changed = () => new Error('Session or company changed. Please retry.');
  const checkScope = config => {
    if (config.sessionScope !== scope()) throw changed();
  };

  client.interceptors.request.use(config => {
    if (config.url === '/auth/login/' || config.url === '/businesses/public-list/') return config;
    const company = storage.getItem('active_business_id');
    if (config.businessId && config.businessId !== company) throw changed();
    if (config.sessionScope) checkScope(config);
    config.sessionScope = scope();
    if (access()) config.headers.Authorization = 'Bearer ' + access();
    if (company) config.headers['X-Business-ID'] = company;
    return config;
  });

  async function refreshOnce(config) {
    const token = refresh();
    const session = storage.getItem('workpulse_session');
    const unchanged = () => session === storage.getItem('workpulse_session') && token === refresh();
    // Other tabs can finish rotation while we wait for the browser lock.
    checkScope(config);
    if (config.headers.Authorization !== 'Bearer ' + access()) return;
    if (!token) {
      expire();
      throw changed();
    }
    try {
      const tokens = await rotate(token);
      if (!unchanged()) throw changed();
      if (!tokens?.access || !tokens?.refresh) throw new Error('Incomplete token refresh response.');
      storage.setItem('refresh_token', tokens.refresh);
      storage.setItem('access_token', tokens.access);
    } catch (error) {
      if (unchanged() && [400, 401, 403].includes(error.response?.status)) expire();
      throw error;
    }
  }

  client.interceptors.response.use(response => {
    if (response.config.sessionScope) checkScope(response.config);
    return response;
  }, async error => {
    const config = error.config;
    if (!config?.sessionScope || config.signal?.aborted) throw error;
    checkScope(config);
    if (error.response?.status !== 401 || !config.headers.Authorization || config._retry) throw error;
    config._retry = true;
    if (config.headers.Authorization === 'Bearer ' + access()) {
      if (!pending || pending.scope !== config.sessionScope) {
        const job = { scope: config.sessionScope, promise: lock(() => refreshOnce(config)) };
        pending = job;
        job.promise.finally(() => { if (pending === job) pending = null; }).catch(() => {});
      }
      await pending.promise;
    }
    checkScope(config);
    if (config.signal?.aborted) throw error;
    return client(config);
  });
}
