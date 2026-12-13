"use client";

import React, { useEffect, useState } from "react";
import { CheckCircle2, Eye, EyeOff, Loader2, ShieldAlert, ShieldCheck } from "lucide-react";

const API_BASE = process.env.NEXT_PUBLIC_API_BASE_URL || "";

const AWS_REGIONS = [
  "us-east-1",
  "us-east-2",
  "us-west-2",
  "eu-north-1",
  "eu-west-1",
  "eu-central-1",
  "ap-south-1",
  "ap-southeast-1",
];

interface BootstrapStatus {
  role_mode_configured: boolean;
  bootstrap_identity_type: string | null;
  generated_external_id: string;
  cli_profile_allowed: boolean;
}

interface TestResult {
  success: boolean;
  account_id: string;
  arn: string;
  overall_status: string;
  error_summary?: string | null;
  services: Array<{
    service: string;
    service_name: string;
    status: string;
    message?: string | null;
  }>;
}

export interface AwsConnectionWizardProps {
  onSuccess: () => void;
  onCancel: () => void;
}

export const AwsConnectionWizard: React.FC<AwsConnectionWizardProps> = ({
  onSuccess,
  onCancel,
}) => {
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [name, setName] = useState("");
  const [authMethod, setAuthMethod] = useState<"access_keys" | "role_arn" | "profile">("access_keys");
  const [region, setRegion] = useState("us-east-1");

  // Step 2: Auth
  const [accessKeyId, setAccessKeyId] = useState("");
  const [secretAccessKey, setSecretAccessKey] = useState("");
  const [sessionToken, setSessionToken] = useState("");
  const [credentialExpiresAt, setCredentialExpiresAt] = useState("");
  const [showSecret, setShowSecret] = useState(false);
  const [roleArn, setRoleArn] = useState("");
  const [externalId, setExternalId] = useState("");
  const [cliProfile, setCliProfile] = useState("finops-dev");
  const [bootstrap, setBootstrap] = useState<BootstrapStatus | null>(null);

  // Step 3: Optional Databricks
  const [includeDatabricks, setIncludeDatabricks] = useState(false);
  const [dbxUrl, setDbxUrl] = useState("");
  const [dbxAuthMethod, setDbxAuthMethod] = useState<"oauth_m2m" | "cli_profile">("oauth_m2m");
  const [dbxClientId, setDbxClientId] = useState("");
  const [dbxClientSecret, setDbxClientSecret] = useState("");
  const [dbxWarehouseId, setDbxWarehouseId] = useState("");

  // Step 4: Save preference & actions
  const [persistConnection, setPersistConnection] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<TestResult | null>(null);

  useEffect(() => {
    fetch(`${API_BASE}/api/v1/connections/aws/bootstrap-status`, { credentials: "include" })
      .then((r) => (r.ok ? r.json() : null))
      .then((data: BootstrapStatus | null) => {
        if (data) {
          setBootstrap(data);
          setExternalId(data.generated_external_id);
        }
      })
      .catch(() => null);
  }, []);

  const buildPayload = () => ({
    provider: "aws",
    name: name.trim(),
    aws_auth_method: authMethod,
    aws_region: region,
    aws_access_key_id: authMethod === "access_keys" ? accessKeyId.trim() : undefined,
    aws_secret_access_key: authMethod === "access_keys" ? secretAccessKey.trim() : undefined,
    aws_session_token: authMethod === "access_keys" && sessionToken.trim() ? sessionToken.trim() : undefined,
    credential_expires_at: credentialExpiresAt.trim() || undefined,
    aws_role_arn: authMethod === "role_arn" ? roleArn.trim() : undefined,
    aws_external_id: authMethod === "role_arn" ? externalId.trim() : undefined,
    aws_profile: authMethod === "profile" ? cliProfile.trim() : undefined,
    persist_connection: persistConnection,
    ...(includeDatabricks && dbxUrl.trim()
      ? {
          databricks_workspace_url: dbxUrl.trim(),
          databricks_auth_method: dbxAuthMethod,
          databricks_client_id: dbxClientId.trim() || undefined,
          databricks_client_secret: dbxClientSecret || undefined,
          databricks_warehouse_id: dbxWarehouseId.trim() || undefined,
        }
      : {}),
  });

  const getCsrfHeaders = (): Record<string, string> => {
    if (typeof document === "undefined") return {};
    const m = document.cookie.match(/(?:^|; )finops_csrf=([^;]*)/);
    return m?.[1] ? { "X-CSRF-Token": decodeURIComponent(m[1]) } : {};
  };

  const extractApiError = (data: Record<string, unknown>, fallback: string): string => {
    const errObj = data?.error as Record<string, unknown> | undefined;
    const nested = errObj?.message as Record<string, unknown> | string | undefined;
    if (nested && typeof nested === "object" && typeof nested.message === "string") {
      return nested.error_code ? `${nested.error_code}: ${nested.message}` : nested.message;
    }
    if (typeof nested === "string" && nested) return nested;
    const detail = data?.detail as Record<string, unknown> | string | undefined;
    if (detail && typeof detail === "object" && typeof detail.message === "string") {
      return detail.error_code ? `${detail.error_code}: ${detail.message}` : detail.message;
    }
    if (typeof detail === "string" && detail) return detail;
    if (typeof data?.message === "string" && data.message) return data.message;
    return fallback;
  };

  const handleTest = async () => {
    setBusy(true);
    setError(null);
    setTestResult(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/connections/aws/test`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getCsrfHeaders() },
        credentials: "include",
        body: JSON.stringify(buildPayload()),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractApiError(data, "AWS connection test failed."));
      }
      setTestResult(data as TestResult);
    } catch (err) {
      setError(err instanceof Error ? err.message : "AWS connection test failed.");
    } finally {
      setBusy(false);
    }
  };

  const handleConnectAndSave = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await fetch(`${API_BASE}/api/v1/connections`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...getCsrfHeaders() },
        credentials: "include",
        body: JSON.stringify(buildPayload()),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(extractApiError(data, "Failed to save AWS connection."));
      }
      setSecretAccessKey("");
      setSessionToken("");
      setDbxClientSecret("");
      onSuccess();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save AWS connection.");
    } finally {
      setBusy(false);
    }
  };

  const stepValid =
    step === 1
      ? name.trim().length >= 2
      : step === 2
      ? authMethod === "access_keys"
        ? accessKeyId.trim().length >= 16 && secretAccessKey.length >= 16
        : authMethod === "role_arn"
        ? roleArn.trim().startsWith("arn:aws") && Boolean(bootstrap?.role_mode_configured)
        : cliProfile.trim().length > 0
      : true;

  return (
    <div className="space-y-4 text-xs" data-testid="aws-connection-wizard">
      {/* Stepper */}
      <div className="grid grid-cols-4 gap-2">
        {[
          [1, "1. Details"],
          [2, "2. Auth"],
          [3, "3. Integrations"],
          [4, "4. Save"],
        ].map(([num, label]) => (
          <button
            key={num}
            type="button"
            onClick={() => setStep(num as 1 | 2 | 3 | 4)}
            className={`px-2 py-1.5 rounded-lg font-semibold border text-center transition ${
              step === num
                ? "bg-navy-950 text-white border-navy-950"
                : step > (num as number)
                ? "bg-emerald-50 text-emerald-800 border-emerald-200"
                : "bg-slate-50 text-slate-600 border-slate-200"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {error && (
        <div className="p-3 rounded-xl border border-rose-200 bg-rose-50 text-rose-800 flex items-start gap-2">
          <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {step === 1 && (
        <div className="space-y-3">
          <label className="block space-y-1">
            <span className="font-semibold text-navy-900">Connection Name</span>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Bizmetric AWS Production"
              className="w-full px-3 py-2 rounded-lg border border-slate-200"
              data-testid="aws-conn-name"
            />
          </label>
          <label className="block space-y-1">
            <span className="font-semibold text-navy-900">AWS Authentication Method</span>
            <select
              value={authMethod}
              onChange={(e) => setAuthMethod(e.target.value as "access_keys" | "role_arn" | "profile")}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-white"
              data-testid="aws-auth-method"
            >
              <option value="access_keys">Dedicated Read-Only IAM Credentials (Access Key + Secret)</option>
              <option value="role_arn">Cross-Account IAM Role (AssumeRole + External ID)</option>
              {bootstrap?.cli_profile_allowed && (
                <option value="profile">Development CLI Profile (Local Dev Only)</option>
              )}
            </select>
          </label>
          <label className="block space-y-1">
            <span className="font-semibold text-navy-900">Default Region</span>
            <select
              value={region}
              onChange={(e) => setRegion(e.target.value)}
              className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-white"
              data-testid="aws-default-region"
            >
              {AWS_REGIONS.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}

      {step === 2 && (
        <div className="space-y-3">
          {authMethod === "access_keys" && (
            <>
              <div className="p-2.5 rounded-lg bg-blue-50 border border-blue-200 text-blue-900">
                Account ID is discovered automatically via STS <code>GetCallerIdentity</code>. Never enter console passwords or personal MFA secrets.
              </div>
              <label className="block space-y-1">
                <span className="font-semibold text-navy-900">Access Key ID</span>
                <input
                  type="text"
                  value={accessKeyId}
                  onChange={(e) => setAccessKeyId(e.target.value)}
                  placeholder="AKIA... or ASIA..."
                  className="w-full px-3 py-2 rounded-lg border border-slate-200 font-mono"
                  data-testid="aws-access-key-id"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-semibold text-navy-900">Secret Access Key</span>
                <div className="relative">
                  <input
                    type={showSecret ? "text" : "password"}
                    value={secretAccessKey}
                    onChange={(e) => setSecretAccessKey(e.target.value)}
                    placeholder="Enter IAM Secret Access Key"
                    className="w-full px-3 py-2 pr-9 rounded-lg border border-slate-200 font-mono"
                    data-testid="aws-secret-access-key"
                  />
                  <button
                    type="button"
                    onClick={() => setShowSecret((s) => !s)}
                    aria-label="Toggle secret visibility"
                    className="absolute right-2.5 top-2 text-slate-400 hover:text-slate-700"
                  >
                    {showSecret ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
              </label>
              <label className="block space-y-1">
                <span className="font-semibold text-navy-900">Session Token (Optional, for temporary STS credentials)</span>
                <input
                  type="password"
                  value={sessionToken}
                  onChange={(e) => setSessionToken(e.target.value)}
                  placeholder="Optional STS Session Token"
                  className="w-full px-3 py-2 rounded-lg border border-slate-200 font-mono"
                  data-testid="aws-session-token"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-semibold text-navy-900">Credential Expiration (Optional)</span>
                <input
                  type="text"
                  value={credentialExpiresAt}
                  onChange={(e) => setCredentialExpiresAt(e.target.value)}
                  placeholder="YYYY-MM-DDTHH:MM:SSZ"
                  className="w-full px-3 py-2 rounded-lg border border-slate-200 font-mono"
                  data-testid="aws-credential-expires-at"
                />
              </label>
            </>
          )}

          {authMethod === "role_arn" && (
            <>
              {!bootstrap?.role_mode_configured && (
                <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-amber-900">
                  <strong>Requires Backend Configuration:</strong> Cross-account IAM Role mode requires a configured backend AWS bootstrap identity (<code>AWS_BOOTSTRAP_ACCESS_KEY_ID</code> / <code>AWS_BOOTSTRAP_SECRET_ACCESS_KEY</code>).
                </div>
              )}
              <label className="block space-y-1">
                <span className="font-semibold text-navy-900">Target Read-Only Role ARN</span>
                <input
                  type="text"
                  value={roleArn}
                  onChange={(e) => setRoleArn(e.target.value)}
                  placeholder="arn:aws:iam::123456789012:role/BizmetricFinOpsReadOnly"
                  className="w-full px-3 py-2 rounded-lg border border-slate-200 font-mono"
                  data-testid="aws-role-arn"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-semibold text-navy-900">Application-Generated External ID</span>
                <input
                  type="text"
                  readOnly
                  value={externalId}
                  className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-slate-50 font-mono text-slate-700"
                  data-testid="aws-external-id"
                />
              </label>
            </>
          )}

          {authMethod === "profile" && (
            <label className="block space-y-1">
              <span className="font-semibold text-navy-900">Local Development AWS CLI Profile</span>
              <input
                type="text"
                value={cliProfile}
                onChange={(e) => setCliProfile(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-200 font-mono"
              />
            </label>
          )}
        </div>
      )}

      {step === 3 && (
        <div className="space-y-3">
          <label className="flex items-center gap-2 font-semibold text-navy-900 cursor-pointer">
            <input
              type="checkbox"
              checked={includeDatabricks}
              onChange={(e) => setIncludeDatabricks(e.target.checked)}
              data-testid="aws-include-databricks"
            />
            Include Databricks / Data Platform (Optional)
          </label>
          {includeDatabricks && (
            <div className="p-3 rounded-xl border border-slate-200 bg-slate-50/70 space-y-2.5">
              <label className="block space-y-1">
                <span className="font-semibold text-slate-700">Workspace URL</span>
                <input
                  type="url"
                  value={dbxUrl}
                  onChange={(e) => setDbxUrl(e.target.value)}
                  placeholder="https://dbc-....cloud.databricks.com"
                  className="w-full px-3 py-1.5 rounded-lg border border-slate-200 bg-white font-mono"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-semibold text-slate-700">Authentication Method</span>
                <select
                  value={dbxAuthMethod}
                  onChange={(e) => setDbxAuthMethod(e.target.value as "oauth_m2m" | "cli_profile")}
                  className="w-full px-3 py-1.5 rounded-lg border border-slate-200 bg-white"
                >
                  <option value="oauth_m2m">OAuth M2M Service Principal (Recommended)</option>
                  {bootstrap?.cli_profile_allowed && <option value="cli_profile">Dev CLI Profile</option>}
                </select>
              </label>
              <div className="grid grid-cols-2 gap-2">
                <label className="block space-y-1">
                  <span className="font-semibold text-slate-700">Client ID</span>
                  <input
                    type="text"
                    value={dbxClientId}
                    onChange={(e) => setDbxClientId(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white font-mono"
                  />
                </label>
                <label className="block space-y-1">
                  <span className="font-semibold text-slate-700">Client Secret</span>
                  <input
                    type="password"
                    value={dbxClientSecret}
                    onChange={(e) => setDbxClientSecret(e.target.value)}
                    className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white font-mono"
                  />
                </label>
              </div>
              <label className="block space-y-1">
                <span className="font-semibold text-slate-700">SQL Warehouse ID (Optional)</span>
                <input
                  type="text"
                  value={dbxWarehouseId}
                  onChange={(e) => setDbxWarehouseId(e.target.value)}
                  className="w-full px-3 py-1.5 rounded-lg border border-slate-200 bg-white font-mono"
                />
              </label>
            </div>
          )}
        </div>
      )}

      {step === 4 && (
        <div className="space-y-3">
          <div className="space-y-2">
            <label className="flex items-center gap-2 p-2.5 rounded-xl border border-slate-200 cursor-pointer">
              <input
                type="radio"
                checked={persistConnection}
                onChange={() => setPersistConnection(true)}
              />
              <div>
                <div className="font-semibold text-navy-900">Save connection securely for future use</div>
                <div className="text-[11px] text-slate-500">Encrypted via SecretStore; non-secret metadata stored in PostgreSQL.</div>
              </div>
            </label>
            <label className="flex items-center gap-2 p-2.5 rounded-xl border border-slate-200 cursor-pointer">
              <input
                type="radio"
                checked={!persistConnection}
                onChange={() => setPersistConnection(false)}
              />
              <div>
                <div className="font-semibold text-navy-900">Session-only connection</div>
                <div className="text-[11px] text-slate-500">Held in protected server memory for this session only (never persisted to DB).</div>
              </div>
            </label>
          </div>

          {testResult && (
            <div className="p-3 rounded-xl border border-emerald-200 bg-emerald-50/70 space-y-1.5" data-testid="aws-test-result">
              <div className="font-bold text-emerald-900 flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                STS Verified: Account {testResult.account_id} ({testResult.overall_status})
              </div>
              <div className="font-mono text-[11px] text-slate-700 truncate">{testResult.arn}</div>
              <div className="flex flex-wrap gap-1 pt-1">
                {testResult.services.map((s) => (
                  <span
                    key={s.service}
                    className={`px-2 py-0.5 rounded border text-[10px] font-semibold ${
                      s.status === "Connected"
                        ? "bg-emerald-100 text-emerald-800 border-emerald-200"
                        : "bg-amber-50 text-amber-800 border-amber-200"
                    }`}
                  >
                    {s.service_name}: {s.status}
                  </span>
                ))}
              </div>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-end gap-2 pt-2">
            <button
              type="button"
              disabled={busy}
              onClick={handleTest}
              data-testid="aws-test-connection-btn"
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 font-semibold text-navy-900 disabled:opacity-50"
            >
              {busy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ShieldCheck className="w-3.5 h-3.5" />}
              Test Connection
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleConnectAndSave}
              data-testid="aws-connect-save-btn"
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-navy-950 hover:bg-navy-900 text-white font-semibold disabled:opacity-50"
            >
              {busy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              Connect and Save
            </button>
          </div>
        </div>
      )}

      {/* Footer nav */}
      <div className="flex items-center justify-between pt-3 border-t border-slate-100">
        <button
          type="button"
          onClick={step === 1 ? onCancel : () => setStep((s) => (s - 1) as 1 | 2 | 3 | 4)}
          className="px-3 py-1.5 rounded-lg text-slate-600 hover:bg-slate-100 font-semibold"
        >
          {step === 1 ? "Cancel" : "Back"}
        </button>
        {step < 4 && (
          <button
            type="button"
            disabled={!stepValid}
            onClick={() => setStep((s) => (s + 1) as 1 | 2 | 3 | 4)}
            data-testid="aws-wizard-next"
            className="px-4 py-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white font-semibold disabled:opacity-40"
          >
            Next
          </button>
        )}
      </div>
    </div>
  );
};

