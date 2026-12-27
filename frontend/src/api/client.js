import axios from 'axios';
import { createLookupCache } from './lookupCache';

const getBaseUrl = () => {
  let url = (import.meta.env.VITE_API_BASE_URL || '/api/v1').trim();
  url = url.replace(/\/+$/, ''); // Remove trailing slash
  if (!url.endsWith('/api/v1') && !url.endsWith('/api')) {
    url = `${url}/api/v1`;
  }
  return url;
};

const api = axios.create({
  baseURL: getBaseUrl(),
  headers: {
    'Content-Type': 'application/json',
  },
});

const lookups = createLookupCache(
  path => api.get(path).then(response => response.data),
  () => JSON.stringify([localStorage.getItem('refresh_token') || localStorage.getItem('access_token'), localStorage.getItem('active_business_id')]),
);
api.lookup = path => lookups.read(path).then(data => ({ data }));
window.addEventListener('storage', () => lookups.clear());

api.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('access_token');
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }

    const businessId = localStorage.getItem('active_business_id');
    if (config.businessId && config.businessId !== businessId) {
      return Promise.reject(new Error('Company changed. Refresh this page.'));
    }
    if (businessId) {
      config.headers['X-Business-ID'] = businessId;
    }

    return config;
  },
  (error) => Promise.reject(error)
);

api.interceptors.response.use(
  (response) => {
    if (response.config.method !== 'get') lookups.clear();
    // Standardize paginated DRF responses so both res.data.data and res.data.results work seamlessly
    if (response.data && response.data.results && !response.data.data) {
      response.data.data = response.data.results;
    }
    return response;
  },
  async (error) => {
    const originalRequest = error.config;
    if (error.response?.status === 401 && !originalRequest?._retry) {
      originalRequest._retry = true;
      const refresh = localStorage.getItem('refresh_token');
      if (refresh) {
        try {
          const res = await axios.post(`${getBaseUrl()}/auth/token/refresh/`, { refresh }, { timeout: 15000 });
          const newAccess = res.data.access;
          localStorage.setItem('access_token', newAccess);
          originalRequest.headers.Authorization = `Bearer ${newAccess}`;
          return api(originalRequest);
        } catch (refreshError) {
          if (!refreshError.response || refreshError.response.status >= 500) {
            return Promise.reject(refreshError);
          }
          localStorage.removeItem('access_token');
          localStorage.removeItem('refresh_token');
          window.location.href = '/login';
        }
      }
    }
    return Promise.reject(error);
  }
);

export default api;
