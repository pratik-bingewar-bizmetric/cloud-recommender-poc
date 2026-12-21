import { Routes, Route, Navigate } from "react-router-dom";
import { ProtectedRoute } from "./ProtectedRoute";
import { LoginRoute } from "../pages/LoginRoute";
import { OAuthCallbackRoute } from "../pages/OAuthCallbackRoute";
import { HomePage } from "../pages/HomePage";
import { UiKitPage } from "../pages/UiKitPage";
import { NotFoundPage } from "../pages/NotFoundPage";
import { ArchitectPage } from "../pages/ArchitectPage";
import { InventoryPage } from "../pages/InventoryPage";
import { MonitoringPage } from "../pages/MonitoringPage";
import { ComparePage } from "../pages/ComparePage";
import { ConfigurationPage } from "../pages/ConfigurationPage";
import { DatabricksPage } from "../pages/DatabricksPage";
import { FinOpsPage } from "../pages/FinOpsPage";
import { ConnectionsPage } from "../pages/ConnectionsPage";
import { AwsPage } from "../pages/AwsPage";
import { AccessRequestsPage } from "../pages/AccessRequestsPage";
import { SettingsPage } from "../pages/SettingsPage";

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginRoute />} />
      <Route path="/auth/callback" element={<OAuthCallbackRoute />} />
      <Route path="/auth/microsoft/callback" element={<OAuthCallbackRoute />} />

      <Route element={<ProtectedRoute />}>
        <Route path="/" element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<HomePage />} />
        <Route path="/architect" element={<ArchitectPage />} />
        <Route path="/inventory" element={<InventoryPage />} />
        <Route path="/monitoring" element={<MonitoringPage />} />
        <Route path="/compare" element={<ComparePage />} />
        <Route path="/configuration" element={<ConfigurationPage />} />
        <Route path="/databricks" element={<DatabricksPage />} />
        <Route path="/finops" element={<FinOpsPage />} />
        <Route path="/connections" element={<ConnectionsPage />} />
        <Route path="/aws" element={<AwsPage />} />
        <Route path="/access-requests" element={<AccessRequestsPage />} />
        <Route path="/settings" element={<SettingsPage />} />
        <Route path="/ui-kit" element={<UiKitPage />} />
      </Route>

      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
