import React, { lazy, Suspense } from 'react';
import { BrowserRouter, Routes, Route, Navigate, Link, useLocation } from 'react-router-dom';
import { ThemeProvider } from './context/ThemeContext';
import { AuthProvider, useAuth } from './context/AuthContext';
import { NotificationProvider } from './context/NotificationContext';
import { DashboardLayout } from './components/layout/DashboardLayout';
import { PlatformLayout } from './components/layout/PlatformLayout';
import { Login } from './pages/Login';
import { ShieldAlert, ArrowLeft } from 'lucide-react';
import { canOpenPage } from './utils/access';
import { Loader } from './components/ui/Loader';

const BusinessSelection = lazy(() => import('./pages/BusinessSelection').then((page) => ({ default: page.BusinessSelection })));
const Dashboard = lazy(() => import('./pages/Dashboard').then((page) => ({ default: page.Dashboard })));
const PlatformDashboard = lazy(() => import('./pages/PlatformDashboard').then((page) => ({ default: page.PlatformDashboard })));
const Employees = lazy(() => import('./pages/Employees').then((page) => ({ default: page.Employees })));
const EmployeeProfile = lazy(() => import('./pages/EmployeeProfile').then((page) => ({ default: page.EmployeeProfile })));
const Attendance = lazy(() => import('./pages/Attendance').then((page) => ({ default: page.Attendance })));
const Shifts = lazy(() => import('./pages/Shifts').then((page) => ({ default: page.Shifts })));
const Leaves = lazy(() => import('./pages/Leaves').then((page) => ({ default: page.Leaves })));
const Payroll = lazy(() => import('./pages/Payroll').then((page) => ({ default: page.Payroll })));
const Advances = lazy(() => import('./pages/Advances').then((page) => ({ default: page.Advances })));
const Expenses = lazy(() => import('./pages/Expenses').then((page) => ({ default: page.Expenses })));
const Cashbook = lazy(() => import('./pages/Cashbook').then((page) => ({ default: page.Cashbook })));
const Organization = lazy(() => import('./pages/Organization').then((page) => ({ default: page.Organization })));
const FieldManagement = lazy(() => import('./pages/FieldManagement').then((page) => ({ default: page.FieldManagement })));
const Notifications = lazy(() => import('./pages/Notifications').then((page) => ({ default: page.Notifications })));
const CreateAccount = lazy(() => import('./pages/CreateAccount'));
const RolesPermissions = lazy(() => import('./pages/RolesPermissions').then((page) => ({ default: page.RolesPermissions })));
const Subscription = lazy(() => import('./pages/Subscription').then((page) => ({ default: page.Subscription })));
const Reports = lazy(() => import('./pages/Reports').then((page) => ({ default: page.Reports })));
const Settings = lazy(() => import('./pages/Settings').then((page) => ({ default: page.Settings })));
const TestingPanel = lazy(() => import('./pages/TestingPanel').then((page) => ({ default: page.TestingPanel })));

const ProtectedRoute = ({ children }) => {
  const { isAuthenticated, isLoading, sessionUnavailable, retrySession } = useAuth();

  if (isLoading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-900 text-white">
        <Loader message="Loading Polaris Technologies Session..." size="lg" />
      </div>
    );
  }

  if (sessionUnavailable) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center gap-4 bg-slate-900 p-6 text-center text-white">
        <p role="alert">Could not load your session. Please try again.</p>
        <button type="button" onClick={retrySession} className="rounded-md bg-white px-4 py-2 text-slate-900">
          Try again
        </button>
      </div>
    );
  }

  return isAuthenticated ? children : <Navigate to="/login" replace />;
};

const PortalLayoutSwitch = () => {
  const { activeRole, user, needsBusinessSelection } = useAuth();
  const isPlatformAdmin =
    user?.is_superuser ||
    ['SUPER_ADMIN', 'SUPPORT_ADMIN', 'BILLING_ADMIN'].includes(activeRole);

  if (isPlatformAdmin) {
    return <PlatformLayout />;
  }

  if (needsBusinessSelection) {
    return <Navigate to="/select-business" replace />;
  }

  return <DashboardLayout />;
};

const RoleIndexSwitch = () => {
  const { activeRole, user } = useAuth();
  const isPlatformAdmin =
    user?.is_superuser ||
    ['SUPER_ADMIN', 'SUPPORT_ADMIN', 'BILLING_ADMIN'].includes(activeRole);

  return isPlatformAdmin ? <PlatformDashboard view="overview" /> : <Dashboard />;
};

const RoleRoute = ({ children, moduleName }) => {
  const auth = useAuth();
  const { activeRole } = auth;
  const { pathname } = useLocation();
  const isAllowed = canOpenPage(pathname.replace(/\/$/, '') || '/', auth);

  if (!isAllowed) {
    return (
      <div className="min-h-[70vh] flex items-center justify-center p-6">
        <div className="max-w-md w-full bg-white rounded-2xl border border-zinc-200 shadow-xl p-8 text-center">
          <div className="w-14 h-14 bg-zinc-100 text-zinc-900 rounded-2xl flex items-center justify-center mx-auto mb-4 border border-zinc-200">
            <ShieldAlert className="w-7 h-7" />
          </div>
          <h3 className="text-lg font-bold text-zinc-950">You don't have access to this page</h3>
          <p className="text-xs text-zinc-600 mt-2 leading-relaxed">
            The <strong>{moduleName || 'requested'}</strong> section is only accessible to authorized accounts.
          </p>
          <div className="mt-4 p-3 bg-zinc-50 border border-zinc-200 rounded-lg text-xs text-zinc-600">
            Your current role: <span className="font-bold text-zinc-950">{activeRole}</span>
          </div>
          <div className="mt-6">
            <Link
              to="/"
              className="inline-flex items-center justify-center gap-2 w-full px-4 py-2.5 bg-zinc-900 hover:bg-black text-white rounded-lg text-xs font-bold transition-colors shadow-sm"
            >
              <ArrowLeft className="w-4 h-4" />
              <span>Return to Dashboard</span>
            </Link>
          </div>
        </div>
      </div>
    );
  }

  return children;
};

export const App = () => {
  return (
    <BrowserRouter>
      <ThemeProvider>
        <NotificationProvider>
          <AuthProvider>
          <Suspense fallback={<Loader message="Loading page…" />}>
          <Routes>
          <Route path="/login" element={<Login />} />
          <Route
            path="/select-business"
            element={
              <ProtectedRoute>
                <BusinessSelection />
              </ProtectedRoute>
            }
          />
          <Route
            path="/"
            element={
              <ProtectedRoute>
                <PortalLayoutSwitch />
              </ProtectedRoute>
            }
          >
            <Route index element={<RoleIndexSwitch />} />
            {/* Platform Admin Routes */}
            <Route
              path="platform/tenants"
              element={
                <RoleRoute moduleName="Tenant Governance">
                  <PlatformDashboard view="tenants" />
                </RoleRoute>
              }
            />
            <Route
              path="platform/billing"
              element={
                <RoleRoute moduleName="Platform Billing">
                  <PlatformDashboard view="billing" />
                </RoleRoute>
              }
            />
            {/* Business Portal Routes */}
            <Route
              path="organization"
              element={
                <RoleRoute moduleName="Organization Structure">
                  <Organization />
                </RoleRoute>
              }
            />
            <Route
              path="employees"
              element={
                <RoleRoute moduleName="Employee Management">
                  <Employees />
                </RoleRoute>
              }
            />
            <Route
              path="employees/:id"
              element={
                <RoleRoute moduleName="Employee Profile">
                  <EmployeeProfile />
                </RoleRoute>
              }
            />
            <Route path="attendance" element={<RoleRoute moduleName="Attendance"><Attendance /></RoleRoute>} />
            <Route
              path="shifts"
              element={
                <RoleRoute moduleName="Shifts & Roster">
                  <Shifts />
                </RoleRoute>
              }
            />
            <Route path="leaves" element={<RoleRoute moduleName="Leaves"><Leaves /></RoleRoute>} />
            <Route path="payroll" element={<RoleRoute moduleName="Payroll"><Payroll /></RoleRoute>} />
            <Route path="advances" element={<RoleRoute moduleName="Advances"><Advances /></RoleRoute>} />
            <Route
              path="cashbook"
              element={
                <RoleRoute moduleName="Cashbook & Expenses">
                  <Expenses />
                </RoleRoute>
              }
            />
            {/* Backward-compatibility redirect: /expenses -> /cashbook */}
            <Route path="expenses" element={<Navigate to="/cashbook" replace />} />
            <Route
              path="field-management"
              element={
                <RoleRoute moduleName="Field Management">
                  <FieldManagement />
                </RoleRoute>
              }
            />
            <Route
              path="reports"
              element={
                <RoleRoute moduleName="Reports & Analytics">
                  <Reports />
                </RoleRoute>
              }
            />
            <Route path="notifications" element={<Notifications />} />
            <Route path="create-account" element={
              <RoleRoute moduleName="Create account"><CreateAccount /></RoleRoute>
            } />
            <Route
              path="roles"
              element={
                <RoleRoute moduleName="Roles & Permissions">
                  <RolesPermissions />
                </RoleRoute>
              }
            />
            <Route
              path="subscription"
              element={
                <RoleRoute moduleName="Subscription & Billing">
                  <Subscription />
                </RoleRoute>
              }
            />
            <Route
              path="settings"
              element={
                <RoleRoute moduleName="Organization Settings">
                  <Settings />
                </RoleRoute>
              }
            />
            <Route
              path="testing-panel"
              element={
                <RoleRoute moduleName="System Check">
                  <TestingPanel />
                </RoleRoute>
              }
            />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
          </Suspense>
      </AuthProvider>
    </NotificationProvider>
  </ThemeProvider>
</BrowserRouter>
  );
};
