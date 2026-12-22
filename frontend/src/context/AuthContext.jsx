import React, { createContext, useContext, useState, useEffect } from 'react';
import api from '../api/client';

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

  const fetchSession = async () => {
    setSessionUnavailable(false);
    const token = localStorage.getItem('access_token');
    if (!token) {
      setIsLoading(false);
      return;
    }

    setIsLoading(true);
    const options = { timeout: SESSION_TIMEOUT };
    try {
      const res = await api.get('/auth/me/', { ...options, params: { include: 'session' } });
      const data = res.data?.data;
      if (!data) throw new Error('Invalid session response');
      const userData = data.user || data;
      let bizList = data.businesses;
      let activeBiz = bizList?.find((item) => item.id === data.active_business_id);
      let grants = data;

      // Older API deployments return the profile for this request.
      if (!bizList) {
        const bizRes = await api.get('/auth/me/businesses/', options);
        bizList = bizRes.data.data || [];
        const savedBizId = localStorage.getItem('active_business_id');
        activeBiz = bizList.find((item) => item.id === savedBizId) || bizList[0];
        if (activeBiz) {
          localStorage.setItem('active_business_id', activeBiz.id);
          const permRes = await api.get('/auth/me/permissions/', options);
          grants = permRes.data.data;
        }
      }

      const confirmed = sessionStorage.getItem('business_confirmed') === 'true';
      if (activeBiz) {
        localStorage.setItem('active_business_id', activeBiz.id);
      } else {
        localStorage.removeItem('active_business_id');
      }

      setUser(userData);
      setBusinesses(bizList);
      setBusiness(activeBiz || null);
      setNeedsBusinessSelection(bizList.length > 1 && !confirmed && !userData.is_superuser);
      setRoles(activeBiz ? grants.roles || [] : []);
      setPermissions(activeBiz ? grants.permissions || [] : []);
      setAssignedBranch(activeBiz ? grants.assigned_branch || null : null);
    } catch (err) {
      console.error('Session load failed', err);
      if (err.response?.status === 401) {
        logout();
      } else {
        setSessionUnavailable(true);
      }
    } finally {
      setIsLoading(false);
    }
  };

  useEffect(() => {
    fetchSession();
  }, []);

  const login = async (emailOrPayload, passwordArg, businessId = null) => {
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

    const res = await api.post('/auth/login/', payloadData, { timeout: SESSION_TIMEOUT });
    const payload = res.data?.data || res.data;
    const access = payload?.access;
    const refresh = payload?.refresh;
    if (access) localStorage.setItem('access_token', access);
    if (refresh) localStorage.setItem('refresh_token', refresh);
    if (payload?.active_business_id) {
      localStorage.setItem('active_business_id', payload.active_business_id);
      sessionStorage.setItem('business_confirmed', 'true');
    }
    await fetchSession();
  };

  const register = async (registerData) => {
    const res = await api.post('/auth/register/', registerData);
    const payload = res.data?.data || res.data;
    const tokens = payload?.tokens || payload;
    if (tokens?.access) {
      localStorage.setItem('access_token', tokens.access);
      localStorage.setItem('refresh_token', tokens.refresh);
      await fetchSession();
    }
  };

  const logout = () => {
    localStorage.removeItem('access_token');
    localStorage.removeItem('refresh_token');
    localStorage.removeItem('active_business_id');
    sessionStorage.removeItem('business_confirmed');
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
    const res = await api.post('/auth/me/switch-business/', { business_id: businessId });
    localStorage.setItem('active_business_id', businessId);
    sessionStorage.setItem('business_confirmed', 'true');
    setNeedsBusinessSelection(false);
    setRoles(res.data.data.roles || []);
    setPermissions(res.data.data.permissions || []);
    setAssignedBranch(null);
    setBusiness(found);
  };

  const switchBusiness = async (businessId) => {
    await selectBusiness(businessId);
    window.location.reload();
  };

  const canCreateCompany = !!user?.is_superuser || roles.includes('BUSINESS_OWNER');

  const createBusiness = async (businessData) => {
    if (!canCreateCompany) throw new Error('Only company owners and platform superadmins can create companies.');
    const res = await api.post('/businesses/', businessData);
    const created = res.data?.data || res.data;
    if (!created?.id) throw new Error('Could not verify creation. Refresh your company list before trying again.');
    localStorage.setItem('active_business_id', created.id);
    sessionStorage.setItem('business_confirmed', 'true');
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
        register,
        logout,
        selectBusiness,
        switchBusiness,
        createBusiness,
        canCreateCompany,
        hasPermission,
        hasRole,
      }}
    >
      {children}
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

