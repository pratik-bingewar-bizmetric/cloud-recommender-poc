"use client";

import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  ShieldCheck,
  Terminal,
  X,
  XCircle,
} from "lucide-react";
import {
  saveDatabricksConnection,
  testDatabricksConnectionPayload,
  updateDatabricksCredentials,
} from "@/lib/api";
import type {
  DatabricksAuthMethod,
  DatabricksCloud,
  DatabricksConnection,
  DatabricksConnectionTestResponse,
} from "@/types";

interface DatabricksConnectionModalProps {
  isOpen: boolean;
  mode: "create" | "edit";
  existingConnection?: DatabricksConnection | null;
  onClose: () => void;
  onSaved: (saved: DatabricksConnection) => void;
}

export function DatabricksConnectionModal({
  isOpen,
  mode,
  existingConnection,
  onClose,
  onSaved,
}: DatabricksConnectionModalProps) {
  const [cloud, setCloud] = useState<DatabricksCloud>("aws");
  const [workspaceName, setWorkspaceName] = useState("");
  const [workspaceId, setWorkspaceId] = useState("");
  const [workspaceUrl, setWorkspaceUrl] = useState("");
  const [authMethod, setAuthMethod] = useState<DatabricksAuthMethod>("pat");
  const [profileName, setProfileName] = useState("aws-databricks-finops");
  const [patToken, setPatToken] = useState("");
  const [showToken, setShowToken] = useState(false);
  const [warehouseId, setWarehouseId] = useState("");
  const [savePreference, setSavePreference] = useState<"persistent" | "session">("persistent");

  const [testing, setTesting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [testResult, setTestResult] = useState<DatabricksConnectionTestResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen) {
      setPatToken("");
      setShowToken(false);
      setTestResult(null);
      setErrorMsg(null);
      return;
    }
    if (mode === "edit" && existingConnection) {
      setCloud(existingConnection.cloud);
      setWorkspaceName(existingConnection.workspace_name);
      setWorkspaceId(existingConnection.workspace_id);
      setWorkspaceUrl(existingConnection.workspace_url);
      setAuthMethod(existingConnection.auth_method === "pat" ? "pat" : "databricks-cli");
      setProfileName(existingConnection.profile_name || "");
      setWarehouseId(existingConnection.warehouse_id || "");
      setPatToken("");
      setTestResult(null);
      setErrorMsg(null);
    } else {
      setCloud("aws");
      setWorkspaceName("");
      setWorkspaceId("");
      setWorkspaceUrl("");
      setAuthMethod("pat");
      setProfileName("aws-databricks-finops");
      setWarehouseId("");
      setPatToken("");
      setTestResult(null);
      setErrorMsg(null);
    }
  }, [isOpen, mode, existingConnection]);

  if (!isOpen) return null;

  const handleTest = async () => {
    setErrorMsg(null);
    setTestResult(null);
    if (!workspaceUrl.trim()) {
      setErrorMsg("Workspace URL is required.");
      return;
    }
    if (authMethod === "pat" && !patToken.trim() && !(mode === "edit" && existingConnection?.has_stored_token)) {
      setErrorMsg("Enter a Personal Access Token (PAT) to test.");
      return;
    }
    if (authMethod === "databricks-cli" && !profileName.trim()) {
      setErrorMsg("Enter a Databricks CLI profile name to test.");
      return;
    }
    setTesting(true);
    try {
      const res = await testDatabricksConnectionPayload({
        connection_id: mode === "edit" ? existingConnection?.connection_id : undefined,
        workspace_id: workspaceId.trim() || undefined,
        workspace_name: workspaceName.trim() || undefined,
        workspace_url: workspaceUrl.trim(),
        cloud,
        auth_method: authMethod,
        profile_name: authMethod === "databricks-cli" ? profileName.trim() : undefined,
        warehouse_id: warehouseId.trim() || undefined,
        pat_token: authMethod === "pat" && patToken.trim() ? patToken.trim() : undefined,
      });
      setTestResult(res);
      if (!warehouseId.trim() && res.warehouses && res.warehouses.length > 0 && res.warehouses[0].warehouse_id) {
        setWarehouseId(res.warehouses[0].warehouse_id);
      }
      if (!res.success) {
        setErrorMsg(res.details);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Databricks connection test failed.");
    } finally {
      setTesting(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    if (!workspaceUrl.trim() || !workspaceId.trim() || !workspaceName.trim()) {
      setErrorMsg("Workspace name, ID, and HTTPS URL are required.");
      return;
    }
    if (authMethod === "pat" && !patToken.trim() && !(mode === "edit" && existingConnection?.has_stored_token)) {
      setErrorMsg("Enter a Personal Access Token (PAT) before saving.");
      return;
    }
    setSaving(true);
    try {
      let saved: DatabricksConnection;
      if (mode === "edit" && existingConnection) {
        saved = await updateDatabricksCredentials(existingConnection.connection_id, {
          auth_method: authMethod,
          profile_name: authMethod === "databricks-cli" ? profileName.trim() : undefined,
          pat_token: authMethod === "pat" ? patToken.trim() : undefined,
          warehouse_id: warehouseId.trim() || undefined,
          save_preference: savePreference,
        });
      } else {
        saved = await saveDatabricksConnection({
          workspace_id: workspaceId.trim(),
          workspace_name: workspaceName.trim(),
          workspace_url: workspaceUrl.trim(),
          cloud,
          auth_method: authMethod,
          profile_name: authMethod === "databricks-cli" ? profileName.trim() : undefined,
          pat_token: authMethod === "pat" ? patToken.trim() : undefined,
          warehouse_id: warehouseId.trim() || undefined,
          save_preference: savePreference,
        });
      }
      setPatToken("");
      onSaved(saved);
      onClose();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to save Databricks connection.");
    } finally {
      setSaving(false);
    }
  };

  const discoveredWarehouses = testResult?.warehouses || [];

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4"
      role="dialog"
      aria-modal="true"
      aria-label={mode === "edit" ? "Edit Databricks Credentials" : "Add Databricks Workspace"}
    >
      <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl w-full max-w-lg overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between bg-slate-50/70">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-orange-100 text-orange-700 flex items-center justify-center">
              <KeyRound className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900">
                {mode === "edit" ? "Edit Databricks Credentials" : "Connect Databricks Workspace"}
              </h3>
              <p className="text-[11px] text-slate-500">
                {mode === "edit"
                  ? "Replace PAT or switch auth method without losing historical billing or job runs."
                  : "Supports Personal Access Token (PAT) or local CLI OAuth."}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100 transition"
            aria-label="Close modal"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSave} className="p-5 space-y-4 max-h-[80vh] overflow-y-auto">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                Cloud Provider
              </label>
              <select
                value={cloud}
                disabled={mode === "edit"}
                onChange={(e) => setCloud(e.target.value as DatabricksCloud)}
                className="w-full px-3 py-2 rounded-lg border border-slate-200 text-xs bg-white disabled:bg-slate-50"
              >
                <option value="aws">AWS Databricks</option>
                <option value="azure">Azure Databricks</option>
                <option value="gcp">GCP Databricks</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                Workspace ID
              </label>
              <input
                type="text"
                value={workspaceId}
                disabled={mode === "edit"}
                onChange={(e) => setWorkspaceId(e.target.value)}
                placeholder="e.g. 2250283018608626"
                className="w-full px-3 py-2 rounded-lg border border-slate-200 text-xs font-mono disabled:bg-slate-50"
                required
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                Workspace Name
              </label>
              <input
                type="text"
                value={workspaceName}
                disabled={mode === "edit"}
                onChange={(e) => setWorkspaceName(e.target.value)}
                placeholder="AWS Databricks FinOps"
                className="w-full px-3 py-2 rounded-lg border border-slate-200 text-xs disabled:bg-slate-50"
                required
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                Workspace HTTPS URL
              </label>
              <input
                type="url"
                value={workspaceUrl}
                disabled={mode === "edit"}
                onChange={(e) => setWorkspaceUrl(e.target.value)}
                placeholder="https://dbc-....cloud.databricks.com"
                className="w-full px-3 py-2 rounded-lg border border-slate-200 text-xs font-mono disabled:bg-slate-50"
                required
              />
            </div>
          </div>

          <div>
            <label className="block text-[11px] font-semibold text-slate-700 mb-1.5">
              Authentication Method
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <button
                type="button"
                onClick={() => setAuthMethod("pat")}
                className={`p-2.5 rounded-lg border text-left transition flex items-start gap-2 ${
                  authMethod === "pat"
                    ? "border-blue-600 bg-blue-50/70 text-blue-900"
                    : "border-slate-200 hover:bg-slate-50 text-slate-700"
                }`}
              >
                <KeyRound className="w-4 h-4 shrink-0 mt-0.5" />
                <div>
                  <div className="text-xs font-bold">Personal Access Token</div>
                  <div className="text-[10px] opacity-80">Method B · Encrypted PAT</div>
                </div>
              </button>
              <button
                type="button"
                onClick={() => setAuthMethod("databricks-cli")}
                className={`p-2.5 rounded-lg border text-left transition flex items-start gap-2 ${
                  authMethod === "databricks-cli"
                    ? "border-blue-600 bg-blue-50/70 text-blue-900"
                    : "border-slate-200 hover:bg-slate-50 text-slate-700"
                }`}
              >
                <Terminal className="w-4 h-4 shrink-0 mt-0.5" />
                <div>
                  <div className="text-xs font-bold">CLI OAuth</div>
                  <div className="text-[10px] opacity-80">Method A · Local Dev</div>
                </div>
              </button>
              <button
                type="button"
                disabled
                title="Method C (Service Principal OAuth M2M) is reserved for DBX-FINOPS-04"
                className="p-2.5 rounded-lg border border-dashed border-slate-200 bg-slate-50/60 text-slate-400 text-left flex items-start gap-2 cursor-not-allowed opacity-75"
              >
                <ShieldCheck className="w-4 h-4 shrink-0 mt-0.5" />
                <div>
                  <div className="text-xs font-bold">Service Principal</div>
                  <div className="text-[10px]">Method C · Reserved</div>
                </div>
              </button>
            </div>
          </div>

          {authMethod === "pat" ? (
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                {mode === "edit" && existingConnection?.has_stored_token
                  ? "Replace Personal Access Token (PAT)"
                  : "Personal Access Token (PAT)"}
              </label>
              <div className="relative">
                <input
                  type={showToken ? "text" : "password"}
                  value={patToken}
                  onChange={(e) => setPatToken(e.target.value)}
                  placeholder="dapi..."
                  autoComplete="off"
                  spellCheck={false}
                  className="w-full pl-3 pr-9 py-2 rounded-lg border border-slate-200 text-xs font-mono"
                />
                <button
                  type="button"
                  onClick={() => setShowToken((v) => !v)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                  aria-label={showToken ? "Hide token" : "Show token"}
                >
                  {showToken ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
                </button>
              </div>
              <p className="text-[10px] text-slate-500 mt-1 flex items-center gap-1">
                <ShieldCheck className="w-3 h-3 text-emerald-600 shrink-0" />
                Encrypted with AES-256-GCM on the server; never logged or stored in browser storage.
              </p>
            </div>
          ) : (
            <div>
              <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                Databricks CLI Profile Name
              </label>
              <input
                type="text"
                value={profileName}
                onChange={(e) => setProfileName(e.target.value)}
                placeholder="aws-databricks-finops"
                className="w-full px-3 py-2 rounded-lg border border-slate-200 text-xs font-mono"
              />
            </div>
          )}

          <div>
            <label className="block text-[11px] font-semibold text-slate-700 mb-1">
              SQL Warehouse ID (Optional — discovered automatically on Test)
            </label>
            {discoveredWarehouses.length > 0 ? (
              <select
                value={warehouseId}
                onChange={(e) => setWarehouseId(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-200 text-xs bg-white font-mono"
              >
                {discoveredWarehouses.map((wh) => (
                  <option key={wh.warehouse_id || wh.name} value={wh.warehouse_id || ""}>
                    {wh.name || wh.warehouse_name || wh.warehouse_id} ({wh.warehouse_id}) —{" "}
                    {wh.state || "UNKNOWN"}
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                value={warehouseId}
                onChange={(e) => setWarehouseId(e.target.value)}
                placeholder="e.g. 49b83e4b7b4b75f2"
                className="w-full px-3 py-2 rounded-lg border border-slate-200 text-xs font-mono"
              />
            )}
          </div>

          <div className="flex items-center justify-between pt-1 text-[11px] text-slate-600">
            <span className="font-semibold">Credential Storage:</span>
            <div className="flex items-center gap-3">
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="radio"
                  name="dbx-save-pref"
                  checked={savePreference === "persistent"}
                  onChange={() => setSavePreference("persistent")}
                />
                <span>Encrypted PostgreSQL</span>
              </label>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="radio"
                  name="dbx-save-pref"
                  checked={savePreference === "session"}
                  onChange={() => setSavePreference("session")}
                />
                <span>Session-only</span>
              </label>
            </div>
          </div>

          {testResult?.success && (
            <div className="p-2.5 rounded-lg border border-emerald-200 bg-emerald-50 text-xs text-emerald-900 flex items-start gap-2">
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
              <div className="space-y-0.5">
                <div className="font-bold">
                  Connected as {testResult.current_user || "authenticated user"}
                </div>
                <div className="text-[11px] text-emerald-800">
                  {testResult.details}
                  {discoveredWarehouses.length > 0
                    ? ` Discovered ${discoveredWarehouses.length} warehouse(s) without starting compute.`
                    : ""}
                </div>
              </div>
            </div>
          )}

          {errorMsg && (
            <div className="p-2.5 rounded-lg border border-rose-200 bg-rose-50 text-xs text-rose-900 flex items-start gap-2">
              <XCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="pt-2 border-t border-slate-100 flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              disabled={testing || saving}
              className="px-3.5 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-600 text-xs font-semibold transition disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleTest}
              disabled={testing || saving}
              className="px-3.5 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 text-xs font-semibold flex items-center gap-1.5 transition disabled:opacity-50"
            >
              {testing && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>{testing ? "Testing..." : "Test Connection"}</span>
            </button>
            <button
              type="submit"
              disabled={saving || testing}
              className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold flex items-center gap-1.5 transition disabled:opacity-50"
            >
              {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              <span>
                {saving
                  ? "Saving..."
                  : mode === "edit"
                  ? "Update Credentials"
                  : "Save Connection"}
              </span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
