"use client";

import { CloudProviderIcon } from "./shared/CloudProviderIcon";
import { AwsConnectionWizard } from "./AwsConnectionWizard";
import { CustomerOnboardingWizard } from "./CustomerOnboardingWizard";
import { DatabricksConnectionModal } from "./DatabricksConnectionModal";
import { ResourceStatusIndicator, ResourceStatus, toResourceStatus } from "./shared/ResourceStatusIndicator";
import { permissionHealth } from "@/lib/configurationSummary";
import { RefreshButton } from "@/components/shared/RefreshControls";
import { useRefreshManager } from "@/lib/refreshCoordinator";
import React, { useState, useEffect, useCallback, useMemo } from "react";
import {
  CloudConnection,
  ConnectionValidationResponse,
  CreateConnectionRequest,
  DatabricksConnection,
} from "@/types";
import {
  listConnections,
  listDatabricksConnections,
  testDatabricksConnection,
  refreshWorkspaceDiscovery,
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
  ArrowLeft,
  Trash2,
  Edit3,
  Plus,
  Shield,
  Check,
  X,
  Copy,
  KeyRound,
  RefreshCw,
  Activity,
} from "lucide-react";

interface ConnectCloudViewProps {
  onConnectionSelected: (
    connection: CloudConnection,
    validation?: ConnectionValidationResponse
  ) => void;
  onDatabricksSelected?: (workspace: DatabricksConnection) => void;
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
  onDatabricksSelected,
  onCancel,
  currentActiveConnectionId = "",
}) => {
  const [connections, setConnections] = useState<CloudConnection[]>([]);
  const [activeConnectionId, setActiveConnectionId] = useState<string>(currentActiveConnectionId);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [fetchError, setFetchError] = useState<string | null>(null);

  // Top-Level Provider Filter: "all" | "azure" | "gcp" | "aws"
  const [providerFilter, setProviderFilter] = useState<
    "all" | "azure" | "gcp" | "aws" | "aws_databricks" | "azure_databricks"
  >("all");
  const [databricksConnections, setDatabricksConnections] = useState<DatabricksConnection[]>([]);
  const [dbxModalOpen, setDbxModalOpen] = useState<boolean>(false);
  const [dbxModalMode, setDbxModalMode] = useState<"create" | "edit">("edit");
  const [dbxModalConn, setDbxModalConn] = useState<DatabricksConnection | null>(null);
  const [dbxTestingId, setDbxTestingId] = useState<string | null>(null);
  const [dbxRefreshingId, setDbxRefreshingId] = useState<string | null>(null);
  const [dbxTestMessages, setDbxTestMessages] = useState<Record<string, { success: boolean; text: string }>>({});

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
  const [isGuidedOnboardingOpen, setIsGuidedOnboardingOpen] = useState<boolean>(false);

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
  const [editAwsKeyId, setEditAwsKeyId] = useState<string>("");
  const [editAwsSecretKey, setEditAwsSecretKey] = useState<string>("");
  const [editAwsSessionToken, setEditAwsSessionToken] = useState<string>("");
  const [editAwsRoleArn, setEditAwsRoleArn] = useState<string>("");
  const [editAwsExternalId, setEditAwsExternalId] = useState<string>("");
  const [editAwsRegion, setEditAwsRegion] = useState<string>("eu-north-1");
  const [editAzureClientId, setEditAzureClientId] = useState<string>("");
  const [editExpiresAt, setEditExpiresAt] = useState<string>("");
  const [editModalError, setEditModalError] = useState<string | null>(null);
  const [editTestStatus, setEditTestStatus] = useState<string | null>(null);
  const [editSubmitting, setEditSubmitting] = useState<boolean>(false);
  const [editTesting, setEditTesting] = useState<boolean>(false);
  const [enableDatabricksIntegration, setEnableDatabricksIntegration] = useState<boolean>(true);
  const [enableFabricIntegration, setEnableFabricIntegration] = useState<boolean>(true);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Load existing connections from backend
  const refreshConnections = useCallback(async () => {
    setIsLoading(true);
    setFetchError(null);
    try {
      const [cloudRes, dbxRes] = await Promise.allSettled([
        listConnections(),
        listDatabricksConnections(),
      ]);
      if (dbxRes.status === "fulfilled") {
        setDatabricksConnections(dbxRes.value || []);
      }
      if (cloudRes.status === "fulfilled") {
        setConnections(cloudRes.value || []);
      } else {
        const err = cloudRes.reason;
        setConnections([]);
        setFetchError(
          err instanceof Error ? `Could not load cloud connections: ${err.message}` : "Could not load cloud connections."
        );
      }
    } finally {
      setIsLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshConnections();
  }, [refreshConnections]);

  const connectionsRefresh = useRefreshManager({
    scopeKey: "connect-cloud:connections",
    provider: providerFilter === "all" ? null : providerFilter,
    dataSources: ["resource_inventory", "workspace_discovery"],
    triggerType: "MANUAL_PAGE",
    onRefresh: refreshConnections,
  });

  useEffect(() => {
    if (currentActiveConnectionId) {
      setActiveConnectionId(currentActiveConnectionId);
    }
  }, [currentActiveConnectionId]);

  // Filter connections by top-level ecosystem
  const filteredConnections = useMemo(() => {
    if (providerFilter === "aws_databricks" || providerFilter === "azure_databricks") return [];
    if (providerFilter === "all") return connections;
    return connections.filter((c) => c.provider === providerFilter);
  }, [connections, providerFilter]);

  const filteredDatabricksWorkspaces = useMemo(() => {
    if (providerFilter === "azure" || providerFilter === "aws" || providerFilter === "gcp") return [];
    if (providerFilter === "aws_databricks") {
      return databricksConnections.filter((w) => w.cloud === "aws");
    }
    if (providerFilter === "azure_databricks") {
      return databricksConnections.filter((w) => w.cloud === "azure");
    }
    return databricksConnections;
  }, [databricksConnections, providerFilter]);

  const handleTestDatabricks = async (ws: DatabricksConnection) => {
    setDbxTestingId(ws.connection_id);
    setActionSuccessMessage(null);
    try {
      const res = await testDatabricksConnection(ws.connection_id);
      setDbxTestMessages((prev) => ({
        ...prev,
        [ws.connection_id]: { success: res.success, text: res.details },
      }));
      await refreshConnections();
      if (res.success) {
        setActionSuccessMessage(`Databricks workspace '${ws.workspace_name}' tested successfully (${res.current_user || "authenticated"}).`);
      }
    } catch (err) {
      setDbxTestMessages((prev) => ({
        ...prev,
        [ws.connection_id]: {
          success: false,
          text: err instanceof Error ? err.message : "Databricks connection test failed.",
        },
      }));
    } finally {
      setDbxTestingId(null);
    }
  };

  const handleRefreshDatabricksDiscovery = async (ws: DatabricksConnection) => {
    setDbxRefreshingId(ws.connection_id);
    setActionSuccessMessage(null);
    try {
      const disc = await refreshWorkspaceDiscovery(ws.connection_id);
      setDbxTestMessages((prev) => ({
        ...prev,
        [ws.connection_id]: {
          success: disc.overall_status !== "failed",
          text: `Discovery ${disc.overall_status}: ${disc.total_resources_count} resource(s) discovered.`,
        },
      }));
      await refreshConnections();
      setActionSuccessMessage(`Refreshed Databricks discovery for '${ws.workspace_name}' (${disc.total_resources_count} resources).`);
    } catch (err) {
      setDbxTestMessages((prev) => ({
        ...prev,
        [ws.connection_id]: {
          success: false,
          text: err instanceof Error ? err.message : "Databricks discovery refresh failed.",
        },
      }));
    } finally {
      setDbxRefreshingId(null);
    }
  };

  const copyToClipboard = (text: string, id: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  // 1. Select Account Action: validates metadata and routes to dashboard; falls back to historical mode if credentials expired/unreadable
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
        const failedStatus = res.status || "auth_failed";
        const updatedConn: CloudConnection = { ...conn, status: failedStatus };
        setValidationStep("failed");
        setConnections((prev) =>
          prev.map((item) => (item.id === conn.id ? updatedConn : item))
        );
        setValidationError(
          res.details
            ? `Credentials require update (${res.details}). Opened persisted historical data in read-only mode.`
            : "Credentials require update. Opened persisted historical data in read-only mode."
        );
        setActiveConnectionId(conn.id);
        onConnectionSelected(updatedConn);
        return;
      }
      setConnections((prev) =>
        prev.map((item) =>
          item.id === conn.id
            ? { ...item, status: "connected", last_verified_at: res.validated_at }
            : item
        )
      );
      setValidationResult(res);
      setActiveConnectionId(conn.id);
      setValidationStep("connected");
      onConnectionSelected(
        { ...conn, status: "connected", last_verified_at: res.validated_at },
        res
      );
    } catch (err) {
      const failedConn: CloudConnection = { ...conn, status: "auth_failed" };
      setValidationStep("failed");
      setConnections((prev) =>
        prev.map((item) => (item.id === conn.id ? failedConn : item))
      );
      setValidationError(
        err instanceof Error
          ? `${err.message} Opened persisted historical data in read-only mode.`
          : "Live validation unavailable. Opened persisted historical data in read-only mode."
      );
      setActiveConnectionId(conn.id);
      onConnectionSelected(failedConn);
    }
  };

  // 2. Remove Action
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

  const openEditDetailsModal = (conn: CloudConnection) => {
    const defaultAwsMethod =
      conn.provider === "aws" && conn.auth_method === "profile"
        ? "access_keys"
        : conn.auth_method;
    setEditModalConnection({ ...conn, auth_method: defaultAwsMethod });
    setEditNewSecret("");
    setEditAwsKeyId("");
    setEditAwsSecretKey("");
    setEditAwsSessionToken("");
    setEditAwsRoleArn("");
    setEditAwsExternalId("");
    setEditAwsRegion(conn.provider === "aws" ? conn.tenant_or_org_id || "eu-north-1" : "eu-north-1");
    setEditAzureClientId("");
    setEditExpiresAt("");
    setEditModalError(null);
    setEditTestStatus(null);
  };

  const handleTestEditConnection = async () => {
    if (!editModalConnection) return;
    setEditTesting(true);
    setEditModalError(null);
    setEditTestStatus(null);
    try {
      if (editModalConnection.provider === "aws" && (editAwsKeyId || editAwsSecretKey || editAwsRoleArn)) {
        const res = await validateConnection({
          provider: "aws",
          scope_id: editModalConnection.scope_id,
          aws_auth_method: editModalConnection.auth_method || "access_keys",
          aws_access_key_id: editAwsKeyId || undefined,
          aws_secret_access_key: editAwsSecretKey || undefined,
          aws_session_token: editAwsSessionToken || undefined,
          aws_role_arn: editAwsRoleArn || undefined,
          aws_external_id: editAwsExternalId || undefined,
          aws_region: editAwsRegion || "eu-north-1",
          include_discovery: false,
        } as Parameters<typeof validateConnection>[0]);
        if (!res.success) {
          setEditModalError(res.details || "AWS credential validation failed.");
          return;
        }
        setEditTestStatus(res.details || `Validated AWS STS identity (${res.latency_ms}ms).`);
        return;
      }
      const normalizedAzureMethod =
        editModalConnection.provider === "azure" && editModalConnection.auth_method === "azure_cli_session"
          ? "azure_cli"
          : editModalConnection.auth_method;
      const res = await validateConnection({
        connection_id: editModalConnection.id,
        provider: editModalConnection.provider,
        scope_id: editModalConnection.scope_id,
        ...(editModalConnection.provider === "azure"
          ? {
              auth_method: normalizedAzureMethod,
              azure_tenant_id: editModalConnection.tenant_or_org_id || undefined,
              ...(normalizedAzureMethod === "service_principal" && editAzureClientId
                ? { azure_client_id: editAzureClientId }
                : {}),
              ...(normalizedAzureMethod === "service_principal" && editNewSecret
                ? { azure_client_secret: editNewSecret }
                : {}),
            }
          : {}),
      } as Parameters<typeof validateConnection>[0]);
      if (!res.success) {
        setEditModalError(res.details || "Connection validation failed.");
        return;
      }
      setEditTestStatus(res.details || `Connection verified (${res.latency_ms}ms).`);
    } catch (err) {
      const view = describeConnectionError(err);
      setEditModalError(`${view.title}: ${view.message}`);
    } finally {
      setEditTesting(false);
    }
  };

  // 4. Consolidated Edit Details Save (metadata update or in-place credential replacement)
  const handleSaveEdit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!editModalConnection) return;
    setEditModalError(null);
    setEditSubmitting(true);
    try {
      if (editModalConnection.ownership === "owned") {
        if (editModalConnection.provider === "aws") {
          const hasReplacementCreds = Boolean(editAwsKeyId || editAwsSecretKey || editAwsRoleArn);
          if (hasReplacementCreds) {
            const base = process.env.NEXT_PUBLIC_API_BASE_URL || "";
            const csrfM = document.cookie.match(/(?:^|; )finops_csrf=([^;]*)/);
            const resp = await fetch(
              `${base}/api/v1/connections/${encodeURIComponent(editModalConnection.id)}/renew`,
              {
                method: "POST",
                credentials: "include",
                headers: {
                  "Content-Type": "application/json",
                  ...(csrfM ? { "X-CSRF-Token": decodeURIComponent(csrfM[1]) } : {}),
                },
                body: JSON.stringify({
                  name: editModalConnection.name,
                  aws_auth_method: editModalConnection.auth_method || "access_keys",
                  aws_access_key_id: editAwsKeyId || undefined,
                  aws_secret_access_key: editAwsSecretKey || undefined,
                  aws_session_token: editAwsSessionToken || null,
                  aws_role_arn: editAwsRoleArn || undefined,
                  aws_external_id: editAwsExternalId || undefined,
                  aws_region: editAwsRegion || "eu-north-1",
                  credential_expires_at: editExpiresAt || null,
                }),
              }
            );
            const data = await resp.json().catch(() => ({}));
            if (!resp.ok) {
              throw new Error(data?.detail?.message || data?.error?.message?.message || "AWS credential update failed.");
            }
          } else {
            await updateConnection(editModalConnection.id, {
              name: editModalConnection.name,
              aws_region: editAwsRegion || undefined,
            });
          }
          setEditAwsSecretKey("");
          setEditAwsSessionToken("");
          setEditModalConnection(null);
          await refreshConnections();
          setActionSuccessMessage("AWS connection updated.");
          setTimeout(() => setActionSuccessMessage(null), 4000);
          return;
        }

        const normalizedAzureMethod =
          editModalConnection.auth_method === "azure_cli_session"
            ? "azure_cli"
            : editModalConnection.auth_method;
        if (editModalConnection.provider === "azure" && normalizedAzureMethod === "service_principal" && editNewSecret) {
          const base = process.env.NEXT_PUBLIC_API_BASE_URL || "";
          const csrfM = document.cookie.match(/(?:^|; )finops_csrf=([^;]*)/);
          const resp = await fetch(
            `${base}/api/v1/connections/${encodeURIComponent(editModalConnection.id)}/renew`,
            {
              method: "POST",
              credentials: "include",
              headers: {
                "Content-Type": "application/json",
                ...(csrfM ? { "X-CSRF-Token": decodeURIComponent(csrfM[1]) } : {}),
              },
              body: JSON.stringify({
                azure_tenant_id: editModalConnection.tenant_or_org_id || undefined,
                azure_client_id: editAzureClientId || undefined,
                azure_client_secret: editNewSecret,
                azure_subscription_id: editModalConnection.scope_id,
              }),
            }
          );
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok) {
            throw new Error(data?.detail?.message || "Azure credential update failed.");
          }
        } else {
          await updateConnection(editModalConnection.id, {
            name: editModalConnection.name,
            auth_method: normalizedAzureMethod,
            ...(normalizedAzureMethod === "service_principal" && editAzureClientId
              ? { azure_client_id: editAzureClientId }
              : {}),
            ...(normalizedAzureMethod === "service_principal" && editNewSecret
              ? { azure_client_secret: editNewSecret }
              : {}),
          });
        }
        setEditNewSecret("");
        setEditModalConnection(null);
        await refreshConnections();
        setActionSuccessMessage("Connection updated and re-validated.");
        setTimeout(() => setActionSuccessMessage(null), 4000);
        return;
      }
      setConnections((prev) =>
        prev.map((c) => (c.id === editModalConnection.id ? editModalConnection : c))
      );
      setEditModalConnection(null);
      setActionSuccessMessage("Connection configuration updated successfully.");
      setTimeout(() => setActionSuccessMessage(null), 3000);
    } catch (err) {
      const view = describeConnectionError(err);
      setEditModalError(`${view.title}: ${view.message}`);
    } finally {
      setEditSubmitting(false);
    }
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

            <RefreshButton
              onClick={connectionsRefresh.refreshNow}
              isRefreshing={isLoading || connectionsRefresh.isRefreshing}
              label="Refresh"
              lastUpdatedAt={connectionsRefresh.lastUpdatedAt}
              nextScheduledAt={connectionsRefresh.nextScheduledAt}
              autoRefreshEnabled={connectionsRefresh.autoRefreshEnabled}
              error={connectionsRefresh.error}
              testId="connections-refresh-btn"
            />
            <button
              type="button"
              data-testid="add-databricks-workspace-btn"
              onClick={() => {
                setDbxModalMode("create");
                setDbxModalConn(null);
                setDbxModalOpen(true);
              }}
              className="px-3.5 py-1.5 rounded-lg border border-orange-200 bg-orange-50 hover:bg-orange-100 text-orange-800 text-xs font-semibold flex items-center gap-1.5 transition shadow-2xs"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Add Databricks Workspace</span>
            </button>

            <button
              type="button"
              onClick={() => setIsGuidedOnboardingOpen(true)}
              className="px-3.5 py-1.5 rounded-lg border border-brand-200 bg-brand-50 hover:bg-brand-100 text-brand-800 text-xs font-semibold flex items-center gap-1.5 transition shadow-2xs"
            >
              <Shield className="w-3.5 h-3.5" />
              <span>Guided Onboarding Wizard</span>
            </button>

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
              { id: "all" as const, label: "All Connections", count: connections.length + databricksConnections.length },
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
              {
                id: "aws_databricks" as const,
                label: "AWS Databricks",
                count: databricksConnections.filter((w) => w.cloud === "aws").length,
              },
              {
                id: "azure_databricks" as const,
                label: "Azure Databricks",
                count: databricksConnections.filter((w) => w.cloud === "azure").length,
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
            <div className="p-2.5 bg-rose-50 border border-rose-200 rounded-lg text-rose-800 text-xs space-y-1">
              <div className="flex items-center gap-1.5 font-semibold">
                <AlertCircle className="w-3.5 h-3.5 text-rose-600 shrink-0" />
                <span>Credentials require update &mdash; historical data remains available.</span>
              </div>
              <details className="text-[11px] text-rose-700 pl-5">
                <summary className="cursor-pointer font-medium hover:underline">Technical details</summary>
                <p className="mt-1 break-words">{validationError}</p>
              </details>
            </div>
          )}
        </div>
      )}

      {/* Account Cards Grid — Responsive full-width multi-column layout */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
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

              {/* Bottom Actions Row: Exactly 3 visible action buttons per card */}
              <div className="p-4 bg-slate-50/80 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    data-testid={`edit-conn-${conn.id}`}
                    onClick={() => openEditDetailsModal(conn)}
                    className="min-h-[38px] px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 text-xs font-semibold flex items-center gap-1.5 transition shadow-2xs"
                    title="Edit connection details and credentials"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                    <span>Edit Details</span>
                  </button>

                  <button
                    type="button"
                    data-testid={`remove-conn-${conn.id}`}
                    onClick={() => setDisconnectModalConnection(conn)}
                    className="min-h-[38px] px-2.5 py-1.5 rounded-lg border border-rose-200 bg-white hover:bg-rose-50 text-rose-600 text-xs font-semibold flex items-center gap-1.5 transition shadow-2xs"
                    title="Remove connection"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>Remove</span>
                  </button>
                </div>

                <div>
                  <button
                    type="button"
                    data-testid={`select-conn-${conn.id}`}
                    onClick={() => handleSelectAccount(conn)}
                    className={`min-h-[38px] px-3.5 py-1.5 rounded-xl font-bold text-xs transition shadow-2xs flex items-center gap-1.5 ${
                      isActive
                        ? "bg-emerald-600 hover:bg-emerald-700 text-white"
                        : "bg-navy-950 hover:bg-navy-900 text-white"
                    }`}
                  >
                    {isActive ? (
                      <>
                        <Check className="w-4 h-4" />
                        <span>Selected</span>
                      </>
                    ) : (
                      <span>Select Account &rarr;</span>
                    )}
                  </button>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Databricks Workspaces Section */}
      {filteredDatabricksWorkspaces.length > 0 && (
        <div className="space-y-3" data-testid="databricks-connections-section">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-bold text-navy-950 font-heading flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-orange-500" />
              <span>Databricks Workspaces</span>
              <span className="text-[11px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">
                {filteredDatabricksWorkspaces.length}
              </span>
            </h3>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
            {filteredDatabricksWorkspaces.map((ws) => {
              const isAwsDbx = ws.cloud === "aws";
              const authBadge =
                ws.auth_method === "pat"
                  ? "PAT"
                  : ws.auth_method.includes("oauth-m2m")
                  ? "OAuth M2M (Reserved)"
                  : "CLI OAuth";
              const msg = dbxTestMessages[ws.connection_id];
              const isTesting = dbxTestingId === ws.connection_id;
              const isRefreshing = dbxRefreshingId === ws.connection_id;
              const statusStr = String(ws.status || "ready_to_connect").toLowerCase();
              const statusTone =
                statusStr === "connected"
                  ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                  : statusStr === "auth_failed" || statusStr === "permission_denied" || statusStr === "connection_error"
                  ? "bg-rose-50 text-rose-700 border-rose-200"
                  : "bg-slate-100 text-slate-700 border-slate-200";
              return (
                <div
                  key={ws.connection_id}
                  data-testid={`dbx-card-${ws.connection_id}`}
                  className="bg-white rounded-2xl border border-slate-200 shadow-2xs flex flex-col justify-between overflow-hidden"
                >
                  <div className="p-4 space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 flex-wrap">
                          <h4 className="text-sm font-bold text-navy-950 truncate">
                            {ws.workspace_name}
                          </h4>
                          <span className="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase bg-orange-100 text-orange-800 border border-orange-200">
                            {isAwsDbx ? "AWS Databricks" : "Azure Databricks"}
                          </span>
                        </div>
                        <p className="text-[11px] text-slate-500 font-mono truncate mt-0.5" title={ws.workspace_url}>
                          {ws.workspace_url}
                        </p>
                      </div>
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-semibold border shrink-0 ${statusTone}`}>
                        {ws.status}
                      </span>
                    </div>

                    <div className="grid grid-cols-2 gap-2 text-[11px] bg-slate-50/80 rounded-xl p-2.5 border border-slate-100">
                      <div>
                        <span className="text-slate-400 block">Workspace ID</span>
                        <span className="font-mono font-semibold text-slate-700">{ws.workspace_id}</span>
                      </div>
                      <div>
                        <span className="text-slate-400 block">Auth Method</span>
                        <span className="font-semibold text-indigo-700">{authBadge}</span>
                      </div>
                      <div>
                        <span className="text-slate-400 block">Last Verified Test</span>
                        <span className="text-slate-700">
                          {ws.last_connected_at ? formatDeterministicTime(ws.last_connected_at) : "Not tested yet"}
                        </span>
                      </div>
                      <div>
                        <span className="text-slate-400 block">Credential Expiration</span>
                        <span className="text-slate-500">Not exposed</span>
                      </div>
                    </div>

                    {msg && (
                      <div
                        className={`p-2 rounded-lg text-[11px] border ${
                          msg.success
                            ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                            : "bg-rose-50 border-rose-200 text-rose-800"
                        }`}
                      >
                        {msg.text}
                      </div>
                    )}
                    {!msg && ws.last_error && (
                      <div className="p-2 rounded-lg text-[11px] border bg-rose-50 border-rose-200 text-rose-800 break-words">
                        {ws.last_error}
                      </div>
                    )}
                  </div>

                  <div className="p-3 bg-slate-50/80 border-t border-slate-100 flex flex-wrap items-center gap-1.5">
                    <button
                      type="button"
                      data-testid={`edit-dbx-${ws.connection_id}`}
                      onClick={() => {
                        setDbxModalMode("edit");
                        setDbxModalConn(ws);
                        setDbxModalOpen(true);
                      }}
                      className="min-h-[36px] px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 text-xs font-semibold flex items-center gap-1.5 transition shadow-2xs"
                    >
                      <KeyRound className="w-3.5 h-3.5 text-indigo-600" />
                      <span>Edit Credentials</span>
                    </button>
                    <button
                      type="button"
                      data-testid={`test-dbx-${ws.connection_id}`}
                      onClick={() => handleTestDatabricks(ws)}
                      disabled={isTesting || isRefreshing}
                      className="min-h-[36px] px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 text-xs font-semibold flex items-center gap-1.5 transition shadow-2xs disabled:opacity-50"
                    >
                      {isTesting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Activity className="w-3.5 h-3.5 text-emerald-600" />}
                      <span>{isTesting ? "Testing..." : "Test Connection"}</span>
                    </button>
                    <button
                      type="button"
                      data-testid={`refresh-dbx-${ws.connection_id}`}
                      onClick={() => handleRefreshDatabricksDiscovery(ws)}
                      disabled={isTesting || isRefreshing}
                      className="min-h-[36px] px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 text-xs font-semibold flex items-center gap-1.5 transition shadow-2xs disabled:opacity-50"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 text-blue-600 ${isRefreshing ? "animate-spin" : ""}`} />
                      <span>{isRefreshing ? "Refreshing..." : "Refresh Discovery"}</span>
                    </button>
                    {onDatabricksSelected && ws.connection_id !== "databricks-azure-prod" && (
                      <button
                        type="button"
                        data-testid={`open-dbx-finops-${ws.connection_id}`}
                        onClick={() => onDatabricksSelected(ws)}
                        className="ml-auto min-h-[36px] px-3 py-1.5 rounded-lg bg-navy-950 hover:bg-navy-900 text-white text-xs font-bold flex items-center gap-1 transition shadow-2xs"
                      >
                        <span>Open FinOps &rarr;</span>
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* MODAL 1: REMOVE CONNECTION CONFIRMATION */}
      {disconnectModalConnection && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-navy-950/60 backdrop-blur-xs p-0 sm:p-4 animate-in fade-in duration-150">
          <div className="bg-white rounded-t-2xl sm:rounded-2xl border border-slate-200 max-w-md w-full p-5 sm:p-6 shadow-2xl space-y-4 max-h-[90dvh] overflow-y-auto">
            <div className="flex items-center gap-3 pb-3 border-b border-slate-100">
              <div className="w-10 h-10 rounded-xl bg-rose-50 text-rose-600 flex items-center justify-center shrink-0">
                <AlertCircle className="w-5 h-5" />
              </div>
              <div>
                <h3 className="font-bold text-sm text-navy-950 font-heading">
                  Remove Cloud Connection
                </h3>
                <p className="text-xs text-slate-500">
                  Remove saved credentials and disconnect this cloud scope
                </p>
              </div>
            </div>

            <div className="space-y-2 text-xs">
              <p className="text-slate-700 leading-relaxed">
                Are you sure you want to remove{" "}
                <strong className="text-navy-900">{disconnectModalConnection.name}</strong> (
                <code className="font-mono text-slate-600">{disconnectModalConnection.scope_id}</code>)?
              </p>
              <div className="p-3 bg-slate-50 rounded-lg text-slate-500 text-[11px] space-y-1 border border-slate-100">
                <p>&bull; Live discovery and credentialed API checks will stop for this connection.</p>
                <p>&bull; Historical financial records and saved AI recommendations are preserved.</p>
                <p>&bull; Zero changes will be made to real cloud infrastructure.</p>
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
              <button
                type="button"
                onClick={() => setDisconnectModalConnection(null)}
                className="min-h-[40px] px-3.5 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 font-semibold text-xs transition"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={confirmDisconnect}
                className="min-h-[40px] px-4 py-2 rounded-lg bg-rose-600 hover:bg-rose-700 text-white font-bold text-xs transition shadow-2xs"
              >
                Confirm Remove
              </button>
            </div>
          </div>
        </div>
      )}

      {/* MODAL 2: CONSOLIDATED EDIT DETAILS & CREDENTIAL RECOVERY */}
      {editModalConnection && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-navy-950/60 backdrop-blur-xs p-0 sm:p-4 animate-in fade-in duration-150">
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Edit Connection Details"
            className="bg-white rounded-t-2xl sm:rounded-2xl border border-slate-200 max-w-lg w-full p-5 sm:p-6 shadow-2xl space-y-4 max-h-[92dvh] overflow-y-auto"
          >
            <div className="flex justify-between items-center pb-3 border-b border-slate-100">
              <div>
                <div className="flex items-center gap-2">
                  <Edit3 className="w-4 h-4 text-brand-600" />
                  <h3 className="font-bold text-sm text-navy-950 font-heading">
                    Edit Details &mdash; {editModalConnection.name}
                  </h3>
                </div>
                <p className="text-[11px] text-slate-500 font-mono mt-0.5 break-all">
                  UUID: {editModalConnection.id}
                </p>
              </div>
              <button
                type="button"
                onClick={() => setEditModalConnection(null)}
                aria-label="Close edit details modal"
                className="text-slate-400 hover:text-slate-600 min-w-[40px] min-h-[40px] flex items-center justify-center rounded-lg"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {editModalError && (
              <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800 flex items-start gap-2">
                <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
                <span className="break-words">{editModalError}</span>
              </div>
            )}

            {editTestStatus && (
              <div className="p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-xs text-emerald-800 flex items-start gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
                <span className="break-words">{editTestStatus}</span>
              </div>
            )}

            <form onSubmit={handleSaveEdit} className="space-y-3 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold text-navy-900 mb-1">
                    Connection Name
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
                    className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs focus:ring-1 focus:ring-brand-500 focus:outline-none"
                    required
                  />
                </div>

                <div>
                  <label className="block font-semibold text-navy-900 mb-1">
                    Cloud Provider
                  </label>
                  <input
                    type="text"
                    value={
                      editModalConnection.provider === "aws"
                        ? "Amazon Web Services"
                        : editModalConnection.provider === "azure"
                          ? "Microsoft Azure"
                          : "Google Cloud"
                    }
                    disabled
                    className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs bg-slate-50 text-slate-600 font-semibold"
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold text-navy-900 mb-1">
                    {editModalConnection.provider === "aws"
                      ? "AWS Account ID (Fixed)"
                      : editModalConnection.provider === "azure"
                        ? "Subscription ID (Fixed)"
                        : "Project ID (Fixed)"}
                  </label>
                  <input
                    type="text"
                    value={editModalConnection.scope_id}
                    disabled
                    className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs bg-slate-50 text-slate-500 font-mono"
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
                    className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs bg-white focus:ring-1 focus:ring-brand-500 focus:outline-none"
                  >
                    {editModalConnection.provider === "aws" ? (
                      <>
                        <option value="access_keys">IAM Access Keys / STS Temporary Credentials</option>
                        <option value="iam_role">Cross-Account IAM Role (AssumeRole)</option>
                      </>
                    ) : editModalConnection.provider === "azure" ? (
                      <>
                        <option value="service_principal">Service Principal (OAuth2)</option>
                        <option value="azure_cli">Azure CLI — Local Development Only</option>
                        <option value="managed_identity">Azure Managed Identity</option>
                      </>
                    ) : (
                      <>
                        <option value="gcloud_adc_session">Application Default Credentials</option>
                        <option value="gcp_service_account">GCP Service Account Key</option>
                      </>
                    )}
                  </select>
                </div>
              </div>

              {editModalConnection.provider === "aws" && (
                <>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block font-semibold text-navy-900 mb-1">
                        Default Region
                      </label>
                      <input
                        type="text"
                        value={editAwsRegion}
                        onChange={(e) => setEditAwsRegion(e.target.value)}
                        placeholder="eu-north-1"
                        className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-navy-900 mb-1">
                        Credential Expiration (Optional)
                      </label>
                      <input
                        type="text"
                        value={editExpiresAt}
                        onChange={(e) => setEditExpiresAt(e.target.value)}
                        placeholder="YYYY-MM-DDTHH:MM:SSZ"
                        className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono focus:ring-1 focus:ring-brand-500 focus:outline-none"
                      />
                    </div>
                  </div>

                  {editModalConnection.auth_method === "iam_role" ? (
                    <div className="space-y-3 pt-1 border-t border-slate-100">
                      <div>
                        <label className="block font-semibold text-navy-900 mb-1">
                          Role ARN
                        </label>
                        <input
                          type="text"
                          value={editAwsRoleArn}
                          onChange={(e) => setEditAwsRoleArn(e.target.value)}
                          placeholder="arn:aws:iam::435305479688:role/FinOpsReadOnly"
                          className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold text-navy-900 mb-1">
                          External ID
                        </label>
                        <input
                          type="text"
                          value={editAwsExternalId}
                          onChange={(e) => setEditAwsExternalId(e.target.value)}
                          className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono"
                        />
                      </div>
                    </div>
                  ) : (
                    <div className="space-y-3 pt-2 border-t border-slate-100">
                      <p className="text-[11px] text-slate-500">
                        Enter replacement AWS credentials below (leave blank to keep existing saved credentials unchanged). Stored secrets are never displayed.
                      </p>
                      <div>
                        <label className="block font-semibold text-navy-900 mb-1">
                          Access Key ID
                        </label>
                        <input
                          type="text"
                          data-testid="edit-aws-access-key-id"
                          value={editAwsKeyId}
                          onChange={(e) => setEditAwsKeyId(e.target.value)}
                          autoComplete="off"
                          spellCheck={false}
                          placeholder="ASIA... or AKIA..."
                          className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold text-navy-900 mb-1">
                          Secret Access Key
                        </label>
                        <input
                          type="password"
                          data-testid="edit-aws-secret-access-key"
                          value={editAwsSecretKey}
                          onChange={(e) => setEditAwsSecretKey(e.target.value)}
                          autoComplete="new-password"
                          spellCheck={false}
                          className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold text-navy-900 mb-1">
                          Session Token (required for temporary STS credentials)
                        </label>
                        <input
                          type="password"
                          data-testid="edit-aws-session-token"
                          value={editAwsSessionToken}
                          onChange={(e) => setEditAwsSessionToken(e.target.value)}
                          autoComplete="new-password"
                          spellCheck={false}
                          className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono"
                        />
                      </div>
                    </div>
                  )}
                </>
              )}

              {editModalConnection.provider === "azure" && (
                <div className="space-y-3 pt-2 border-t border-slate-100">
                  <div>
                    <label className="block font-semibold text-navy-900 mb-1">
                      Tenant ID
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
                      placeholder="fe82a67c-faa7-4d9a-bbfa-7d25b7047b41"
                      className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono"
                    />
                  </div>
                  {editModalConnection.ownership === "owned" && (
                    editModalConnection.auth_method === "azure_cli" || editModalConnection.auth_method === "azure_cli_session" ? (
                      <div className="p-3 rounded-lg bg-blue-50 border border-blue-200 text-blue-900 text-[11px] leading-relaxed">
                        <strong>Azure CLI — Local Development Only:</strong> Authenticates via the local host{" "}
                        <code className="font-mono">AzureCliCredential</code> session. Disabled in production.
                        Any previously saved encrypted Service Principal credentials remain preserved.
                      </div>
                    ) : (
                    <>
                      <div>
                        <label className="block font-semibold text-navy-900 mb-1">
                          Client ID (optional if unchanged)
                        </label>
                        <input
                          type="text"
                          value={editAzureClientId}
                          onChange={(e) => setEditAzureClientId(e.target.value)}
                          className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono"
                        />
                      </div>
                      <div>
                        <label className="block font-semibold text-navy-900 mb-1">
                          New Client Secret <span className="text-slate-400">(leave blank to keep current)</span>
                        </label>
                        <input
                          type="password"
                          value={editNewSecret}
                          onChange={(e) => setEditNewSecret(e.target.value)}
                          autoComplete="new-password"
                          spellCheck={false}
                          className="w-full min-h-[40px] px-3 py-1.5 border border-slate-200 rounded-lg text-xs font-mono"
                        />
                      </div>
                    </>
                    )
                  )}
                </div>
              )}

              <div className="flex flex-wrap items-center justify-between gap-2 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  onClick={handleTestEditConnection}
                  disabled={editTesting || editSubmitting}
                  className="min-h-[40px] px-3.5 py-2 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 text-blue-800 font-semibold text-xs transition disabled:opacity-50"
                >
                  {editTesting ? "Testing..." : "Test Connection"}
                </button>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setEditModalConnection(null)}
                    className="min-h-[40px] px-3.5 py-2 rounded-lg border border-slate-200 hover:bg-slate-50 text-slate-700 font-semibold text-xs transition"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={editSubmitting}
                    className="min-h-[40px] px-4 py-2 rounded-lg bg-brand-600 hover:bg-brand-700 text-white font-bold text-xs transition shadow-2xs disabled:opacity-50"
                  >
                    {editSubmitting ? "Saving..." : "Save Changes"}
                  </button>
                </div>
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

      <DatabricksConnectionModal
        isOpen={dbxModalOpen}
        mode={dbxModalMode}
        existingConnection={dbxModalConn}
        onClose={() => setDbxModalOpen(false)}
        onSaved={async (saved) => {
          setActionSuccessMessage(
            `Databricks workspace '${saved.workspace_name}' updated (${saved.auth_method === "pat" ? "PAT" : "CLI OAuth"}).`
          );
          await refreshConnections();
        }}
      />

      <CustomerOnboardingWizard
        open={isGuidedOnboardingOpen}
        onClose={() => setIsGuidedOnboardingOpen(false)}
        onSuccess={async (msg) => {
          setActionSuccessMessage(msg);
          await refreshConnections();
        }}
      />
    </div>
  );
};
