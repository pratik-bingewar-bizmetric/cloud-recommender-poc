"""Reviewed route authorization classification (Phase 05.8-H.1, Decision 1).

Every registered HTTP operation of ``create_app()`` must appear here exactly once. A route that is
added, renamed or re-methoded without a conscious security review fails
``test_route_authorization_policy.test_every_registered_route_is_classified`` (deny-by-default
review gate). Classification is by purpose (code reading), not by current runtime behaviour.

Value: (category, runtime class)

Categories
  minimal_health              liveness/readiness/root; no data, no auth.
  public_reference            static public service catalog; no tenant data, no auth.
  public_auth_initiation      login endpoints that create a session from submitted credentials
                              (rate limited) or probe the cookie session; must be reachable
                              without a session.
  oauth_callback              OAuth redirect target; protocol-authenticated (single-use state,
                              PKCE, nonce, browser-binding cookie, fixed redirect_uri).
  authenticated_application   any signed-in user; computations, reference data or the caller's
                              own session; no tenant-owned record is read or changed.
  tenant_scoped_resource      any signed-in user; reads/changes records scoped by the token's
                              tenant/owner (connections, billing, refresh, exports, requests).
  customer_administrator      tenant-wide settings, billable/provider-side work, ingestion,
                              user provisioning: FinOpsAdmin role required.
  credential_management       create/test/rotate/delete cloud credentials. Owner-bound ("U") or
                              FinOpsAdmin ("R") as listed.
  internal_service_only       daemon-only routes. None exist over HTTP: the worker runs
                              in-process. The read-only daemon allow-list is DAEMON_OPERATIONS.

Runtime class (core.auth.enforce_route_policy)
  P  no router policy (public by design)      U  any authenticated user token
  R  FinOpsAdmin role on a user token (default for unlisted non-GET operations)
"""

PUBLIC_CATEGORIES = frozenset(
    {"minimal_health", "public_reference", "public_auth_initiation", "oauth_callback"}
)
USER_CATEGORIES = frozenset({"authenticated_application", "tenant_scoped_resource"})
CATEGORIES = (
    PUBLIC_CATEGORIES
    | USER_CATEGORIES
    | frozenset({"customer_administrator", "credential_management", "internal_service_only"})
)

ROUTE_CLASSIFICATION: dict[tuple[str, str], tuple[str, str]] = {
    ("GET", "/health"): ("minimal_health", "P"),  # health.liveness
    ("GET", "/health/ready"): ("minimal_health", "P"),  # health.readiness
    ("GET", "/api/v1/health"): ("minimal_health", "P"),  # health.liveness
    ("GET", "/api/v1/health/ready"): ("minimal_health", "P"),  # health.readiness
    ("GET", "/api/v1/catalog/services"): ("public_reference", "P"),  # catalog.list_services
    ("GET", "/api/v1/catalog/services/{provider}/{service_id}"): (
        "public_reference",
        "P",
    ),  # catalog.get_provider_service
    ("GET", "/api/v1/catalog/services/{service_id}"): (
        "public_reference",
        "P",
    ),  # catalog.get_service
    ("POST", "/api/v1/auth/connect"): ("public_auth_initiation", "P"),  # auth.connect
    ("GET", "/api/v1/auth/session"): ("authenticated_application", "U"),  # auth.get_session
    ("POST", "/api/v1/auth/logout"): ("authenticated_application", "U"),  # auth.logout
    ("POST", "/api/v1/auth/login"): ("public_auth_initiation", "P"),  # auth.app_login
    ("GET", "/api/v1/auth/me"): ("public_auth_initiation", "P"),  # auth.app_me
    ("POST", "/api/v1/auth/users"): ("customer_administrator", "R"),  # auth.provision_user
    ("POST", "/api/v1/auth/bootstrap"): (
        "customer_administrator",
        "R",
    ),  # auth.bootstrap_admin_check
    ("GET", "/api/v1/connections"): ("tenant_scoped_resource", "U"),  # connections.list_connections
    ("POST", "/api/v1/connections"): (
        "credential_management",
        "U",
    ),  # connections.create_connection
    ("POST", "/api/v1/connections/validate"): (
        "credential_management",
        "U",
    ),  # connections.validate_connection
    ("GET", "/api/v1/connections/{connection_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # connections.get_connection
    ("POST", "/api/v1/connections/{connection_id}/validate"): (
        "credential_management",
        "U",
    ),  # connections.validate_owned_connection
    ("PATCH", "/api/v1/connections/{connection_id}"): (
        "credential_management",
        "U",
    ),  # connections.update_connection
    ("DELETE", "/api/v1/connections/{connection_id}"): (
        "credential_management",
        "U",
    ),  # connections.delete_connection
    # D5 (approved): lifecycle management of a connection is gated in-handler by
    # resolve_authorized_connection(MANAGE): the owner of a personal connection OR an organization
    # FinOpsAdmin may act; organization-shared/deployment/ambiguous connections are admin-only.
    ("POST", "/api/v1/connections/{connection_id}/disconnect"): (
        "credential_management",
        "U",
    ),  # connections.disconnect_connection
    ("POST", "/api/v1/connections/{connection_id}/renew"): (
        "credential_management",
        "U",
    ),  # connections.renew_connection_credentials
    ("POST", "/api/v1/connections/migrate-demo-ownership"): (
        "customer_administrator",
        "R",
    ),  # connections.migrate_demo_records_ownership
    ("GET", "/api/v1/connections/aws/bootstrap-status"): (
        "tenant_scoped_resource",
        "U",
    ),  # connections.get_aws_bootstrap_status
    ("POST", "/api/v1/connections/aws/test"): (
        "credential_management",
        "R",
    ),  # connections.test_aws_connection_c1
    ("POST", "/api/v1/connections/aws/external-id"): (
        "credential_management",
        "R",
    ),  # connections.generate_aws_external_id
    ("POST", "/api/v1/connections/{connection_id}/rotate"): (
        "credential_management",
        "U",
    ),  # connections.rotate_connection_credentials
    ("POST", "/api/v1/connections/{connection_id}/disable"): (
        "customer_administrator",
        "R",
    ),  # connections.disable_connection
    ("POST", "/api/v1/connections/{connection_id}/enable"): (
        "customer_administrator",
        "R",
    ),  # connections.enable_connection
    ("POST", "/api/v1/connections/{connection_id}/archive"): (
        "customer_administrator",
        "R",
    ),  # connections.archive_connection
    ("GET", "/api/v1/configuration/scopes/discover"): (
        "tenant_scoped_resource",
        "U",
    ),  # configuration.discover_scopes
    ("GET", "/api/v1/configuration/{connection_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # configuration.get_configuration
    ("POST", "/api/v1/configuration"): (
        "customer_administrator",
        "R",
    ),  # configuration.save_configuration
    ("GET", "/api/v1/configuration/{connection_id}/selected"): (
        "tenant_scoped_resource",
        "U",
    ),  # configuration.get_effective_selection
    ("GET", "/api/v1/configuration/{connection_id}/workspaces"): (
        "tenant_scoped_resource",
        "U",
    ),  # configuration.get_selected_workspaces
    ("GET", "/api/v1/configuration/{connection_id}/status"): (
        "tenant_scoped_resource",
        "U",
    ),  # configuration.get_configuration_status
    ("GET", "/api/v1/ingestion/{connection_id}/readiness"): (
        "tenant_scoped_resource",
        "U",
    ),  # ingestion.check_readiness
    ("POST", "/api/v1/ingestion/{connection_id}/runs"): (
        "customer_administrator",
        "R",
    ),  # ingestion.trigger_run
    ("GET", "/api/v1/ingestion/{connection_id}/runs"): (
        "tenant_scoped_resource",
        "U",
    ),  # ingestion.list_runs
    ("GET", "/api/v1/ingestion/runs/{run_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # ingestion.get_run_details
    ("POST", "/api/v1/ingestion/runs/{run_id}/retry"): (
        "customer_administrator",
        "R",
    ),  # ingestion.retry_run
    ("GET", "/api/v1/databricks/connections"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.list_databricks_connections
    ("POST", "/api/v1/databricks/connections/test"): (
        "credential_management",
        "R",
    ),  # databricks.test_databricks_connection_payload
    ("POST", "/api/v1/databricks/connections"): (
        "credential_management",
        "R",
    ),  # databricks.save_databricks_connection
    ("PUT", "/api/v1/databricks/connections/{connection_id}/credentials"): (
        "credential_management",
        "R",
    ),  # databricks.update_databricks_credentials
    ("GET", "/api/v1/databricks/connections/{connection_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_databricks_connection
    ("POST", "/api/v1/databricks/connections/{connection_id}/test"): (
        "credential_management",
        "U",
    ),  # databricks.test_databricks_connection
    ("GET", "/api/v1/databricks/connections/{connection_id}/discovery"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_discovery
    ("POST", "/api/v1/databricks/connections/{connection_id}/discovery/refresh"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.refresh_workspace_discovery
    ("GET", "/api/v1/databricks/connections/{connection_id}/health"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_health
    ("GET", "/api/v1/databricks/connections/{connection_id}/categories/{category}"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_category_resources
    ("GET", "/api/v1/databricks/connections/{connection_id}/unity-catalog"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_unity_catalog
    ("GET", "/api/v1/databricks/connections/{connection_id}/system-tables"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_system_tables
    ("GET", "/api/v1/databricks/connections/{connection_id}/system-tables/verification-plan"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_system_tables_verification_plan
    ("GET", "/api/v1/databricks/connections/{connection_id}/query-history"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_query_history
    ("GET", "/api/v1/databricks/connections/{connection_id}/jobs-intelligence"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_jobs_intelligence
    ("POST", "/api/v1/databricks/connections/{connection_id}/jobs-intelligence/refresh"): (
        "customer_administrator",
        "R",
    ),  # databricks.refresh_workspace_jobs_intelligence
    ("GET", "/api/v1/databricks/connections/{connection_id}/jobs/{job_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_job_detail
    ("GET", "/api/v1/databricks/connections/{connection_id}/jobs/{job_id}/runs/{run_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_job_run_detail
    ("GET", "/api/v1/databricks/connections/{connection_id}/source-intelligence"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_source_intelligence
    ("POST", "/api/v1/databricks/connections/{connection_id}/source-intelligence/refresh"): (
        "customer_administrator",
        "R",
    ),  # databricks.refresh_workspace_source_intelligence
    ("GET", "/api/v1/databricks/connections/{connection_id}/jobs/{job_id}/source"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_job_source
    ("GET", "/api/v1/databricks/connections/{connection_id}/source-intelligence/findings"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.list_workspace_source_findings
    ("GET", "/api/v1/databricks/connections/{connection_id}/compute-performance"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_compute_performance
    ("POST", "/api/v1/databricks/connections/{connection_id}/compute-performance/refresh"): (
        "customer_administrator",
        "R",
    ),  # databricks.refresh_workspace_compute_performance
    ("GET", "/api/v1/databricks/connections/{connection_id}/cost-analysis"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_cost_analysis
    ("POST", "/api/v1/databricks/connections/{connection_id}/cost-analysis/refresh"): (
        "customer_administrator",
        "R",
    ),  # databricks.refresh_workspace_cost_analysis
    ("GET", "/api/v1/databricks/connections/{connection_id}/optimization-recommendations"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_optimization_recommendations
    (
        "POST",
        "/api/v1/databricks/connections/{connection_id}/optimization-recommendations/generate",
    ): (
        "customer_administrator",
        "R",
    ),  # databricks.generate_workspace_optimization_recommendations
    (
        "POST",
        "/api/v1/databricks/connections/{connection_id}/optimization-recommendations/enrich",
    ): ("customer_administrator", "R"),  # databricks.enrich_workspace_optimization_recommendations
    ("GET", "/api/v1/databricks/connections/{connection_id}/optimization-roadmap"): (
        "tenant_scoped_resource",
        "U",
    ),  # databricks.get_workspace_optimization_roadmap
    ("POST", "/api/v1/databricks/connections/{connection_id}/jobs/{job_id}/optimize"): (
        "customer_administrator",
        "R",
    ),  # databricks.optimize_single_databricks_job
    ("GET", "/api/v1/finops/overview"): ("tenant_scoped_resource", "U"),  # finops.get_overview
    ("GET", "/api/v1/finops/cost-explorer"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_cost_explorer
    ("GET", "/api/v1/finops/query-history"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_query_history
    ("GET", "/api/v1/finops/system-tables"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_system_tables
    ("GET", "/api/v1/finops/cost-explorer/csv"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.export_cost_explorer_csv
    ("GET", "/api/v1/finops/cost-allocation"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_cost_allocation
    ("GET", "/api/v1/finops/compute-warehouses"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_compute_warehouses
    ("GET", "/api/v1/finops/ai-economics"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_ai_economics
    ("GET", "/api/v1/finops/data-storage"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_data_storage
    ("GET", "/api/v1/finops/network-cloud"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_network_cloud
    ("GET", "/api/v1/finops/optimization-advisor"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_optimization_advisor
    ("POST", "/api/v1/finops/optimization-advisor/{decision_id}/action"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.record_decision_action
    ("GET", "/api/v1/finops/forecast-budgets"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_forecast_budgets
    ("POST", "/api/v1/finops/forecast-budgets/simulate"): (
        "authenticated_application",
        "U",
    ),  # finops.simulate_scenario
    ("GET", "/api/v1/finops/anomaly-detection"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_anomaly_detection
    ("POST", "/api/v1/finops/anomalies/{anomaly_id}/status"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.update_finops_anomaly_status
    ("GET", "/api/v1/finops/governance-policies"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_governance_policies
    ("GET", "/api/v1/finops/showback-chargeback"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_showback_chargeback
    ("GET", "/api/v1/finops/workload-economics"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_workload_economics
    ("GET", "/api/v1/finops/reports-audit"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_reports_audit
    ("GET", "/api/v1/finops/settings-integrations"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_settings_integrations
    ("GET", "/api/v1/finops/kpis/{metric_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_canonical_kpi
    ("GET", "/api/v1/finops/ai-analysis/{module_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_finops_ai_analysis
    ("GET", "/api/v1/finops/ingestion/status"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_ingestion_status
    ("GET", "/api/v1/finops/ingestion/runs"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_ingestion_runs
    ("POST", "/api/v1/finops/ingestion/validate"): (
        "authenticated_application",
        "U",
    ),  # finops.validate_ingestion
    ("POST", "/api/v1/finops/ingestion/preview"): (
        "authenticated_application",
        "U",
    ),  # finops.preview_ingestion
    ("POST", "/api/v1/finops/ingestion/run"): (
        "customer_administrator",
        "R",
    ),  # finops.execute_ingestion_run
    ("POST", "/api/v1/finops/ingestion/approval-token"): (
        "customer_administrator",
        "R",
    ),  # finops.issue_approval_token
    ("POST", "/api/v1/finops/ingestion/approve-and-run"): (
        "customer_administrator",
        "R",
    ),  # finops.approve_and_run_ingestion
    ("GET", "/api/v1/finops/billing/summary"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_billing_summary
    ("GET", "/api/v1/finops/billing/usage"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_billing_usage
    ("GET", "/api/v1/finops/billing/pricing"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_billing_pricing
    ("GET", "/api/v1/finops/billing/reconciliation"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_billing_reconciliation
    ("GET", "/api/v1/finops/billing/checkpoint"): (
        "tenant_scoped_resource",
        "U",
    ),  # finops.get_billing_checkpoint
    ("POST", "/api/v1/analysis/requirements"): (
        "authenticated_application",
        "U",
    ),  # analysis.analyze_requirements
    ("POST", "/api/v1/architecture/generate"): (
        "authenticated_application",
        "U",
    ),  # architecture.generate_architecture
    ("POST", "/api/v1/pricing/simulate"): (
        "authenticated_application",
        "U",
    ),  # pricing.simulate_costs
    ("POST", "/api/v1/pricing/refresh"): (
        "authenticated_application",
        "U",
    ),  # pricing.refresh_prices
    ("GET", "/api/v1/inventory/providers/status"): (
        "authenticated_application",
        "U",
    ),  # inventory.get_providers_status
    ("GET", "/api/v1/inventory/azure/subscriptions"): (
        "tenant_scoped_resource",
        "U",
    ),  # inventory.list_azure_subscriptions
    ("GET", "/api/v1/inventory/azure/subscriptions/{subscription_id}/resource-groups"): (
        "tenant_scoped_resource",
        "U",
    ),  # inventory.list_azure_resource_groups
    ("GET", "/api/v1/inventory/azure/subscriptions/{subscription_id}/resources"): (
        "tenant_scoped_resource",
        "U",
    ),  # inventory.list_azure_resources
    ("POST", "/api/v1/inventory/azure/analyze"): (
        "tenant_scoped_resource",
        "U",
    ),  # inventory.analyze_azure_subscription
    ("GET", "/api/v1/inventory/gcp/projects"): (
        "tenant_scoped_resource",
        "U",
    ),  # inventory.list_gcp_projects
    ("POST", "/api/v1/inventory/gcp/analyze"): (
        "tenant_scoped_resource",
        "U",
    ),  # inventory.analyze_gcp_project
    ("GET", "/api/v1/inventory/aws/accounts"): (
        "tenant_scoped_resource",
        "U",
    ),  # inventory.list_aws_accounts
    ("POST", "/api/v1/inventory/aws/analyze"): (
        "tenant_scoped_resource",
        "U",
    ),  # inventory.analyze_aws_account
    ("POST", "/api/v1/inventory/compare"): (
        "authenticated_application",
        "U",
    ),  # inventory.compare_multi_cloud
    ("POST", "/api/v1/monitoring/overview"): (
        "tenant_scoped_resource",
        "U",
    ),  # monitoring.get_monitoring_overview
    ("POST", "/api/v1/monitoring/resource"): (
        "tenant_scoped_resource",
        "U",
    ),  # monitoring.get_resource_monitoring_detail
    ("POST", "/api/v1/monitoring/logs"): (
        "tenant_scoped_resource",
        "U",
    ),  # monitoring.search_monitoring_logs
    ("GET", "/api/v1/monitoring/sources"): (
        "authenticated_application",
        "U",
    ),  # monitoring.get_monitoring_sources
    ("POST", "/api/v1/monitoring/token-economics"): (
        "tenant_scoped_resource",
        "U",
    ),  # monitoring.get_token_economics
    ("GET", "/api/v1/azure/connections"): (
        "tenant_scoped_resource",
        "U",
    ),  # azure_live.list_azure_connections
    ("GET", "/api/v1/azure/connections/{connection_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # azure_live.get_azure_connection
    ("POST", "/api/v1/azure/connections"): (
        "credential_management",
        "U",
    ),  # azure_live.connect_azure
    ("POST", "/api/v1/azure/connections/{connection_id}/validate"): (
        "credential_management",
        "U",
    ),  # azure_live.validate_azure_connection
    ("DELETE", "/api/v1/azure/connections/{connection_id}"): (
        "credential_management",
        "U",
    ),  # azure_live.disconnect_azure
    ("GET", "/api/v1/azure/connections/{connection_id}/subscriptions"): (
        "tenant_scoped_resource",
        "U",
    ),  # azure_live.list_subscriptions
    (
        "GET",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/resource-groups",
    ): ("tenant_scoped_resource", "U"),  # azure_live.list_resource_groups
    (
        "GET",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/resources",
    ): ("tenant_scoped_resource", "U"),  # azure_live.list_resources
    ("GET", "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/resource"): (
        "tenant_scoped_resource",
        "U",
    ),  # azure_live.get_resource_detail
    (
        "GET",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/metrics/definitions",
    ): ("tenant_scoped_resource", "U"),  # azure_live.get_metric_definitions
    ("GET", "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/metrics"): (
        "tenant_scoped_resource",
        "U",
    ),  # azure_live.get_metric_values
    ("GET", "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/cost"): (
        "tenant_scoped_resource",
        "U",
    ),  # azure_live.get_cost
    (
        "POST",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/billing/import-csv",
    ): ("customer_administrator", "R"),  # azure_live.import_azure_billing_csv
    (
        "GET",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/billing/historical",
    ): ("tenant_scoped_resource", "U"),  # azure_live.get_azure_historical_billing
    (
        "POST",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/billing/sync",
    ): ("customer_administrator", "R"),  # azure_live.sync_azure_billing_live
    (
        "POST",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/billing/analyze-ai",
    ): ("customer_administrator", "R"),  # azure_live.analyze_azure_billing_with_ai
    (
        "GET",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/tokens/summary",
    ): ("tenant_scoped_resource", "U"),  # azure_live.get_azure_token_economics_summary
    (
        "POST",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/tokens/import-csv",
    ): ("customer_administrator", "R"),  # azure_live.import_azure_token_cost_details_csv
    (
        "POST",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/billing/import-provider-export",
    ): ("customer_administrator", "R"),  # azure_live.import_azure_provider_export
    (
        "POST",
        "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/tokens/analyze-ai",
    ): ("customer_administrator", "R"),  # azure_live.analyze_azure_token_economics_with_ai
    ("GET", "/api/v1/azure/connections/{connection_id}/subscriptions/{subscription_id}/overview"): (
        "tenant_scoped_resource",
        "U",
    ),  # azure_live.get_overview
    ("POST", "/api/v1/gcp/connections/test"): (
        "credential_management",
        "U",
    ),  # gcp.test_gcp_connection
    ("POST", "/api/v1/gcp/connections"): (
        "credential_management",
        "U",
    ),  # gcp.create_gcp_connection
    ("GET", "/api/v1/gcp/connections"): ("tenant_scoped_resource", "U"),  # gcp.list_gcp_connections
    ("GET", "/api/v1/gcp/connections/{connection_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # gcp.get_gcp_connection
    ("DELETE", "/api/v1/gcp/connections/{connection_id}"): (
        "credential_management",
        "U",
    ),  # gcp.delete_gcp_connection
    ("GET", "/api/v1/gcp/projects"): ("tenant_scoped_resource", "U"),  # gcp.list_gcp_projects
    ("GET", "/api/v1/gcp/resources"): ("tenant_scoped_resource", "U"),  # gcp.get_gcp_resources
    ("GET", "/api/v1/gcp/services/status"): (
        "tenant_scoped_resource",
        "U",
    ),  # gcp.get_gcp_services_status
    ("POST", "/api/v1/aws/connections/test"): (
        "credential_management",
        "U",
    ),  # aws.test_aws_connection
    ("POST", "/api/v1/aws/connections"): (
        "credential_management",
        "U",
    ),  # aws.create_aws_connection
    ("GET", "/api/v1/aws/connections"): ("tenant_scoped_resource", "U"),  # aws.list_aws_connections
    ("GET", "/api/v1/aws/connections/{connection_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_connection
    ("DELETE", "/api/v1/aws/connections/{connection_id}"): (
        "credential_management",
        "U",
    ),  # aws.delete_aws_connection
    ("GET", "/api/v1/aws/account"): ("tenant_scoped_resource", "U"),  # aws.get_aws_account
    ("GET", "/api/v1/aws/regions"): ("tenant_scoped_resource", "U"),  # aws.get_aws_regions
    ("GET", "/api/v1/aws/resources"): ("tenant_scoped_resource", "U"),  # aws.get_aws_resources
    ("GET", "/api/v1/aws/services/status"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_services_status
    ("GET", "/api/v1/aws/findings"): ("tenant_scoped_resource", "U"),  # aws.get_aws_findings
    ("GET", "/api/v1/aws/cost/summary"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_cost_summary
    ("GET", "/api/v1/aws/cost/trend"): ("tenant_scoped_resource", "U"),  # aws.get_aws_cost_trend
    ("GET", "/api/v1/aws/cost/breakdown"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_cost_breakdown
    ("GET", "/api/v1/aws/cost/forecast"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_cost_forecast
    ("GET", "/api/v1/aws/metrics/summary"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_metrics_summary
    ("GET", "/api/v1/aws/metrics/{resource_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_individual_resource_metrics
    ("GET", "/api/v1/aws/pricing/estimate"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_pricing_estimate
    ("GET", "/api/v1/aws/cur/readiness"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_cur_readiness
    ("GET", "/api/v1/aws/sync/health"): ("tenant_scoped_resource", "U"),  # aws.get_aws_sync_health
    ("POST", "/api/v1/aws/sync/preview"): ("customer_administrator", "R"),  # aws.preview_aws_sync
    ("POST", "/api/v1/aws/sync/approve-and-run"): (
        "customer_administrator",
        "R",
    ),  # aws.approve_and_run_aws_sync
    ("GET", "/api/v1/aws/sync/history"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_sync_history
    ("GET", "/api/v1/aws/observability/network"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_network_intelligence
    ("GET", "/api/v1/aws/observability/logs"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_logs_observability
    ("GET", "/api/v1/aws/observability/cloudtrail"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_cloudtrail_events
    ("GET", "/api/v1/aws/observability/bedrock"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_bedrock_observability
    ("GET", "/api/v1/aws/observability/cost-plan"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_observability_cost_plan
    ("GET", "/api/v1/aws/databases/intelligence"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_database_intelligence
    ("GET", "/api/v1/aws/glue/intelligence"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_glue_intelligence
    ("GET", "/api/v1/aws/ai/token-economics"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_ai_token_economics
    ("POST", "/api/v1/aws/ai/billing/sync"): (
        "customer_administrator",
        "R",
    ),  # aws.sync_aws_ai_billing
    ("POST", "/api/v1/aws/ai/billing/recover"): (
        "customer_administrator",
        "R",
    ),  # aws.recover_aws_ai_billing
    ("GET", "/api/v1/aws/ai/optimization/what-if"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_ai_what_if
    ("GET", "/api/v1/aws/ai/metrics/plan"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_ai_metrics_plan
    ("POST", "/api/v1/aws/ai/metrics/retrieve"): (
        "customer_administrator",
        "R",
    ),  # aws.retrieve_aws_ai_metrics
    ("GET", "/api/v1/aws/ai/recommendations"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_ai_recommendations
    ("POST", "/api/v1/aws/ai/recommendations/generate"): (
        "customer_administrator",
        "R",
    ),  # aws.generate_aws_ai_recommendations
    ("GET", "/api/v1/aws/compute-storage/intelligence"): (
        "tenant_scoped_resource",
        "U",
    ),  # aws.get_aws_compute_storage_intelligence
    ("GET", "/api/v1/notifications/push/config"): (
        "authenticated_application",
        "U",
    ),  # notifications.get_push_config
    # D4 (approved): per-user, owner-scoped notification management is open to any authenticated
    # user (tenant + owner derived from the token; test delivery rate-limited). Org-wide alert
    # policies, if added later, remain FinOpsAdmin-only.
    ("POST", "/api/v1/notifications/push/subscribe"): (
        "tenant_scoped_resource",
        "U",
    ),  # notifications.subscribe_push_device
    ("GET", "/api/v1/notifications/push/subscriptions"): (
        "tenant_scoped_resource",
        "U",
    ),  # notifications.list_push_subscriptions
    ("DELETE", "/api/v1/notifications/push/subscriptions/{subscription_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # notifications.delete_push_subscription
    ("POST", "/api/v1/notifications/push/test"): (
        "tenant_scoped_resource",
        "U",
    ),  # notifications.send_or_schedule_push_test
    ("POST", "/api/v1/notifications/push/test/{event_id}/cancel"): (
        "tenant_scoped_resource",
        "U",
    ),  # notifications.cancel_scheduled_push_test
    ("GET", "/api/v1/notifications/history"): (
        "tenant_scoped_resource",
        "U",
    ),  # notifications.get_notification_history
    ("GET", "/api/v1/notifications/preferences"): (
        "tenant_scoped_resource",
        "U",
    ),  # notifications.get_notification_preferences
    ("PATCH", "/api/v1/notifications/preferences"): (
        "tenant_scoped_resource",
        "U",
    ),  # notifications.update_notification_preferences
    ("PATCH", "/api/v1/notifications/{notification_id}/read"): (
        "tenant_scoped_resource",
        "U",
    ),  # notifications.mark_notification_read
    ("POST", "/api/v1/notifications/read-all"): (
        "tenant_scoped_resource",
        "U",
    ),  # notifications.mark_all_notifications_read
    ("POST", "/api/v1/workload-optimization/resource-rightsizing"): (
        "customer_administrator",
        "R",
    ),  # workload_optimization.evaluate_resource_rightsizing
    ("POST", "/api/v1/workload-optimization/ai-intelligence/analyze"): (
        "customer_administrator",
        "R",
    ),  # workload_optimization.analyze_with_unified_ai
    ("GET", "/api/v1/workload-optimization/capabilities"): (
        "authenticated_application",
        "U",
    ),  # workload_optimization.get_capabilities
    ("GET", "/api/v1/workload-optimization/workloads"): (
        "tenant_scoped_resource",
        "U",
    ),  # workload_optimization.list_workloads
    ("GET", "/api/v1/workload-optimization/workloads/{workload_id}/permissions"): (
        "tenant_scoped_resource",
        "U",
    ),  # workload_optimization.get_workload_permissions
    ("GET", "/api/v1/workload-optimization/workloads/{workload_id}/owner"): (
        "tenant_scoped_resource",
        "U",
    ),  # workload_optimization.get_workload_owner
    ("POST", "/api/v1/workload-optimization/workloads/{workload_id}/check-access"): (
        "tenant_scoped_resource",
        "U",
    ),  # workload_optimization.check_workload_access
    ("GET", "/api/v1/workload-optimization/workloads/{workload_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # workload_optimization.get_workload_detail
    ("POST", "/api/v1/access-requests"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.create_access_request
    ("POST", "/api/v1/access-requests/one-click"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.one_click_access_request
    ("POST", "/api/v1/access-requests/one-click-batch"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.one_click_batch_access_request
    ("POST", "/api/v1/access-requests/{request_id}/retry-email"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.retry_email_access_request
    ("GET", "/api/v1/access-requests"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.list_access_requests
    ("GET", "/api/v1/access-requests/{request_id}"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.get_access_request
    ("GET", "/api/v1/access-requests/{request_id}/timeline"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.get_access_request_timeline
    ("POST", "/api/v1/access-requests/{request_id}/approve"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.approve_access_request
    ("POST", "/api/v1/access-requests/{request_id}/reject"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.reject_access_request
    ("POST", "/api/v1/access-requests/{request_id}/request-information"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.request_more_information
    ("POST", "/api/v1/access-requests/{request_id}/remind"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.remind_access_request
    ("POST", "/api/v1/access-requests/{request_id}/cancel"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.cancel_access_request
    ("POST", "/api/v1/access-requests/{request_id}/revalidate"): (
        "tenant_scoped_resource",
        "U",
    ),  # access_requests.revalidate_access_request
    ("GET", "/api/v1/auth/microsoft/callback"): (
        "oauth_callback",
        "P",
    ),  # microsoft_auth.microsoft_oauth_callback
    ("GET", "/api/v1/auth/microsoft/status"): (
        "authenticated_application",
        "U",
    ),  # microsoft_auth.get_microsoft_status
    ("POST", "/api/v1/auth/microsoft/login"): (
        "credential_management",
        "U",
    ),  # microsoft_auth.initiate_microsoft_login
    ("POST", "/api/v1/auth/microsoft/disconnect"): (
        "credential_management",
        "U",
    ),  # microsoft_auth.disconnect_microsoft_account
    ("GET", "/api/v1/refresh/settings"): (
        "tenant_scoped_resource",
        "U",
    ),  # refresh.get_refresh_settings
    ("PUT", "/api/v1/refresh/settings"): (
        "customer_administrator",
        "R",
    ),  # refresh.update_refresh_settings
    ("POST", "/api/v1/refresh/settings/reset"): (
        "customer_administrator",
        "R",
    ),  # refresh.reset_refresh_settings
    ("POST", "/api/v1/refresh/pause"): (
        "customer_administrator",
        "R",
    ),  # refresh.pause_refresh_schedule
    ("POST", "/api/v1/refresh/resume"): (
        "customer_administrator",
        "R",
    ),  # refresh.resume_refresh_schedule
    ("POST", "/api/v1/refresh/trigger"): (
        "tenant_scoped_resource",
        "U",
    ),  # refresh.trigger_scoped_refresh (H.2 D3: provider_ingestion role-checked in handler)
    ("GET", "/api/v1/refresh/history"): (
        "tenant_scoped_resource",
        "U",
    ),  # refresh.get_refresh_history
    ("GET", "/api/v1/refresh/version"): (
        "tenant_scoped_resource",
        "U",
    ),  # refresh.get_data_publication_version
    ("POST", "/api/v1/refresh/presence/heartbeat"): (
        "tenant_scoped_resource",
        "U",
    ),  # refresh.presence_heartbeat
    ("POST", "/api/v1/refresh/presence/logout"): (
        "tenant_scoped_resource",
        "U",
    ),  # refresh.presence_logout
    ("GET", "/api/v1/refresh/events"): (
        "tenant_scoped_resource",
        "U",
    ),  # refresh.stream_refresh_events
    ("GET", "/"): ("minimal_health", "P"),  # main.create_app.<locals>.root
}
