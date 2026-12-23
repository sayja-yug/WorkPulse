import React, { useState, useEffect } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import api from '../api/client';
import {
  Lock,
  Mail,
  ArrowRight,
  Building,
  AlertCircle,
  Eye,
  EyeOff,
} from 'lucide-react';
import polarisLogo from '../assets/polaris-logo.webp';
import polarisSmall from '../assets/polaris-small.webp';

export const Login = () => {
  // Companies list for dropdown
  const [companies, setCompanies] = useState([]);
  const [selectedCompanyId, setSelectedCompanyId] = useState('');

  // Login / Account state
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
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

  const selectedCompanyName =
    selectedCompanyId === 'PLATFORM_ADMIN'
      ? 'Platform Admin'
      : companies.find((c) => c.id === selectedCompanyId)?.name || 'Your Company';

  return (
    <div className="min-h-screen bg-zinc-950 flex items-center justify-center p-3 sm:p-6 relative select-none">
      <div className="max-w-4xl w-full grid md:grid-cols-2 bg-white rounded-2xl shadow-modal overflow-hidden border border-zinc-800 transition-colors">
        <div className="flex flex-col items-center justify-center gap-7 bg-[#fdf8ed] px-6 py-4 md:p-8">
          <img src={polarisLogo} srcSet={polarisSmall + ' 360w, ' + polarisLogo + ' 640w'}
            sizes="(min-width: 768px) 320px, 160px" width="640" height="498"
            alt="Polaris Technologies, an Arboris Group company" fetchPriority="high"
            className="h-auto w-40 md:w-full md:max-w-xs" />
          <div className="hidden md:block text-center text-[#0c2348]">
            <p className="font-serif text-2xl tracking-tight">Workforce &amp; payroll</p>
            <p className="mt-2 text-sm leading-relaxed">Manage attendance, shifts and payroll in one workspace.</p>
          </div>
        </div>

        {/* Right: Auth Forms */}
        <div className="p-6 sm:p-8 flex flex-col justify-center bg-white text-zinc-900 transition-colors">
          <h1 className="font-serif text-2xl sm:text-3xl text-zinc-950 tracking-tight">Sign in to your workspace</h1>
          <p className="mt-2 mb-5 text-sm text-zinc-600">Choose your company and enter your work email and password.</p>
          {error && (
            <div className="mb-4 p-3 rounded-lg bg-zinc-100 border border-zinc-300 text-zinc-900 text-xs font-semibold flex items-start gap-2">
              <AlertCircle className="w-4 h-4 text-zinc-900 shrink-0 mt-0.5" />
              <div className="flex-1">{error}</div>
            </div>
          )}

          <form onSubmit={handleLoginSubmit} className="space-y-4">
            {/* Company Dropdown Selection */}
            <div>
              <label htmlFor="login-company" className="block text-xs font-bold text-zinc-800 uppercase tracking-wider mb-1.5">
                Company / Organization *
              </label>
              <div className="relative">
                <Building className="w-4 h-4 text-zinc-400 absolute left-3 top-2.5 pointer-events-none" />
                <select id="login-company"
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
                      Polaris Technologies (Platform Admin)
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
            </div>

            {/* Email Address */}
            <div>
              <label htmlFor="login-email" className="block text-xs font-bold text-zinc-800 uppercase tracking-wider mb-1.5">
                Registered Work Email *
              </label>
              <div className="relative">
                <Mail className="w-4 h-4 text-zinc-400 absolute left-3 top-2.5 pointer-events-none" />
                <input
                  id="login-email" type="email" autoComplete="username"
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
                <label htmlFor="login-password" className="block text-xs font-bold text-zinc-800 uppercase tracking-wider">
                  Password *
                </label>
              </div>
              <div className="relative">
                <Lock className="w-4 h-4 text-zinc-400 absolute left-3 top-2.5 pointer-events-none" />
                <input
                  id="login-password" autoComplete="current-password" type={showPassword ? 'text' : 'password'}
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••••••"
                  className="w-full pl-9 pr-9 py-2 border border-zinc-300 bg-white text-zinc-900 rounded-lg text-base sm:text-xs focus:ring-1 focus:ring-zinc-950 outline-none"
                />
                <button
                  type="button"
                  aria-label={showPassword ? 'Hide password' : 'Show password'}
                  onClick={() => setShowPassword(!showPassword)}
                  className="absolute right-3 inset-y-0 flex items-center text-zinc-500 hover:text-zinc-600 cursor-pointer"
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
          <p className="text-center text-xs text-zinc-600 mt-5">Need an account? Ask your company owner to create one.</p>
        </div>
      </div>
    </div>
  );
};
export default Login;
