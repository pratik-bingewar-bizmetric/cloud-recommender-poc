"use client";

import { CloudProviderIcon } from "./shared/CloudProviderIcon";
import { AwsConnectionWizard } from "./AwsConnectionWizard";
import { ResourceStatusIndicator, ResourceStatus, toResourceStatus } from "./shared/ResourceStatusIndicator";
import { permissionHealth } from "@/lib/configurationSummary";
import React, { useState, useEffect, useCallback, useMemo } from "react";
import {
  CloudConnection,
  ConnectionValidationResponse,
  CreateConnectionRequest,
} from "@/types";
import {
  listConnections,
  validateConnection,
  createConnection,
  updateConnection,
  deleteConnection,
} from "@/lib/api";
import { describeConnectionError, type ConnectionErrorView } from "@/lib/authErrors";
import { formatDeterministicTime } from "@/lib/dateTimeFormat";
import {
  CheckCircle2,
  AlertCircle,
  Loader2,
  RefreshCw,
  ArrowLeft,
  Trash2,
  Edit3,
  Plus,
  Check,
  X,
  Copy,
} from "lucide-react";

interface ConnectCloudViewProps {
  onConnectionSelected: (
    connection: CloudConnection,
    validation?: ConnectionValidationResponse
  ) => void;
  onContinueToDemo?: () => void;
  onCancel?: () => void;
  currentActiveConnectionId?: string;
}

/**
 * Connection-card state. Authentication success alone is not health: a connected account whose
 * checked integrations are only partly available shows "Partially available", and a status the
 * app does not recognise stays "Unknown".
 */
function cardStatus(conn: CloudConnection): ResourceStatus {
  const base = toResourceStatus(conn.status);
  if (base === "connected" && permissionHealth(conn).state === "partial") return "partially_available";
  return base;
}

export const ConnectCloudView: React.FC<ConnectCloudViewProps> = ({
  onConnectionSelected,
  onCancel,
  currentActiveConnectionId = "",
}) => {
  const [connections, setConnections] = useState<CloudConnection[]>([]);
  const [activeConnectionId, setActiveConnectionId] = useState<string>(currentActiveConnectionId);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [fetchError, setFetchError] = useState<string | null>(null);

  // Top-Level Provider Filter: "all" | "azure" | "gcp" | "aws"
  const [providerFilter, setProviderFilter] = useState<"all" | "azure" | "gcp" | "aws">("all");

  // Reconnection / Probe states
  const [activeValidatingConnId, setActiveValidatingConnId] = useState<string | null>(null);
  const [validationStep, setValidationStep] = useState<
    "idle" | "connecting" | "validating" | "discovering" | "connected" | "failed"
  >("idle");
  const [validationResult, setValidationResult] =
    useState<ConnectionValidationResponse | null>(null);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [actionSuccessMessage, setActionSuccessMessage] = useState<string | null>(null);

  // Modal States
  const [disconnectModalConnection, setDisconnectModalConnection] =
    useState<CloudConnection | null>(null);
  const [editModalConnection, setEditModalConnection] =
    useState<CloudConnection | null>(null);
  const [isAddConnectionOpen, setIsAddConnectionOpen] = useState<boolean>(false);

  // Add Connection Form States
  const [addEcosystem, setAddEcosystem] = useState<"azure" | "gcp" | "aws">("azure");
  const [newConnName, setNewConnName] = useState<string>("");
  const [newScopeId, setNewScopeId] = useState<string>("");
  const [newTenantId, setNewTenantId] = useState<string>("");
  const [newAuthMethod, setNewAuthMethod] = useState<string>("service_principal");
  // AWS specific fields
  const [newAwsRegion, setNewAwsRegion] = useState<string>("eu-north-1");
  const [newAwsAuthMethod, setNewAwsAuthMethod] = useState<string>("access_keys");
  const [newAwsAccessKeyId, setNewAwsAccessKeyId] = useState<string>("");
  const [newAwsSecretAccessKey, setNewAwsSecretAccessKey] = useState<string>("");
  const [newAwsSessionToken, setNewAwsSessionToken] = useState<string>("");
  const [newAwsProfile, setNewAwsProfile] = useState<string>("finops-dev");
  const [newAwsRoleArn, setNewAwsRoleArn] = useState<string>("");
  const [newAwsExternalId, setNewAwsExternalId] = useState<string>("");
  // Service principal credentials. The secret lives only in this component's state and is
  // cleared after a successful save; non-secret fields are kept after a failed attempt.
  const [newClientId, setNewClientId] = useState<string>("");
  const [newClientSecret, setNewClientSecret] = useState<string>("");
  const [newDatabricksUrl, setNewDatabricksUrl] = useState<string>("");
  const [newFabricWorkspaceId, setNewFabricWorkspaceId] = useState<string>("");
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [formError, setFormError] = useState<ConnectionErrorView | null>(null);
  const [editNewSecret, setEditNewSecret] = useState<string>("");
  const [enableDatabricksIntegration, setEnableDatabricksIntegration] = useState<boolean>(true);
  const [enableFabricIntegration, setEnableFabricIntegration] = useState<boolean>(true);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [renewModalConnection, setRenewModalConnection] = useState<CloudConnection | null>(null);
  const [renewKeyId, setRenewKeyId] = useState("");
  const [renewSecret, setRenewSecret] = useState("");
  const [renewToken, setRenewToken] = useState("");
  const [renewSubmitting, setRenewSubmitting] = useState(false);
  const [renewError, setRenewError] = useState<string | null>(null);

  // Load existing connections from backend
  const refreshConnections = useCallback(async () => {
    setIsLoading(true);
    setFetchError(null);
    try {
      const serverConns = await listConnections();
      setConnections(serverConns || []);
    } catch (err) {
      // No offline fallback: an unreachable backend is shown as an error, never as seeded accounts.
      setConnections([]);
      setFetchError(
        err instanceof Error ? `Could not load cloud connections: ${err.message}` : "Could not load cloud connections."
      );
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshConnections();
  }, [refreshConnections]);

  useEffect(() => {
    if (currentActiveConnectionId) {
      setActiveConnectionId(currentActiveConnectionId);
    }
  }, [currentActiveConnectionId]);

  // Filter connections strictly by top-level ecosystem: "all" | "azure" | "gcp"
  const filteredConnections = useMemo(() => {
    if (providerFilter === "all") return connections;
    return connections.filter((c) => c.provider === providerFilter);
  }, [connections, providerFilter]);

  const copyToClipboard = (text: string, id: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  // 1. Select Account Action: validates metadata and routes directly to Configuration
  const handleSelectAccount = async (conn: CloudConnection) => {
    setActiveValidatingConnId(conn.id);
    setValidationError(null);
    setValidationStep("validating");

    try {
      const res = await validateConnection({
        connection_id: conn.id,
        provider: conn.provider,
        scope_id: conn.scope_id,
      });
      if (!res.success) {
        setValidationStep("failed");
        setConnections((prev) =>
          prev.map((item) =>
            item.id === conn.id ? { ...item, status: res.status || "auth_failed" } : item
          )
        );
        if (activeConnectionId === conn.id) {
          setActiveConnectionId("");
        }
        setValidationError(
          res.details
            ? `Validation failed: ${res.details}`
            : `Validation failed: connection status is ${res.status}.`
        );
        return;
      }
      setConnections((prev) =>
        prev.map((item) =>
          item.id === conn.id
            ? { ...item, status: "connected", last_verified_at: res.validated_at }
            : item
        )
      );
      setActiveConnectionId(conn.id);
      setValidationStep("connected");
      onConnectionSelected(
        { ...conn, status: "connected", last_verified_at: res.validated_at },
        res
      );
    } catch (err) {
      setValidationStep("failed");
      if (activeConnectionId === conn.id) {
        setActiveConnectionId("");
      }
      setValidationError(
        err instanceof Error ? `Validation failed: ${err.message}` : "Validation failed: backend unreachable."
      );
    }
  };

  // 1b. View Historical Data without requiring live credential validation
  const handleViewHistoricalData = (conn: CloudConnection) => {
    setValidationError(null);
    setActiveConnectionId(conn.id);
    onConnectionSelected(conn);
  };

  // 2. Reconnect / Verification Action
  const handleReconnect = async (conn: CloudConnection) => {
    setActiveValidatingConnId(conn.id);
    setValidationError(null);
    setValidationResult(null);

    setValidationStep("validating");

    try {
      const res = await validateConnection({
        connection_id: conn.id,
        provider: conn.provider,
        scope_id: conn.scope_id,
      });
      if (res.success === false) {
        throw new Error(res.details || "The backend could not verify access to this account.");
      }
      setValidationResult(res);
      setValidationStep("connected");
      setConnections((prev) =>
        prev.map((item) =>
          item.id === conn.id ? { ...item, status: "connected", last_verified_at: res.validated_at } : item
        )
      );
      if (conn.ownership === "owned") await refreshConnections();
      setActionSuccessMessage(`Account "${conn.name}" re-verified successfully.`);
      setTimeout(() => setActionSuccessMessage(null), 4000);
    } catch (err) {
      setValidationStep("failed");
      setValidationError(
        err instanceof Error ? `Verification failed: ${err.message}` : "Verification failed: backend unreachable."
      );
    }
  };

  // 3. Disconnect Action
  const confirmDisconnect = async () => {
    if (!disconnectModalConnection) return;
    const target = disconnectModalConnection;
    if (target.ownership === "owned") {
      try {
        await deleteConnection(target.id); // removes the connection AND its stored credential
      } catch (err) {
        const view = describeConnectionError(err);
        setValidationError(`${view.title}: ${view.message}`);
        setDisconnectModalConnection(null);
        return;
      }
    }
    setConnections((prev) => prev.filter((c) => c.id !== target.id));
    if (activeConnectionId === target.id) {
      const remaining = connections.filter((c) => c.id !== target.id);
      if (remaining.length > 0) {
        setActiveConnectionId(remaining[0].id);
      }
    }
    setDisconnectModalConnection(null);
    setActionSuccessMessage(`Cloud connection "${target.name}" deactivated.`);
    setTimeout(() => setActionSuccessMessage(null), 4000);
  };

  // 4. Edit Modal Save
  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editModalConnection) return;
    if (editModalConnection.ownership === "owned") {
      try {
        await updateConnection(editModalConnection.id, {
          name: editModalConnection.name,
          ...(editNewSecret ? { azure_client_secret: editNewSecret } : {}),
        });
        setEditNewSecret(""); // the secret is never kept after a successful save
        setEditModalConnection(null);
        await refreshConnections();
        setActionSuccessMessage("Connection updated and re-validated.");
        setTimeout(() => setActionSuccessMessage(null), 4000);
      } catch (err) {
        const view = describeConnectionError(err);
        setValidationError(`${view.title}: ${view.message}`);
      }
      return;
    }
    setConnections((prev) =>
      prev.map((c) => (c.id === editModalConnection.id ? editModalConnection : c))
    );
    setEditModalConnection(null);
    setActionSuccessMessage("Connection configuration updated successfully.");
    setTimeout(() => setActionSuccessMessage(null), 3000);
  };

  // 5. Add New Connection (Azure: service principal validated and saved encrypted by the backend)
  const GUID = /^[0-9a-fA-F]{8}-([0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$/;

  const resetAddForm = () => {
    setNewConnName("");
    setNewScopeId("");
    setNewTenantId("");
    setNewClientId("");
    setNewClientSecret("");
    setNewDatabricksUrl("");
    setNewFabricWorkspaceId("");
    setFormError(null);
  };

  const handleAddNewConnection = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);

    const isAzureSp = addEcosystem === "azure" && newAuthMethod === "service_principal";
    const missing: string[] = [];
    if (!newConnName.trim()) missing.push("Account name");
    if (!newScopeId.trim()) missing.push(addEcosystem === "azure" ? "Subscription ID" : (addEcosystem as string) === "aws" ? "AWS Account ID" : "Project ID");
    if (isAzureSp) {
      if (!GUID.test(newTenantId.trim())) missing.push("Tenant ID (GUID)");
      if (!GUID.test(newClientId.trim())) missing.push("Client ID (GUID)");
      if (!newClientSecret) missing.push("Client secret");
      if (addEcosystem === "azure" && !GUID.test(newScopeId.trim())) missing.push("Subscription ID (GUID)");
    }
    if ((addEcosystem as string) === "aws") {
      if (!/^\d{12}$/.test(newScopeId.trim())) missing.push("12-digit AWS Account ID");
      if (newAwsAuthMethod === "access_keys") {
        if (!newAwsAccessKeyId.trim()) missing.push("AWS Access Key ID");
        if (!newAwsSecretAccessKey) missing.push("AWS Secret Access Key");
      } else if (newAwsAuthMethod === "assume_role") {
        if (!newAwsRoleArn.trim()) missing.push("IAM Role ARN");
      }
    }
    if (missing.length > 0) {
      setFormError({
        kind: "validation",
        title: "Please complete the required fields",
        message: missing.join(", "),
        fields: missing,
      });
      return;
    }

    setIsSubmitting(true);
    try {
      const req: CreateConnectionRequest = {
        provider: addEcosystem,
        name: newConnName.trim(),
        scope_id: newScopeId.trim(),
        azure_tenant_id: newTenantId.trim() || undefined,
        ...(addEcosystem === "azure"
          ? {
              auth_method: newAuthMethod as CreateConnectionRequest["auth_method"],
              ...(isAzureSp
                ? { azure_client_id: newClientId.trim(), azure_client_secret: newClientSecret }
                : {}),
              ...(enableDatabricksIntegration && newDatabricksUrl.trim()
                ? { databricks_workspace_url: newDatabricksUrl.trim() }
                : {}),
              ...(enableFabricIntegration && newFabricWorkspaceId.trim()
                ? { fabric_workspace_id: newFabricWorkspaceId.trim() }
                : {}),
            }
          : {}),
        ...((addEcosystem as string) === "aws"
          ? {
              aws_account_id: newScopeId.trim(),
              aws_region: newAwsRegion.trim() || "eu-north-1",
              aws_auth_method: newAwsAuthMethod as CreateConnectionRequest["aws_auth_method"],
              aws_access_key_id: newAwsAccessKeyId.trim() || undefined,
              aws_secret_access_key: newAwsSecretAccessKey || undefined,
              aws_session_token: newAwsSessionToken.trim() || undefined,
              aws_profile: newAwsProfile.trim() || undefined,
              aws_role_arn: newAwsRoleArn.trim() || undefined,
              aws_external_id: newAwsExternalId.trim() || undefined,
            }
          : {}),
      };
      const created = await createConnection(req);
      setNewClientSecret(""); // clear the secret immediately after submission succeeded
      setNewAwsSecretAccessKey("");
      await refreshConnections();
      if (created?.id) setActiveConnectionId(created.id);
      setIsAddConnectionOpen(false);
      const summary = (created?.integrations ?? [])
        .map((i) => `${i.integration.replace(/_/g, " ")}: ${i.state.replace(/_/g, " ")}`)
        .join(" \u2022 ");
      setActionSuccessMessage(
        `Account "${newConnName}" connected and saved.${summary ? ` ${summary}.` : ""}`
      );
      setTimeout(() => setActionSuccessMessage(null), 8000);
      resetAddForm();
    } catch (err) {
      // Keep every non-secret field so the user can correct and retry; the secret is re-entered.
      setNewClientSecret("");
      setFormError(describeConnectionError(err));
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="space-y-6 pb-16 w-full">
      {/* Top Header Card — Clean Enterprise Branding */}
      <div className="app-card bg-white border border-slate-200 rounded-2xl p-6 shadow-2xs space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            {onCancel && (
              <button
                type="button"
                onClick={onCancel}
                className="p-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-600 hover:text-navy-900 transition shrink-0"
                title="Back to Configuration"
              >
                <ArrowLeft className="w-4 h-4" />
              </button>
            )}
            <div>
              <div className="flex items-center gap-2.5">
                <h1 className="text-xl font-bold text-navy-950 tracking-tight font-heading">
                  Cloud Connection Management
                </h1>
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 flex-wrap self-start sm:self-auto">
            {onCancel && (
              <button
                type="button"
                onClick={onCancel}
                className="px-3 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-semibold transition"
              >
                Back to Configuration
              </button>
            )}

            <button
              type="button"
              onClick={() => setIsAddConnectionOpen(true)}
              className="px-3.5 py-1.5 rounded-lg bg-brand-600 hover:bg-brand-700 text-white text-xs font-semibold flex items-center gap-1.5 transition shadow-2xs"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Add New Connection</span>
            </button>
          </div>
        </div>

        {/* Global Notifications */}
        {actionSuccessMessage && (
          <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-center gap-2 animate-in fade-in duration-200">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            <span>{actionSuccessMessage}</span>
          </div>
        )}
        {fetchError && (
          <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
            <span>{fetchError}</span>
          </div>
        )}

        {/* Redesigned Provider Filter Tabs — 3 Logical Categories Only */}
        <div className="border-t border-slate-100 pt-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 overflow-x-auto pb-1 text-xs">
            {[
              { id: "all" as const, label: "All Connections", count: connections.length },
              {
                id: "azure" as const,
                label: "Microsoft Azure",
                count: connections.filter((c) => c.provider === "azure").length,
              },
              {
                id: "aws" as const,
                label: "Amazon Web Services",
                count: connections.filter((c) => c.provider === "aws").length,
              },
              {
                id: "gcp" as const,
                label: "Google Cloud",
                count: connections.filter((c) => c.provider === "gcp").length,
              },
            ].map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setProviderFilter(tab.id)}
                className={`px-3 py-1.5 rounded-lg font-medium whitespace-nowrap transition flex items-center gap-1.5 ${
                  providerFilter === tab.id
                    ? "bg-navy-950 text-white font-semibold shadow-2xs"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200 hover:text-navy-900"
                }`}
              >
                <span>{tab.label}</span>
                <span
                  className={`text-[10px] px-1.5 py-0.2 rounded-full font-bold ${
                    providerFilter === tab.id ? "bg-white/20 text-white" : "bg-slate-200 text-slate-700"
                  }`}
                >
                  {tab.count}
                </span>
              </button>
            ))}
          </div>
          {isLoading && (
            <div className="flex items-center gap-1.5 text-xs text-slate-400 shrink-0">
              <Loader2 className="w-3.5 h-3.5 animate-spin text-brand-600" />
              <span>Syncing...</span>
            </div>
          )}
        </div>
      </div>

      {/* Validation / Probe Banner */}
      {activeValidatingConnId && validationStep !== "idle" && (
        <div className="p-4 rounded-xl bg-white border border-slate-200 shadow-sm space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              {validationStep === "failed" ? (
                <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />
              ) : validationStep === "connected" ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
              ) : (
                <Loader2 className="w-4 h-4 animate-spin text-brand-600 shrink-0" />
              )}
              <span className="font-bold text-xs text-navy-900">
                {validationStep === "failed"
                  ? `Cloud access probe failed for: ${activeValidatingConnId}`
                  : validationStep === "connected"
                  ? `Cloud access verified for: ${activeValidatingConnId}`
                  : `Verifying cloud access probe for: ${activeValidatingConnId}...`}
              </span>
            </div>
            {validationStep === "failed" && (
              <button
                type="button"
                onClick={() => {
                  setValidationStep("idle");
                  setActiveValidatingConnId(null);
                }}
                className="text-xs text-slate-500 hover:text-navy-900 font-semibold"
              >
                Dismiss
              </button>
            )}
          </div>

          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs py-2 border-y border-slate-100">
            <div className={`flex items-center gap-1.5 ${validationStep === "connecting" ? "text-brand-600 font-bold" : ["validating", "discovering", "connected"].includes(validationStep) ? "text-emerald-600 font-medium" : "text-slate-400"}`}>
              {validationStep === "connecting" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
              <span>1. Connecting</span>
            </div>
            <div className={`flex items-center gap-1.5 ${validationStep === "validating" ? "text-brand-600 font-bold" : ["discovering", "connected"].includes(validationStep) ? "text-emerald-600 font-medium" : "text-slate-400"}`}>
              {validationStep === "validating" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
              <span>2. Validating credentials</span>
            </div>
            <div className={`flex items-center gap-1.5 ${validationStep === "discovering" ? "text-brand-600 font-bold" : validationStep === "connected" ? "text-emerald-600 font-medium" : "text-slate-400"}`}>
              {validationStep === "discovering" ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
              <span>3. Discovering services</span>
            </div>
            <div className={`flex items-center gap-1.5 ${validationStep === "connected" ? "text-emerald-600 font-bold" : validationStep === "failed" ? "text-rose-600 font-bold" : "text-slate-400"}`}>
              {validationStep === "connected" ? <CheckCircle2 className="w-3.5 h-3.5" /> : validationStep === "failed" ? <AlertCircle className="w-3.5 h-3.5" /> : <div className="w-3.5 h-3.5 rounded-full border border-slate-300" />}
              <span>4. {validationStep === "failed" ? "Failed" : "Connected"}</span>
            </div>
          </div>

          {validationResult && (
            <div className="p-2.5 bg-emerald-50 border border-emerald-200 rounded-lg text-emerald-900 text-xs flex items-center justify-between">
              <span>{validationResult.details}</span>
              <span className="font-mono text-[11px] text-emerald-700 font-semibold">{validationResult.latency_ms}ms latency</span>
            </div>
          )}

          {validationError && (
            <div className="p-2.5 bg-rose-50 border border-rose-200 rounded-lg text-rose-800 text-xs flex items-center gap-1.5">
              <AlertCircle className="w-3.5 h-3.5 text-rose-600 shrink-0" />
              <span>{validationError}</span>
            </div>
          )}
        </div>
      )}

      {/* Account Cards Grid — Responsive full-width multi-column layout */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-4">
        {filteredConnections.map((conn) => {
          const isActive = conn.id === activeConnectionId;
          const isAzure = conn.provider === "azure";
          const isAws = conn.provider === "aws";
          const isValidatingThis = activeValidatingConnId === conn.id && validationStep !== "idle";

          return (
            <div
              key={conn.id}
              className={`rounded-2xl border transition bg-white flex flex-col justify-between shadow-xs overflow-hidden ${
                isActive
                  ? "border-teal-500 ring-1 ring-teal-500/30 bg-white"
                  : "border-slate-200 hover:border-slate-300"
              }`}
            >
              {/* Account Card Header */}
              <div className="p-4">
                <div className="flex items-start justify-between gap-3 pb-3 border-b border-slate-100">
                  <div className="flex items-center gap-3">
                    <CloudProviderIcon provider={isAzure ? "azure" : isAws ? "aws" : "gcp"} size="md" />
                    <div>
                      <h3 className="font-bold text-sm text-navy-950 flex items-center gap-2">
                        <span>{conn.name}</span>
                      </h3>
                      <div className="flex items-center gap-1.5 mt-0.5">
                        <span className="text-[11px] font-semibold text-slate-500">
                          {isAzure ? "Microsoft Azure" : isAws ? "Amazon Web Services" : "Google Cloud"}
                        </span>
                        <span className="text-slate-300">&bull;</span>
                        <span className="text-[11px] font-medium text-slate-400">
                          {conn.auth_method}
                        </span>
                      </div>
                      {conn.ownership === "owned" && (conn.integrations?.length ?? 0) > 0 && (
                        <div className="flex flex-wrap gap-1 mt-1.5" data-testid={`integrations-${conn.id}`}>
                          {conn.integrations!.map((i) => (
                            <span
                              key={i.integration}
                              title={i.message ?? undefined}
                              className={`px-1.5 py-0.5 rounded text-[10px] font-semibold border ${
                                i.state === "connected"
                                  ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                                  : i.state === "not_configured"
                                    ? "bg-slate-50 text-slate-500 border-slate-200"
                                    : "bg-amber-50 text-amber-800 border-amber-200"
                              }`}
                            >
                              {i.integration.replace(/_/g, " ")}: {i.state.replace(/_/g, " ")}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5 shrink-0" data-testid={`connection-state-${conn.id}`}>
                    {isValidatingThis && validationStep === "validating" ? (
                      <span className="inline-flex items-center gap-1 text-xs font-medium text-brand-700">
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        <span>Validating</span>
                      </span>
                    ) : isValidatingThis && validationStep === "failed" ? (
                      <ResourceStatusIndicator status="unhealthy" detail="Connection validation failed" />
                    ) : (
                      <ResourceStatusIndicator status={cardStatus(conn)} detail={permissionHealth(conn).detail} />
                    )}
                  </div>
                </div>

                {/* Account Identifiers (Subscription ID / Account ID / Project ID & Tenant ID) */}
                <div className="mt-3.5 space-y-1.5 text-xs font-mono p-3 rounded-xl bg-slate-50 border border-slate-100 text-[11px]">
                  <div className="flex justify-between items-center">
                    <span className="text-slate-500 font-sans">
                      {isAzure ? "Subscription ID:" : isAws ? "Account ID:" : "Project ID:"}
                    </span>
                    <div className="flex items-center gap-1">
                      <span className="font-semibold text-navy-900 truncate max-w-[200px]">
                        {conn.scope_id}
                      </span>
                      <button
                        type="button"
                        onClick={() => copyToClipboard(conn.scope_id, `${conn.id}-scope`)}
                        className="text-slate-400 hover:text-navy-900 p-0.5"
                        title={isAzure ? "Copy Subscription ID" : isAws ? "Copy Account ID" : "Copy Project ID"}
                        aria-label={isAzure ? "Copy Subscription ID" : isAws ? "Copy Account ID" : "Copy Project ID"}
                      >
                        {copiedId === `${conn.id}-scope` ? (
                          <Check className="w-3 h-3 text-emerald-600" />
                        ) : (
                          <Copy className="w-3 h-3" />
                        )}
                      </button>
                    </div>
                  </div>

                  {conn.tenant_or_org_id && (
                    <div className="flex justify-between items-center">
                      <span className="text-slate-500 font-sans">
                        {isAzure ? "Tenant ID:" : isAws ? "Region / Partition:" : "Organization ID:"}
                      </span>
                      <span className="font-semibold text-navy-900 truncate max-w-[200px]">
                        {conn.tenant_or_org_id}
                      </span>
                    </div>
                  )}

                  {conn.last_verified_at && (
                    <div className="flex justify-between items-center">
                      <span className="text-slate-500 font-sans">Last Verified:</span>
                      <span className="text-slate-500">
                        {formatDeterministicTime(conn.last_verified_at, { hour12: false })}
                      </span>
                    </div>
                  )}
                </div>

              </div>

              {/* Bottom Actions Row (Section 4: Select Account Navigation) */}
              <div className="p-4 bg-slate-50/80 border-t border-slate-100 flex items-center justify-between gap-3">
                <div className="flex items-center gap-1">
                  <button
                    type="button"
                    onClick={() => handleReconnect(conn)}
                    disabled={isValidatingThis}
                    className="p-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-600 text-xs font-semibold flex items-center gap-1 transition shadow-2xs"
                    title="Re-verify credentials & refresh scopes"
                  >
                    <RefreshCw className={`w-3.5 h-3.5 ${isValidatingThis ? "animate-spin text-brand-600" : ""}`} />
                    <span className="hidden sm:inline">Reconnect</span>
                  </button>

                  {(conn.provider === "aws" || conn.provider === "azure") && (
                    <button
                      type="button"
                      data-testid={`renew-conn-${conn.id}`}
                      onClick={() => {
                        setRenewModalConnection(conn);
                        setRenewKeyId("");
                        setRenewSecret("");
                        setRenewToken("");
                        setRenewError(null);
                      }}
                      className="p-1.5 rounded-lg border border-blue-200 bg-blue-50/70 hover:bg-blue-100 text-blue-800 text-xs font-semibold flex items-center gap-1 transition shadow-2xs"
                      title="Renew credentials in-place without changing connection UUID"
                    >
                      <RefreshCw className="w-3.5 h-3.5" />
                      <span className="hidden sm:inline">Renew</span>
                    </button>
                  )}

                  <button
                    type="button"
                    onClick={() => setEditModalConnection(conn)}
                    className="p-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-600 text-xs font-semibold flex items-center gap-1 transition shadow-2xs"
                    title="Edit connection settings"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                    <span className="hidden sm:inline">Edit</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => setDisconnectModalConnection(conn)}
                    className="p-1.5 rounded-lg border border-rose-200 bg-white hover:bg-rose-50 text-rose-600 text-xs font-semibold flex items-center gap-1 transition shadow-2xs"
                    title="Remove connection"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>

                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    data-testid={`historical-conn-${conn.id}`}
                    onClick={() => handleViewHistoricalData(conn)}
                    className="px-2.5 py-2 rounded-xl border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 font-semibold text-xs transition shadow-2xs"
                    title="View Historical Data (read-only persisted billing & telemetry)"
                  >
                    Historical
                  </button>
                  <button
                    type="button"
                    onClick={() => handleSelectAccount(conn)}
                    className={`px-4 py-2 rounded-xl font-bold text-xs transition shadow-2xs flex items-center gap-1.5 ${
                      isActive
                        ? "bg-emerald-600 hover:bg-emerald-700 text-white"
                        : "bg-navy-950 hover:bg-navy-900 text-white"
                    }`}
                  >
                    {isActive ? (
                      <>
                        <Check className="w-4 h-4" />
                        <span>Configured Scope &rarr;</span>
                      </>
                    ) : (
                      <>
                        <span>Select Account &rarr;</span>
                      </>
                    )}
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* MODAL 1: DISCONNECT CONFIRMATION */}
      {renewModalConnection && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-950/60 backdrop-blur-xs p-4">
          <div className="bg-white rounded-2xl border border-slate-200 max-w-md w-full p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-100 pb-3">
              <div>
                <h3 className="font-bold text-sm text-navy-950">
                  Renew Credentials &mdash; {renewModalConnection.name}
                </h3>
                <p className="text-[11px] text-slate-500 font-mono">
                  UUID: {renewModalConnection.id} &bull; Scope: {renewModalConnection.scope_id}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setRenewModalConnection(null)}
                className="text-slate-400 hover:text-slate-700"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            {renewError && (
              <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800">
                {renewError}
              </div>
            )}
            <div className="space-y-3 text-xs">
              <div>
                <label className="block font-bold text-slate-700 mb-1">
                  {renewModalConnection.provider === "aws" ? "New Access Key ID" : "Client ID (optional if unchanged)"}
                </label>
                <input
                  type="text"
                  value={renewKeyId}
                  onChange={(e) => setRenewKeyId(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 text-xs font-mono"
                />
              </div>
              <div>
                <label className="block font-bold text-slate-700 mb-1">
                  {renewModalConnection.provider === "aws" ? "New Secret Access Key" : "New Client Secret"}
                </label>
                <input
                  type="password"
                  value={renewSecret}
                  onChange={(e) => setRenewSecret(e.target.value)}
                  className="w-full px-3 py-2 rounded-xl border border-slate-200 text-xs font-mono"
                />
              </div>
              {renewModalConnection.provider === "aws" && (
                <div>
                  <label className="block font-bold text-slate-700 mb-1">
                    Session Token (optional for temporary STS credentials)
                  </label>
                  <input
                    type="password"
                    value={renewToken}
                    onChange={(e) => setRenewToken(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-slate-200 text-xs font-mono"
                  />
                </div>
              )}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setRenewModalConnection(null)}
                className="px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-semibold text-slate-700"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={renewSubmitting || !renewSecret}
                onClick={async () => {
                  setRenewSubmitting(true);
                  setRenewError(null);
                  try {
                    const base = process.env.NEXT_PUBLIC_API_BASE_URL || "";
                    const csrfM =
                      typeof document !== "undefined"
                        ? document.cookie.match(/(?:^|;\s*)finops_csrf=([^;]+)/)
                        : null;
                    const body =
                      renewModalConnection.provider === "aws"
                        ? {
                            aws_access_key_id: renewKeyId,
                            aws_secret_access_key: renewSecret,
                            aws_session_token: renewToken || null,
                          }
                        : {
                            azure_client_id: renewKeyId || undefined,
                            azure_client_secret: renewSecret,
                          };
                    const res = await fetch(
                      `${base}/api/v1/connections/${encodeURIComponent(renewModalConnection.id)}/renew`,
                      {
                        method: "POST",
                        credentials: "include",
                        headers: {
                          "Content-Type": "application/json",
                          ...(csrfM ? { "X-CSRF-Token": decodeURIComponent(csrfM[1]) } : {}),
                        },
                        body: JSON.stringify(body),
                      }
                    );
                    const data = await res.json().catch(() => ({}));
                    if (!res.ok) {
                      throw new Error(data?.detail?.message || "Credential renewal failed.");
                    }
                    setRenewSecret("");
                    setRenewToken("");
                    setRenewModalConnection(null);
                    await refreshConnections();
                  } catch (err) {
                    setRenewError((err as Error).message);
                  } finally {
                    setRenewSubmitting(false);
                  }
                }}
                className="px-4 py-1.5 rounded-xl bg-navy-900 text-white text-xs font-bold disabled:opacity-50"
              >
                {renewSubmitting ? "Validating..." : "Validate & Renew"}
              </button>
            </div>
          </div>
        </div>
      )}

      {disconnectModalConnection && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-950/60 backdrop-blur-xs p-4 animate-in fade-in duration-150">
          <div className="bg-white rounded-2xl border border-slate-200 max-w-md w-full p-6 shadow-2xl space-y-4">
            <div className="flex items-center gap-3 pb-3 border-b border-slate-100">
              <div className="w-10 h-10 rounded-xl bg-rose-50 text-rose-600 flex items-center justify-center shrink-0">
                <AlertCircle className="w-5 h-5" />
              </div>
              <div>
                <h3 className="font-bold text-sm text-navy-950 font-heading">
                  Disconnect Cloud Account
                </h3>
                <p className="text-xs text-slate-500">
                  Confirm deactivating this cloud account from the FinOps Platform
                </p>
              </div>
            </div>

            <div className="space-y-2 text-xs">
              <p className="text-slate-700 leading-relaxed">
                Are you sure you want to disconnect{" "}
                <strong className="text-navy-900">{disconnectModalConnection.name}</strong> (
                <code className="font-mono text-slate-600">{disconnectModalConnection.scope_id}</code>)?
              </p>
              <div className="p-3 bg-slate-50 rounded-lg text-slate-500 text-[11px] space-y-1 border border-slate-100">
                <p>&bull; Active monitoring and live telemetry will be paused for this account.</p>
                <p>&bull; Historical telemetry cache remains securely preserved in offline storage.</p>
                <p>&bull; Zero changes will be made to real cloud infrastructure.</p>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setDisconnectModalConnection(null)}
                className="px-3.5 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 font-semibold text-xs transition"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={confirmDisconnect}
                className="px-4 py-2 rounded-lg bg-rose-600 hover:bg-rose-700 text-white font-bold text-xs transition shadow-2xs"
              >
                Confirm Disconnect
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 2: EDIT CONNECTION SETTINGS */}
      {editModalConnection && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-navy-950/60 backdrop-blur-xs p-4 animate-in fade-in duration-150">
          <div className="bg-white rounded-2xl border border-slate-200 max-w-lg w-full p-6 shadow-2xl space-y-4">
            <div className="flex justify-between items-center pb-3 border-b border-slate-100">
              <div className="flex items-center gap-2">
                <Edit3 className="w-4 h-4 text-brand-600" />
                <h3 className="font-bold text-sm text-navy-950 font-heading">
                  Edit Cloud Account Settings
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setEditModalConnection(null)}
                className="text-slate-400 hover:text-slate-600 p-1"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form onSubmit={handleSaveEdit} className="space-y-3 text-xs">
              <div>
                <label className="block font-semibold text-navy-900 mb-1">
                  Account Display Name
                </label>
                <input
                  type="text"
                  value={editModalConnection.name}
                  onChange={(e) =>
                    setEditModalConnection({
                      ...editModalConnection,
                      name: e.target.value,
                    })
                  }
                  className="w-full px-3 py-1.5 border border-slate-200 rounded-lg text-xs focus:ring-1 focus:ring-brand-500 focus:outline-none"
                  required
                />
              </div>

              <div>
                <label className="block font-semibold text-navy-900 mb-1">
                  Subscription / Scope ID (Read-Only)
                </label>
                <input
                  type="text"
                  value={editModalConnection.scope_id}
                  disabled
                  className="w-full px-3 py-1.5 border border-slate-200 rounded-lg text-xs bg-slate-50 text-slate-500 font-mono"
                />
              </div>

              <div>
                <label className="block font-semibold text-navy-900 mb-1">
                  Tenant / Organization ID
                </label>
                <input
                  type="text"
                  value={editModalConnection.tenant_or_org_id || ""}
                  onChange={(e) =>
                    setEditModalConnection({
                      ...editModalConnection,
                      tenant_or_org_id: e.target.value,
                    })
                  }
                  placeholder="e.g. fe82a67c-faa7-4d9a-bbfa-7d25b7047b41"
                  className="w-full px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                />
              </div>

              <div>
                <label className="block font-semibold text-navy-900 mb-1">
                  Authentication Method
                </label>
                <select
                  value={editModalConnection.auth_method}
                  onChange={(e) =>
                    setEditModalConnection({
                      ...editModalConnection,
                      auth_method: e.target.value,
                    })
                  }
                  className="w-full px-3 py-1.5 border border-slate-200 rounded-lg text-xs bg-white focus:ring-1 focus:ring-brand-500 focus:outline-none"
                >
                  <option value="Azure CLI Credentials">Azure CLI Credentials (Interactive / Dev)</option>
                  <option value="Service Principal (OAuth2)">Service Principal (Read-Only Client Secret)</option>
                  <option value="Managed Identity">Azure Managed Identity (Production App Service)</option>
                  <option value="GCP Service Account">GCP Service Account Key</option>
                </select>
              </div>

              {editModalConnection.ownership === "owned" && (
                <div>
                  <label className="block font-semibold text-navy-900 mb-1">
                    New client secret <span className="text-slate-400">(leave blank to keep the current one)</span>
                  </label>
                  <input
                    type="password"
                    value={editNewSecret}
                    onChange={(e) => setEditNewSecret(e.target.value)}
                    autoComplete="new-password"
                    spellCheck={false}
                    className="w-full px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                  />
                  <p className="text-[11px] text-slate-500 mt-1">
                    A new secret is validated with Azure before it replaces the stored one.
                  </p>
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setEditModalConnection(null)}
                  className="px-3.5 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 font-semibold text-xs transition"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 text-white font-bold text-xs transition shadow-2xs"
                >
                  Save Changes
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* MODAL 3: ADD NEW CONNECTION — Section 8: Ecosystem First Flow */}
      {isAddConnectionOpen && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-navy-950/60 backdrop-blur-xs p-0 sm:p-4 animate-in fade-in duration-150">
          <div className="bg-white rounded-t-2xl sm:rounded-2xl border border-slate-200 max-w-lg w-full p-4 sm:p-6 pb-safe shadow-2xl space-y-4 max-h-[92dvh] sm:max-h-[90dvh] overflow-y-auto">
            <div className="flex justify-between items-center pb-3 border-b border-slate-100">
              <div className="flex items-center gap-2">
                <Plus className="w-4 h-4 text-brand-600" />
                <h3 className="font-bold text-sm text-navy-950 font-heading">
                  Add New Cloud Connection
                </h3>
              </div>
              <button
                type="button"
                onClick={() => setIsAddConnectionOpen(false)}
                aria-label="Close add connection modal"
                className="text-slate-400 hover:text-slate-600 min-w-[44px] min-h-[44px] flex items-center justify-center rounded-lg"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Ecosystem Selection Step: Microsoft Azure vs Google Cloud */}
            <div>
              <label className="block text-xs font-bold text-slate-700 uppercase tracking-wider mb-1.5">
                1. Select Cloud Ecosystem
              </label>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 text-xs">
                <button
                  type="button"
                  onClick={() => {
                    setAddEcosystem("azure");
                    setNewAuthMethod("Azure CLI Credentials");
                  }}
                  className={`p-3 rounded-xl border flex items-center gap-2.5 transition text-left ${
                    addEcosystem === "azure"
                      ? "border-blue-500 bg-blue-50/50 text-blue-900 font-bold ring-2 ring-blue-500/20"
                      : "border-slate-200 hover:border-slate-300 text-slate-700"
                  }`}
                >
                  <div className="w-8 h-8 rounded-lg bg-blue-600 text-white flex items-center justify-center font-bold text-xs shrink-0">
                    Az
                  </div>
                  <div>
                    <div className="font-bold text-xs">Azure</div>
                    <div className="text-[10px] text-slate-500">ARM, Databricks</div>
                  </div>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setAddEcosystem("aws");
                    setNewAuthMethod("access_keys");
                    setNewAwsAuthMethod("access_keys");
                  }}
                  className={`p-3 rounded-xl border flex items-center gap-2.5 transition text-left ${
                    (addEcosystem as string) === "aws"
                      ? "border-orange-500 bg-orange-50/50 text-orange-900 font-bold ring-2 ring-orange-500/20"
                      : "border-slate-200 hover:border-slate-300 text-slate-700"
                  }`}
                >
                  <div className="w-8 h-8 rounded-lg bg-orange-500 text-white flex items-center justify-center font-bold text-xs shrink-0">
                    AWS
                  </div>
                  <div>
                    <div className="font-bold text-xs">AWS</div>
                    <div className="text-[10px] text-slate-500">EC2, S3, RDS</div>
                  </div>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setAddEcosystem("gcp");
                    setNewAuthMethod("GCP Service Account");
                  }}
                  className={`p-3 rounded-xl border flex items-center gap-2.5 transition text-left ${
                    addEcosystem === "gcp"
                      ? "border-amber-500 bg-amber-50/50 text-amber-900 font-bold ring-2 ring-amber-500/20"
                      : "border-slate-200 hover:border-slate-300 text-slate-700"
                  }`}
                >
                  <div className="w-8 h-8 rounded-lg bg-amber-600 text-white flex items-center justify-center font-bold text-xs shrink-0">
                    GCP
                  </div>
                  <div>
                    <div className="font-bold text-xs">Google Cloud</div>
                    <div className="text-[10px] text-slate-500">Projects, BigQuery</div>
                  </div>
                </button>
              </div>
            </div>

            {addEcosystem === "aws" ? (
              <AwsConnectionWizard
                onCancel={() => setIsAddConnectionOpen(false)}
                onSuccess={() => {
                  setIsAddConnectionOpen(false);
                  void refreshConnections();
                }}
              />
            ) : (
            <form onSubmit={handleAddNewConnection} className="space-y-3.5 text-xs">
              <div>
                <label className="block font-semibold text-navy-900 mb-1">
                  Account Name
                </label>
                <input
                  type="text"
                  value={newConnName}
                  onChange={(e) => setNewConnName(e.target.value)}
                  placeholder={
                    addEcosystem === "azure"
                      ? "e.g. Azure Enterprise Production Subscription"
                      : "e.g. Smart Expense GCP Production Project"
                  }
                  className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs focus:ring-1 focus:ring-brand-500 focus:outline-none"
                  required
                />
              </div>

              <div>
                <label className="block font-semibold text-navy-900 mb-1">
                  {addEcosystem === "azure" ? "Azure Subscription ID" : (addEcosystem as string) === "aws" ? "AWS Account ID (12 Digits)" : "GCP Project ID"}
                </label>
                <input
                  type="text"
                  value={newScopeId}
                  onChange={(e) => setNewScopeId(e.target.value)}
                  placeholder={
                    addEcosystem === "azure"
                      ? "Azure subscription ID (GUID)"
                      : (addEcosystem as string) === "aws"
                        ? "e.g. 435305479688"
                        : "e.g. smart-expense-prod-8812"
                  }
                  className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                  required
                />
              </div>

              {(addEcosystem as string) === "aws" ? (
                <div>
                  <label className="block font-semibold text-navy-900 mb-1">
                    Default Region
                  </label>
                  <input
                    type="text"
                    value={newAwsRegion}
                    onChange={(e) => setNewAwsRegion(e.target.value)}
                    placeholder="e.g. eu-north-1 or us-east-1"
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                  />
                </div>
              ) : (
                <div>
                  <label className="block font-semibold text-navy-900 mb-1">
                    {addEcosystem === "azure" ? "Azure Tenant ID" : "GCP Organization ID (Optional)"}
                  </label>
                  <input
                    type="text"
                    value={newTenantId}
                    onChange={(e) => setNewTenantId(e.target.value)}
                    placeholder={
                      addEcosystem === "azure"
                        ? "e.g. fe82a67c-faa7-4d9a-bbfa-7d25b7047b41"
                        : "e.g. organizations/44910293817"
                    }
                    className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                  />
                </div>
              )}

              <div>
                <label className="block font-semibold text-navy-900 mb-1">
                  Authentication Method
                </label>
                <select
                  value={(addEcosystem as string) === "aws" ? newAwsAuthMethod : newAuthMethod}
                  onChange={(e) => {
                    if ((addEcosystem as string) === "aws") {
                      setNewAwsAuthMethod(e.target.value);
                    } else {
                      setNewAuthMethod(e.target.value);
                    }
                  }}
                  className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs bg-white focus:ring-1 focus:ring-brand-500 focus:outline-none font-medium"
                >
                  {addEcosystem === "azure" ? (
                    <>
                      <option value="service_principal">Service Principal (recommended; works everywhere)</option>
                      <option value="azure_cli">Azure CLI (local development only)</option>
                      <option value="managed_identity">Managed Identity (Azure-hosted backend only)</option>
                    </>
                  ) : (addEcosystem as string) === "aws" ? (
                    <>
                      <option value="access_keys">AWS Access Keys (Temporary / Reader IAM User)</option>
                      <option value="profile">Local AWS CLI Profile (~/.aws/credentials)</option>
                      <option value="assume_role">IAM Role Assumption (STS AssumeRole)</option>
                    </>
                  ) : (
                    <>
                      <option value="GCP Service Account">GCP Service Account (JSON Key Reader)</option>
                      <option value="gcloud CLI Auth">Google Cloud CLI Auth</option>
                    </>
                  )}
                </select>
              </div>

              {(addEcosystem as string) === "aws" && newAwsAuthMethod === "access_keys" && (
                <div className="space-y-3 p-3 rounded-xl border border-orange-100 bg-orange-50/40">
                  <p className="text-[11px] text-slate-600">
                    Use read-only IAM access keys. All credentials are encrypted using AES-256-GCM at rest.
                  </p>
                  <div>
                    <label className="block font-semibold text-navy-900 mb-1">
                      Access Key ID <span className="text-rose-600">*</span>
                    </label>
                    <input
                      type="text"
                      value={newAwsAccessKeyId}
                      onChange={(e) => setNewAwsAccessKeyId(e.target.value)}
                      placeholder="e.g. AKIA..."
                      autoComplete="off"
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-navy-900 mb-1">
                      Secret Access Key <span className="text-rose-600">*</span>
                    </label>
                    <input
                      type="password"
                      value={newAwsSecretAccessKey}
                      onChange={(e) => setNewAwsSecretAccessKey(e.target.value)}
                      placeholder="Secret access key value"
                      autoComplete="new-password"
                      spellCheck={false}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-navy-900 mb-1">
                      Session Token (Optional)
                    </label>
                    <input
                      type="password"
                      value={newAwsSessionToken}
                      onChange={(e) => setNewAwsSessionToken(e.target.value)}
                      placeholder="Required only for temporary STS session credentials"
                      autoComplete="off"
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                    />
                  </div>
                </div>
              )}

              {(addEcosystem as string) === "aws" && newAwsAuthMethod === "profile" && (
                <div className="space-y-3 p-3 rounded-xl border border-orange-100 bg-orange-50/40">
                  <p className="text-[11px] text-slate-600">
                    Uses local AWS credentials from <code>~/.aws/credentials</code>.
                  </p>
                  <div>
                    <label className="block font-semibold text-navy-900 mb-1">
                      Profile Name
                    </label>
                    <input
                      type="text"
                      value={newAwsProfile}
                      onChange={(e) => setNewAwsProfile(e.target.value)}
                      placeholder="finops-dev or default"
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                    />
                  </div>
                </div>
              )}

              {(addEcosystem as string) === "aws" && newAwsAuthMethod === "assume_role" && (
                <div className="space-y-3 p-3 rounded-xl border border-orange-100 bg-orange-50/40">
                  <div>
                    <label className="block font-semibold text-navy-900 mb-1">
                      IAM Role ARN <span className="text-rose-600">*</span>
                    </label>
                    <input
                      type="text"
                      value={newAwsRoleArn}
                      onChange={(e) => setNewAwsRoleArn(e.target.value)}
                      placeholder="arn:aws:iam::435305479688:role/finops-reader"
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-navy-900 mb-1">
                      External ID (Optional)
                    </label>
                    <input
                      type="text"
                      value={newAwsExternalId}
                      onChange={(e) => setNewAwsExternalId(e.target.value)}
                      placeholder="STS AssumeRole External ID"
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                    />
                  </div>
                </div>
              )}

              {addEcosystem === "azure" && newAuthMethod === "service_principal" && (
                <div className="space-y-3 p-3 rounded-xl border border-blue-100 bg-blue-50/40">
                  <p className="text-[11px] text-slate-600">
                    Use a service principal with read-only roles (Reader, Cost Management Reader, Monitoring Reader).
                    The secret is sent once over HTTPS, stored <strong>encrypted</strong>, and never shown again.
                  </p>
                  <div>
                    <label className="block font-semibold text-navy-900 mb-1">
                      Client ID <span className="text-rose-600">*</span>
                    </label>
                    <input
                      type="text"
                      value={newClientId}
                      onChange={(e) => setNewClientId(e.target.value)}
                      placeholder="Application (client) ID (GUID)"
                      autoComplete="off"
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="block font-semibold text-navy-900 mb-1">
                      Client Secret <span className="text-rose-600">*</span>
                    </label>
                    <input
                      type="password"
                      value={newClientSecret}
                      onChange={(e) => setNewClientSecret(e.target.value)}
                      placeholder="Client secret value"
                      autoComplete="new-password"
                      spellCheck={false}
                      className="w-full px-3 py-2 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                    />
                  </div>
                </div>
              )}
              {addEcosystem === "azure" && newAuthMethod === "azure_cli" && (
                <p className="text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded-lg p-2">
                  Azure CLI authentication uses the signed-in CLI session of the machine running the backend.
                  It is available only in local development and is never used as a fallback.
                </p>
              )}
              {addEcosystem === "azure" && newAuthMethod === "managed_identity" && (
                <p className="text-[11px] text-slate-700 bg-slate-50 border border-slate-200 rounded-lg p-2">
                  Managed Identity uses the identity assigned to the Azure-hosted backend. Grant that identity
                  read-only roles on the subscription.
                </p>
              )}

              {/* Service Integrations Configuration for Azure */}
              {addEcosystem === "azure" && (
                <div className="p-3 bg-slate-50 rounded-xl border border-slate-200 space-y-2">
                  <span className="block text-[11px] font-bold text-slate-700 uppercase tracking-wider">
                    Enable Azure Ecosystem Service Integrations
                  </span>
                  <div className="space-y-1.5">
                    <label className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={true}
                        disabled
                        className="rounded text-brand-600 focus:ring-brand-500"
                      />
                      <span className="font-semibold text-slate-800">
                        Azure Resource Manager (Core Inventory &amp; Cost API)
                      </span>
                    </label>

                    <label className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={enableDatabricksIntegration}
                        onChange={(e) => setEnableDatabricksIntegration(e.target.checked)}
                        className="rounded text-brand-600 focus:ring-brand-500"
                      />
                      <span className="font-semibold text-slate-800">
                        Azure Databricks Integration (Workspaces &amp; System Tables)
                      </span>
                    </label>

                    <label className="flex items-center gap-2 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={enableFabricIntegration}
                        onChange={(e) => setEnableFabricIntegration(e.target.checked)}
                        className="rounded text-brand-600 focus:ring-brand-500"
                      />
                      <span className="font-semibold text-slate-800">
                        Microsoft Fabric Integration (FinOps Lakehouse &amp; Capacities)
                      </span>
                    </label>
                    {enableDatabricksIntegration && (
                      <input
                        type="text"
                        value={newDatabricksUrl}
                        onChange={(e) => setNewDatabricksUrl(e.target.value)}
                        placeholder="Databricks workspace URL (optional) https://adb-....azuredatabricks.net"
                        className="w-full px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono"
                      />
                    )}
                    {enableFabricIntegration && (
                      <input
                        type="text"
                        value={newFabricWorkspaceId}
                        onChange={(e) => setNewFabricWorkspaceId(e.target.value)}
                        placeholder="Fabric workspace ID (optional GUID)"
                        className="w-full px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono"
                      />
                    )}
                  </div>
                </div>
              )}

              {formError && (
                <div
                  role="alert"
                  data-testid="connection-form-error"
                  className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-[11px] text-rose-800 space-y-0.5"
                >
                  <div className="font-bold">{formError.title}</div>
                  <div>{formError.message}</div>
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setIsAddConnectionOpen(false)}
                  className="px-3.5 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 font-semibold text-xs transition"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="px-4 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 disabled:opacity-60 text-white font-bold text-xs transition shadow-2xs"
                >
                  {isSubmitting ? "Validating\u2026" : "Validate \u0026 Connect Account"}
                </button>
              </div>
            </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
