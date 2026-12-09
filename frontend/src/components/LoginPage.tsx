"use client";

import React, { useState } from "react";
import Image from "next/image";
import { AlertCircle, Eye, EyeOff, Lock, ShieldCheck, User } from "lucide-react";

interface LoginPageProps {
  onLoginSuccess: (user: {
    username: string;
    email?: string | null;
    display_name: string;
    organization: string;
    roles: string[];
  }) => void;
}

export const LoginPage: React.FC<LoginPageProps> = ({ onLoginSuccess }) => {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [rememberMe, setRememberMe] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setErrorMsg(null);
    try {
      const base = process.env.NEXT_PUBLIC_API_BASE_URL || "";
      const res = await fetch(`${base}/api/v1/auth/login`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          username: username.trim(),
          password,
          remember_me: rememberMe,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(
          data?.detail?.message || data?.message || "Invalid username/email or password."
        );
      }
      setPassword("");
      onLoginSuccess(data.user);
    } catch (err) {
      setErrorMsg((err as Error).message || "Sign in failed.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      data-testid="bizmetric-login-page"
      className="min-h-[100dvh] w-full bg-white grid grid-cols-1 lg:grid-cols-2 overflow-x-hidden"
    >
      {/* Left Panel: Premium Blue Theme + Bizmetric Branding (50% edge-to-edge on desktop, compact header on mobile) */}
      <div className="bg-gradient-to-br from-navy-950 via-navy-900 to-brand-700 text-white px-6 py-8 sm:px-10 sm:py-12 lg:px-14 lg:py-16 flex flex-col justify-between">
        <div className="space-y-5 lg:space-y-8 max-w-xl">
          <div className="inline-flex items-center bg-white/95 px-3.5 py-2 rounded-xl shadow-sm">
            <Image
              src="/bizmetric-logo.png"
              alt="Bizmetric Logo"
              width={136}
              height={38}
              className="h-8 w-auto object-contain"
              priority
            />
          </div>

          <div className="space-y-3">
            <h1 className="text-2xl sm:text-3xl lg:text-4xl font-black tracking-tight leading-tight">
              Unified Cloud FinOps Platform
            </h1>
            <p className="text-sm sm:text-base text-blue-100/90 leading-relaxed">
              Centralized multi-cloud financial governance, cost optimization, and AI token economics across your enterprise cloud estate.
            </p>
          </div>
        </div>

        <div className="space-y-4 pt-6 lg:pt-10 max-w-xl">
          <div className="text-[11px] font-bold uppercase tracking-wider text-blue-200">
            Supported Cloud Ecosystems
          </div>
          <div className="grid grid-cols-2 gap-2.5 text-xs font-semibold">
            <div className="px-3 py-2.5 rounded-xl bg-white/10 border border-white/15 backdrop-blur-xs">
              Amazon Web Services
            </div>
            <div className="px-3 py-2.5 rounded-xl bg-white/10 border border-white/15 backdrop-blur-xs">
              Microsoft Azure
            </div>
            <div className="px-3 py-2.5 rounded-xl bg-white/10 border border-white/15 backdrop-blur-xs">
              Google Cloud
            </div>
            <div className="px-3 py-2.5 rounded-xl bg-white/10 border border-white/15 backdrop-blur-xs">
              Databricks FinOps
            </div>
          </div>
          <div className="flex items-center gap-2 text-[11px] text-blue-200/90 pt-2">
            <ShieldCheck className="w-4 h-4 shrink-0" />
            <span>Read-only advisory architecture &bull; Encrypted credential vault</span>
          </div>
        </div>
      </div>

      {/* Right Panel: Centered Username/Email & Password Form */}
      <div className="bg-white px-6 py-8 sm:px-10 sm:py-12 lg:px-16 flex flex-col justify-center items-center">
        <div className="w-full max-w-md">
          <div className="mb-6">
            <h2 className="text-2xl font-extrabold text-navy-950">Sign in to your account</h2>
            <p className="text-sm text-slate-500 mt-1">
              Use your authorized Bizmetric FinOps username or email address.
            </p>
          </div>

          {errorMsg && (
            <div
              role="alert"
              data-testid="login-error-banner"
              className="mb-4 p-3 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2"
            >
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{errorMsg}</span>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1.5" htmlFor="login-username">
                Username or Email
              </label>
              <div className="relative">
                <User className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  id="login-username"
                  data-testid="login-username"
                  type="text"
                  autoComplete="username"
                  required
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="admin or user@bizmetric.com"
                  className="w-full min-h-[44px] pl-9 pr-3 py-2.5 rounded-xl border border-slate-200 text-sm text-navy-900 focus:outline-none focus:ring-2 focus:ring-brand-500/30 focus:border-brand-500"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-bold text-slate-700 mb-1.5" htmlFor="login-password">
                Password
              </label>
              <div className="relative">
                <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  id="login-password"
                  data-testid="login-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  className="w-full min-h-[44px] pl-9 pr-10 py-2.5 rounded-xl border border-slate-200 text-sm text-navy-900 focus:outline-none focus:ring-2 focus:ring-brand-500/30 focus:border-brand-500"
                />
                <button
                  type="button"
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  data-testid="login-toggle-password"
                  onClick={() => setShowPassword((p) => !p)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700 p-1"
                >
                  {showPassword ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

            <div className="flex items-center justify-between pt-1">
              <label className="inline-flex items-center gap-2 text-xs text-slate-600 cursor-pointer">
                <input
                  type="checkbox"
                  data-testid="login-remember-me"
                  checked={rememberMe}
                  onChange={(e) => setRememberMe(e.target.checked)}
                  className="rounded border-slate-300 text-brand-600 focus:ring-brand-500"
                />
                <span>Remember Me</span>
              </label>
            </div>

            <button
              type="submit"
              data-testid="login-submit-btn"
              disabled={submitting}
              className="w-full min-h-[44px] py-2.5 px-4 rounded-xl bg-navy-900 hover:bg-navy-800 text-white text-sm font-bold shadow-sm transition disabled:opacity-50"
            >
              {submitting ? "Signing in..." : "Sign In"}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
};
