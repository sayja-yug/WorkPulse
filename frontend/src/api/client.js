import axios from 'axios';
import { clearCredentials, installSession, sessionScope } from './session';
import { createLookupCache } from './lookupCache';

const getBaseUrl = () => {
  let url = (import.meta.env.VITE_API_BASE_URL || '/api/v1').trim();
  url = url.replace(/\/+$/, ''); // Remove trailing slash
  if (!url.endsWith('/api/v1') && !url.endsWith('/api')) {
    url = `${url}/api/v1`;
  }
  return url;
};

const client = axios.create({
  baseURL: getBaseUrl(),
  headers: {
    'Content-Type': 'application/json',
  },
});

const lookups = createLookupCache(
  path => client.get(path).then(response => response.data),
  () => sessionScope(localStorage),
);
const api = Object.assign(client, {
  lookup: path => lookups.read(path).then(data => ({ data })),
  clearLookups: lookups.clear,
});
window.addEventListener('storage', event => {
  if (event.key === 'workpulse_session' || event.key === 'active_business_id' || event.key === null) {
    lookups.clear();
    window.location.reload();
  }
});

installSession(client, {
  storage: localStorage,
  lock: work => navigator.locks ? navigator.locks.request('workpulse-session-refresh', work) : work(),
  rotate: async refresh => {
    const response = await axios.post(`${getBaseUrl()}/auth/token/refresh/`, { refresh }, { timeout: 15000 });
    return response.data;
  },
  expire: () => {
    clearCredentials(localStorage);
    sessionStorage.removeItem('business_confirmed');
    lookups.clear();
    window.location.replace('/login');
  },
});

// Clear local credentials immediately. Sign-out must also work offline.
export function signOut() {
  const refresh = localStorage.getItem('refresh_token');
  const access = localStorage.getItem('access_token');
  clearCredentials(localStorage);
  sessionStorage.removeItem('business_confirmed');
  lookups.clear();
  if (access && refresh) {
    axios.post(`${getBaseUrl()}/auth/logout/`, { refresh }, {
      headers: { Authorization: 'Bearer ' + access }, timeout: 5000,
    }).catch(() => {});
  }
}

api.interceptors.response.use(
  (response) => {
    if (response.config.method !== 'get') lookups.clear();
    // Standardize paginated DRF responses so both res.data.data and res.data.results work seamlessly
    if (response.data && response.data.results && !response.data.data) {
      response.data.data = response.data.results;
    }
    return response;
  },
);

export default api;
