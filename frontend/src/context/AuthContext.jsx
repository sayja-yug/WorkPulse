import React, { createContext, useContext, useState, useEffect, useRef } from 'react';
import api, { signOut } from '../api/client';
import { saveLogin } from '../api/session';

const AuthContext = createContext(undefined);
const SESSION_TIMEOUT = 15000;

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [business, setBusiness] = useState(null);
  const [businesses, setBusinesses] = useState([]);
  const [roles, setRoles] = useState([]);
  const [permissions, setPermissions] = useState([]);
  const [assignedBranch, setAssignedBranch] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [sessionUnavailable, setSessionUnavailable] = useState(false);
  const [needsBusinessSelection, setNeedsBusinessSelection] = useState(false);

  const loadingSession = useRef(null);
  const switching = useRef(false);

  const applySession = data => {
    const userData = data.user;
    const bizList = data.businesses;
    const activeBiz = bizList.find(item => item.id === data.active_business_id);
    const confirmed = sessionStorage.getItem('business_confirmed') === activeBiz?.id;
    if (activeBiz) localStorage.setItem('active_business_id', activeBiz.id);
    else localStorage.removeItem('active_business_id');
    setUser(userData);
    setBusinesses(bizList);
    setBusiness(activeBiz || null);
    setNeedsBusinessSelection(bizList.length > 1 && !confirmed && !userData.is_superuser);
    setRoles(activeBiz ? data.roles || [] : []);
    setPermissions(activeBiz ? data.permissions || [] : []);
    setAssignedBranch(activeBiz ? data.assigned_branch || null : null);
  };

  const fetchSession = async () => {
    loadingSession.current?.abort();
    setSessionUnavailable(false);
    if (!localStorage.getItem('access_token')) {
      setIsLoading(false);
      return;
    }
    const controller = new AbortController();
    loadingSession.current = controller;
    setIsLoading(true);
    const options = { timeout: SESSION_TIMEOUT, signal: controller.signal };
    try {
      const res = await api.get('/auth/me/', { ...options, params: { include: 'session' } });
      let data = res.data?.data;
      if (!data) throw new Error('Invalid session response');
      if (!data.businesses) {
        // Compatibility with servers that only return the user profile.
        const bizRes = await api.get('/auth/me/businesses/', options);
        const businesses = bizRes.data.data || [];
        const saved = localStorage.getItem('active_business_id');
        const active = businesses.find(item => item.id === saved) || businesses[0];
        let grants = {};
        if (active && !controller.signal.aborted) {
          localStorage.setItem('active_business_id', active.id);
          const permRes = await api.get('/auth/me/permissions/', options);
          grants = permRes.data.data;
        }
        data = { ...grants, user: data.user || data, businesses, active_business_id: active?.id };
      }
      if (!controller.signal.aborted) applySession(data);
    } catch (err) {
      if (controller.signal.aborted) return;
      if (err.response?.status === 401) logout();
      else setSessionUnavailable(true);
    } finally {
      if (!controller.signal.aborted) setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchSession();
    return () => loadingSession.current?.abort();
  }, []);

  const login = async (emailOrPayload, passwordArg, businessId = null) => {
    /** @type {{email: string, password: string, business_id?: string}} */
    let payloadData;
    if (typeof emailOrPayload === 'object' && emailOrPayload !== null) {
      payloadData = {
        email: emailOrPayload.email,
        password: emailOrPayload.password,
      };
      const bId = emailOrPayload.business_id || emailOrPayload.businessId;
      if (bId && bId !== 'AUTO') {
        payloadData.business_id = bId;
      }
    } else {
      payloadData = { email: emailOrPayload, password: passwordArg };
      if (businessId && businessId !== 'AUTO') {
        payloadData.business_id = businessId;
      }
    }

    const res = await api.post('/auth/login/', payloadData, {
      params: { include: 'session' }, timeout: SESSION_TIMEOUT,
    });
    const payload = res.data?.data || res.data;
    loadingSession.current?.abort();
    saveLogin(localStorage, payload, crypto.randomUUID());
    api.clearLookups();
    sessionStorage.removeItem('business_confirmed');
    if (payload.active_business_id && payloadData.business_id) {
      sessionStorage.setItem('business_confirmed', payload.active_business_id);
    }
    if (payload.user && Array.isArray(payload.businesses)) {
      applySession(payload);
      setSessionUnavailable(false);
      setIsLoading(false);
    } else {
      await fetchSession();
    }
  };

  const logout = () => {
    loadingSession.current?.abort();
    signOut();
    setIsLoading(false);
    setUser(null);
    setBusiness(null);
    setBusinesses([]);
    setRoles([]);
    setPermissions([]);
    setAssignedBranch(null);
    setNeedsBusinessSelection(false);
    setSessionUnavailable(false);
  };

  const selectBusiness = async (businessId) => {
    const found = businesses.find((item) => item.id === businessId);
    if (!found) throw new Error('Company is unavailable.');
    if (switching.current) throw new Error('A company switch is already in progress.');
    switching.current = true;
    try {
      const res = await api.post('/auth/me/switch-business/', { business_id: businessId }, { timeout: SESSION_TIMEOUT });
      const data = res.data.data;
      if (data?.business_id !== businessId) throw new Error('Could not verify the selected company.');
      loadingSession.current?.abort();
      localStorage.setItem('active_business_id', businessId);
      sessionStorage.setItem('business_confirmed', businessId);
      if (!data.user) return await fetchSession();
      applySession({ ...data, businesses, active_business_id: businessId });
    } finally {
      switching.current = false;
    }
  };

  const switchBusiness = async businessId => {
    if (businessId === business?.id || switching.current) return;
    try {
      await selectBusiness(businessId);
    } catch {
      window.alert('Could not switch companies. Check your access and try again.');
    }
  };

  const canCreateCompany = !!user?.is_superuser || roles.includes('BUSINESS_OWNER');

  const createBusiness = async (businessData) => {
    if (!canCreateCompany) throw new Error('Only company owners and platform superadmins can create companies.');
    const res = await api.post('/businesses/', businessData);
    const created = res.data?.data || res.data;
    if (!created?.id) throw new Error('Could not verify creation. Refresh your company list before trying again.');
    localStorage.setItem('active_business_id', created.id);
    sessionStorage.setItem('business_confirmed', created.id);
    // Load the new membership and grants before offering role creation.
    window.location.replace('/roles?setup=' + encodeURIComponent(created.id));
    return created;
  };

  const activeRole = roles.length > 0 ? roles[0] : (user?.is_superuser ? 'SUPER_ADMIN' : 'EMPLOYEE');

  const hasPermission = (perm) => {
    if (user?.is_superuser) return true;
    if (Array.isArray(perm)) {
      return perm.some((p) => permissions.includes(p));
    }
    return permissions.includes(perm);
  };

  const hasRole = (role) => {
    if (user?.is_superuser) return true;
    const currentRoles = roles;
    if (Array.isArray(role)) {
      return role.some((r) => currentRoles.includes(r));
    }
    return currentRoles.includes(role);
  };

  return (
    <AuthContext.Provider
      value={{
        user,
        business,
        businesses,
        roles,
        permissions,
        assignedBranch,
        activeRole,
        isAuthenticated: !!user,
        isLoading,
        sessionUnavailable,
        retrySession: fetchSession,
        needsBusinessSelection,
        login,
        logout,
        selectBusiness,
        switchBusiness,
        createBusiness,
        canCreateCompany,
        hasPermission,
        hasRole,
      }}
    >
      <React.Fragment key={JSON.stringify([user?.id, business?.id])}>
        {children}
      </React.Fragment>
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
};

