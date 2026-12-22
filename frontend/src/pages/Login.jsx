import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import api from '../api/client';
import {
  Shield,
  Lock,
  Mail,
  ArrowRight,
  Building,
  CheckCircle2,
  Building2,
  AlertCircle,
  Briefcase,
  Users,
  Eye,
  EyeOff,
} from 'lucide-react';
import arborisLogo from '../assets/arboris-logo.webp';

export const Login = () => {
  const [isRegistering, setIsRegistering] = useState(false);
  const [regStep, setRegStep] = useState('account'); // 'account' | 'verify' | 'business' | 'done'

  // Companies list for dropdown
  const [companies, setCompanies] = useState([]);
  const [selectedCompanyId, setSelectedCompanyId] = useState('');

  // Login / Account state
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [passwordConfirm, setPasswordConfirm] = useState('');
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [phone, setPhone] = useState('');

  const [error, setError] = useState('');
  const [isLoading, setIsLoading] = useState(false);
  const [companyLoad, setCompanyLoad] = useState('loading');
  const [companyAttempt, setCompanyAttempt] = useState(0);

  const { login } = useAuth();
  const navigate = useNavigate();

  useEffect(() => {
    const controller = new AbortController();
    setCompanyLoad('loading');
    api.get('/businesses/public-list/', { timeout: 65000, signal: controller.signal })
      .then((res) => {
        const list = res.data?.data;
        if (!Array.isArray(list)) throw new Error('Invalid company list response');
        setCompanies(list);
        setSelectedCompanyId((selected) => selected || list[0]?.id || '');
        setCompanyLoad('ready');
      })
      .catch(() => {
        if (!controller.signal.aborted) setCompanyLoad('failed');
      });
    return () => controller.abort();
  }, [companyAttempt]);



  const handleLoginSubmit = async (e) => {
    e.preventDefault();
    setError('');

    if (!selectedCompanyId) {
      setError('Please select your registered company.');
      return;
    }

    setIsLoading(true);
    try {
      const payload = {
        email: email.trim().toLowerCase(),
        password,
      };

      if (selectedCompanyId !== 'PLATFORM_ADMIN') {
        payload.business_id = selectedCompanyId;
      }

      await login(payload);
      navigate('/');
    } catch (err) {
      console.error('Login Error:', err);
      const serverErr =
        err.response?.data?.error?.message ||
        err.response?.data?.detail ||
        err.response?.data?.message ||
        'Authentication failed. Verify credentials and selected organization.';
      setError(serverErr);
    } finally {
      setIsLoading(false);
    }
  };

  const handleCreateAccount = async (e) => {
    e.preventDefault();
    setError('');

    if (password.length < 8) {
      setError('Password must be at least 8 characters long.');
      return;
    }
    if (password !== passwordConfirm) {
      setError('Passwords do not match.');
      return;
    }

    setIsLoading(true);
    try {
      await api.post('/auth/register/', {
        email: email.trim().toLowerCase(),
        password,
        password_confirm: passwordConfirm,
        first_name: firstName.trim(),
        last_name: lastName.trim(),
        phone: phone.trim(),
      });
      setRegStep('done');
    } catch (err) {
      const serverErr =
        err.response?.data?.error?.message ||
        err.response?.data?.email?.[0] ||
        err.response?.data?.detail ||
        'Registration failed. Please check your details.';
      setError(serverErr);
    } finally {
      setIsLoading(false);
    }
  };

  const selectedCompanyName =
    selectedCompanyId === 'PLATFORM_ADMIN'
      ? 'Platform Admin'
      : companies.find((c) => c.id === selectedCompanyId)?.name || 'Your Company';

  return (
    <div className="min-h-screen bg-zinc-950 flex items-center justify-center p-3 sm:p-6 relative select-none">
      <div className="max-w-4xl w-full grid md:grid-cols-2 bg-white rounded-2xl shadow-modal overflow-hidden border border-zinc-800 transition-colors">
        {/* Left: Enterprise Workforce Branding */}
        <div className="bg-[#163b2c] p-6 sm:p-8 text-white flex flex-col justify-between border-b md:border-b-0 md:border-r border-[#244d3c]">
          <div>
            <div className="mb-6 flex items-center gap-4">
              <div className="bg-[#fbf7ee] rounded-xl p-2 border border-[#d7cbb2] shadow-md shrink-0">
                <img
                  src={arborisLogo}
                  alt="Arboris Group"
                  className="h-20 sm:h-24 w-auto object-contain rounded-lg"
                />
              </div>
              <div>
                <h2 className="text-xl sm:text-2xl font-bold tracking-tight text-white" style={{ fontFamily: 'Georgia, Cambria, serif' }}>
                  Arboris Group
                </h2>
                <p className="text-[10px] text-[#c7d7c0] font-semibold uppercase tracking-wider mt-1">
                  Enterprise Workforce SaaS
                </p>
              </div>
            </div>

            <h3 className="text-xl sm:text-2xl font-bold mb-3 tracking-tight text-white leading-tight">
              Modern Workforce, Attendance &amp; Payroll Management
            </h3>
            <p className="text-zinc-400 text-xs mb-6 leading-relaxed">
              Enterprise multi-tenant platform with multi-site geofencing, Indian statutory payroll (PF/ESI/TDS), shift scheduling, and company isolation.
            </p>

            <div className="space-y-3 text-xs text-zinc-300">
              <div className="flex items-center gap-2.5">
                <CheckCircle2 className="w-4 h-4 text-white shrink-0" />
                <span>Employees sign in strictly into their registered company</span>
              </div>
              <div className="flex items-center gap-2.5">
                <CheckCircle2 className="w-4 h-4 text-white shrink-0" />
                <span>Sign up is reserved exclusively for Business Owners</span>
              </div>
              <div className="flex items-center gap-2.5">
                <CheckCircle2 className="w-4 h-4 text-white shrink-0" />
                <span>Multi-branch geofenced clock-in &amp; selfie attendance</span>
              </div>
              <div className="flex items-center gap-2.5">
                <CheckCircle2 className="w-4 h-4 text-white shrink-0" />
                <span>Strict tenant isolation with PostgreSQL database security</span>
              </div>
            </div>

            {/* Registered Companies badge */}
            <div className="mt-6 p-3 rounded-xl bg-zinc-900/90 border border-zinc-800">
              <div className="flex items-center justify-between text-[11px] text-zinc-300">
                <span className="flex items-center gap-1.5 font-semibold">
                  <Building2 className="w-3.5 h-3.5 text-zinc-400" />
                  <span>Registered Platform Tenants:</span>
                </span>
                <span className="font-bold text-white font-mono">{companies.length} Companies</span>
              </div>
            </div>
          </div>

          <div className="pt-6 border-t border-zinc-800 flex items-center justify-between text-xs text-zinc-400 mt-6 md:mt-0">
            <span className="flex items-center gap-1.5">
              <Shield className="w-3.5 h-3.5 text-white" /> PostgreSQL Multi-Tenant Protected
            </span>
            <span className="font-mono text-[10px] bg-zinc-900 px-2 py-0.5 rounded text-zinc-400">v1.0.0</span>
          </div>
        </div>

        {/* Right: Auth Forms */}
        <div className="p-6 sm:p-8 flex flex-col justify-center bg-white text-zinc-900 transition-colors max-h-[92vh] overflow-y-auto">
          {/* Form Selector Tabs */}
          <div className="flex items-center border-b border-zinc-200 mb-6">
            <button
              type="button"
              onClick={() => {
                setIsRegistering(false);
                setError('');
              }}
              className={`flex-1 pb-3 text-xs font-bold uppercase tracking-wider transition-colors border-b-2 flex items-center justify-center gap-1.5 cursor-pointer ${
                !isRegistering
                  ? 'border-zinc-950 text-zinc-950'
                  : 'border-transparent text-zinc-400 hover:text-zinc-600'
              }`}
            >
              <Users className="w-3.5 h-3.5" />
              <span>Sign In</span>
            </button>
            <button
              type="button"
              onClick={() => {
                setIsRegistering(true);
                setRegStep('account');
                setError('');
              }}
              className={`flex-1 pb-3 text-xs font-bold uppercase tracking-wider transition-colors border-b-2 flex items-center justify-center gap-1.5 cursor-pointer ${
                isRegistering
                  ? 'border-zinc-950 text-zinc-950'
                  : 'border-transparent text-zinc-400 hover:text-zinc-600'
              }`}
            >
              <Briefcase className="w-3.5 h-3.5" />
              <span>Create account</span>
            </button>
          </div>

          {error && (
            <div className="mb-4 p-3 rounded-lg bg-zinc-100 border border-zinc-300 text-zinc-900 text-xs font-semibold flex items-start gap-2">
              <AlertCircle className="w-4 h-4 text-zinc-900 shrink-0 mt-0.5" />
              <div className="flex-1">{error}</div>
            </div>
          )}

          {!isRegistering ? (
            /* Sign In: Employee & Owner Multi-Tenant Flow */
            <>
              <div className="mb-4">
                <div className="flex items-center gap-1.5">
                  <span className="px-2 py-0.5 bg-zinc-100 text-zinc-800 border border-zinc-200 rounded text-[10px] font-bold uppercase tracking-wider">
                    Portal Authentication
                  </span>
                </div>
                <h2 className="text-xl font-bold text-zinc-950 tracking-tight mt-1">Sign In to Your Workspace</h2>
                <p className="text-xs text-zinc-500 mt-0.5">
                  Select your company and enter your credentials to access your dashboard.
                </p>
              </div>

              <form onSubmit={handleLoginSubmit} className="space-y-3.5">
                {/* Company Dropdown Selection */}
                <div>
                  <label className="block text-xs font-bold text-zinc-800 uppercase tracking-wider mb-1.5">
                    Company / Organization *
                  </label>
                  <div className="relative">
                    <Building className="w-4 h-4 text-zinc-400 absolute left-3 top-2.5 pointer-events-none" />
                    <select
                      value={selectedCompanyId}
                      onChange={(e) => {
                        setSelectedCompanyId(e.target.value);
                        setError('');
                      }}
                      required
                      className="w-full pl-9 pr-3 py-2 border border-zinc-300 rounded-lg text-base sm:text-xs bg-white text-zinc-900 font-medium focus:ring-1 focus:ring-zinc-950 outline-none"
                    >
                      <option value="" disabled>
                        -- Select Your Registered Company --
                      </option>
                      <optgroup label="Registered Businesses">
                        {companies.map((c) => (
                          <option key={c.id} value={c.id}>
                            {c.name} {c.city ? `(${c.city})` : ''}
                          </option>
                        ))}
                      </optgroup>
                      <optgroup label="Platform Administration">
                        <option value="PLATFORM_ADMIN">
                          Arboris Group Global (Platform / Super Admin)
                        </option>
                      </optgroup>
                    </select>
                  </div>
                  {companyLoad === 'loading' && <p role="status" className="mt-1 text-xs text-zinc-600">Loading companies…</p>}
                  {companyLoad === 'failed' && (
                    <p role="alert" className="mt-1 text-xs text-zinc-700">
                      Could not load companies.{' '}
                      <button type="button" className="font-semibold underline" onClick={() => setCompanyAttempt((attempt) => attempt + 1)}>
                        Try again
                      </button>
                    </p>
                  )}
                  <p className="text-[10px] text-zinc-500 mt-1">
                    * Employees can only log into their registered organization.
                  </p>
                </div>

                {/* Email Address */}
                <div>
                  <label className="block text-xs font-bold text-zinc-800 uppercase tracking-wider mb-1.5">
                    Registered Work Email *
                  </label>
                  <div className="relative">
                    <Mail className="w-4 h-4 text-zinc-400 absolute left-3 top-2.5 pointer-events-none" />
                    <input
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="you@company.com"
                      className="w-full pl-9 pr-3 py-2 border border-zinc-300 bg-white text-zinc-900 rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950 outline-none"
                    />
                  </div>
                </div>

                {/* Password */}
                <div>
                  <div className="flex items-center justify-between mb-1.5">
                    <label className="block text-xs font-bold text-zinc-800 uppercase tracking-wider">
                      Password *
                    </label>
                  </div>
                  <div className="relative">
                    <Lock className="w-4 h-4 text-zinc-400 absolute left-3 top-2.5 pointer-events-none" />
                    <input
                      type={showPassword ? 'text' : 'password'}
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="••••••••••••"
                      className="w-full pl-9 pr-9 py-2 border border-zinc-300 bg-white text-zinc-900 rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950 outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => setShowPassword(!showPassword)}
                      className="absolute right-3 top-2.5 text-zinc-400 hover:text-zinc-600 cursor-pointer"
                    >
                      {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                    </button>
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={isLoading}
                  className="w-full mt-2.5 py-2.5 px-4 bg-zinc-950 hover:bg-zinc-800 text-white rounded-lg text-xs font-bold shadow-xs transition-all flex items-center justify-center gap-2 disabled:opacity-50 cursor-pointer"
                >
                  {isLoading ? (
                    <span>Verifying Company &amp; Credentials...</span>
                  ) : (
                    <>
                      <span>Sign In to {selectedCompanyName}</span>
                      <ArrowRight className="w-4 h-4" />
                    </>
                  )}
                </button>
              </form>
            </>
          ) : regStep === 'account' ? (
            /* Owner Registration Step 1 */
            <>
              <div className="mb-4">
                <h2 className="text-xl font-bold text-zinc-950 tracking-tight">Create your account</h2>
                <p className="mt-1 text-xs text-zinc-600">Your company owner can invite this account to a workspace.</p>
              </div>

              <form onSubmit={handleCreateAccount} className="space-y-2.5">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[11px] font-bold text-zinc-700 mb-1">First Name *</label>
                    <input
                      type="text"
                      required
                      value={firstName}
                      onChange={(e) => setFirstName(e.target.value)}
                      placeholder="e.g. Vikram"
                      className="w-full px-3 py-1.5 border border-zinc-300 bg-white text-zinc-900 rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950 outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold text-zinc-700 mb-1">Last Name *</label>
                    <input
                      type="text"
                      required
                      value={lastName}
                      onChange={(e) => setLastName(e.target.value)}
                      placeholder="e.g. Aditya"
                      className="w-full px-3 py-1.5 border border-zinc-300 bg-white text-zinc-900 rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950 outline-none"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[11px] font-bold text-zinc-700 mb-1">Work Email *</label>
                    <input
                      type="email"
                      required
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      placeholder="owner@mycompany.com"
                      className="w-full px-3 py-1.5 border border-zinc-300 bg-white text-zinc-900 rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950 outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold text-zinc-700 mb-1">Phone Number *</label>
                    <input
                      type="tel"
                      required
                      value={phone}
                      onChange={(e) => setPhone(e.target.value)}
                      placeholder="+91 98765 43210"
                      className="w-full px-3 py-1.5 border border-zinc-300 bg-white text-zinc-900 rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950 outline-none"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[11px] font-bold text-zinc-700 mb-1">Password *</label>
                    <input
                      type="password"
                      required
                      value={password}
                      onChange={(e) => setPassword(e.target.value)}
                      placeholder="Min. 8 characters"
                      className="w-full px-3 py-1.5 border border-zinc-300 bg-white text-zinc-900 rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950 outline-none"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-bold text-zinc-700 mb-1">Confirm Password *</label>
                    <input
                      type="password"
                      required
                      value={passwordConfirm}
                      onChange={(e) => setPasswordConfirm(e.target.value)}
                      placeholder="Re-type password"
                      className="w-full px-3 py-1.5 border border-zinc-300 bg-white text-zinc-900 rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950 outline-none"
                    />
                  </div>
                </div>

                <button
                  type="submit"
                  disabled={isLoading}
                  className="w-full mt-2 py-2.5 px-4 bg-zinc-950 hover:bg-zinc-800 text-white rounded-lg text-xs font-bold shadow-xs transition-all flex items-center justify-center gap-2 disabled:opacity-50 cursor-pointer"
                >
                  <span>{isLoading ? 'Creating account...' : 'Create account'}</span>
                  <ArrowRight className="w-4 h-4" />
                </button>
              </form>
            </>
          ) : (
            /* Registration Done */
            <div className="text-center space-y-4 py-4">
              <div className="w-14 h-14 bg-zinc-100 text-zinc-950 rounded-full flex items-center justify-center mx-auto border border-zinc-300">
                <CheckCircle2 className="w-8 h-8" />
              </div>
              <div>
                <h2 className="text-xl font-bold text-zinc-950">Account created</h2>
                <p className="text-xs text-zinc-500 mt-1">
                  Contact your company owner for workspace access.
                </p>
              </div>
              <button
                type="button"
                onClick={() => { setIsRegistering(false); setRegStep('account'); }}
                className="w-full py-2.5 px-4 bg-zinc-950 hover:bg-zinc-800 text-white rounded-lg text-xs font-bold shadow-xs transition-all flex items-center justify-center gap-2 cursor-pointer"
              >
                <span>Sign in</span>
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          )}

          <p className="text-center text-[11px] text-zinc-400 mt-4">
            Protected by Arboris Group Multi-Tenant Identity Engine
          </p>
        </div>
      </div>
    </div>
  );
};
export default Login;
