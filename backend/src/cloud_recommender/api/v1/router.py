from fastapi import APIRouter, Depends

from cloud_recommender.api.routes.access_requests import (
    router as access_requests_router,
)
from cloud_recommender.api.routes.analysis import router as analysis_router
from cloud_recommender.api.routes.architecture import router as architecture_router
from cloud_recommender.api.routes.auth import router as auth_router
from cloud_recommender.api.routes.aws import router as aws_router
from cloud_recommender.api.routes.azure_live import router as azure_live_router
from cloud_recommender.api.routes.catalog import router as catalog_router
from cloud_recommender.api.routes.configuration import router as configuration_router
from cloud_recommender.api.routes.connections import router as connections_router
from cloud_recommender.api.routes.databricks import router as databricks_router
from cloud_recommender.api.routes.finops import router as finops_router
from cloud_recommender.api.routes.gcp import router as gcp_router
from cloud_recommender.api.routes.health import router as health_router
from cloud_recommender.api.routes.ingestion import router as ingestion_router
from cloud_recommender.api.routes.inventory import router as inventory_router
from cloud_recommender.api.routes.microsoft_auth import (
    callback_router as microsoft_auth_callback_router,
)
from cloud_recommender.api.routes.microsoft_auth import (
    router as microsoft_auth_router,
)
from cloud_recommender.api.routes.monitoring import router as monitoring_router
from cloud_recommender.api.routes.notifications import router as notifications_router
from cloud_recommender.api.routes.pricing import router as pricing_router
from cloud_recommender.api.routes.refresh import router as refresh_router
from cloud_recommender.api.routes.workload_optimization import (
    router as workload_optimization_router,
)
from cloud_recommender.core.auth import enforce_route_policy
from cloud_recommender.services.connections.authorization import authorize_route_connection

api_v1_router = APIRouter()

# Health endpoints mounted under /api/v1 (Public - no auth required for liveness/readiness probes)
api_v1_router.include_router(health_router, prefix="", tags=["Health"])

# Catalog endpoints mounted under /api/v1/catalog (Public service catalog)
api_v1_router.include_router(catalog_router)

# Service Principal-only authentication and application sessions mounted under /api/v1/auth
api_v1_router.include_router(auth_router)

# Protected routes: Entra authentication + client/scope/role policy (core.auth.enforce_route_policy)
auth_deps = [Depends(enforce_route_policy)]
# Phase 05.8-H.2 (D2): routers whose operations take a client-supplied connection_id (path, query
# or a declared query default) authorize it centrally BEFORE the handler touches credentials,
# records or caches: 404 for another tenant's (or an unknown) connection, 403 for missing tenant.
connection_deps = [*auth_deps, Depends(authorize_route_connection)]

# Connection and authentication lifecycle endpoints mounted under /api/v1/connections
api_v1_router.include_router(connections_router, dependencies=auth_deps)

# Multi-cloud resource selection & Databricks configuration mounted under /api/v1/configuration
api_v1_router.include_router(configuration_router, dependencies=connection_deps)

# Scope-aware ingestion & configuration enforcement mounted under /api/v1/ingestion
api_v1_router.include_router(ingestion_router, dependencies=connection_deps)

# Databricks multi-workspace connectivity & discovery mounted under /api/v1/databricks
api_v1_router.include_router(databricks_router, dependencies=connection_deps)

# Azure Databricks FinOps Command Center (15 modules) mounted under /api/v1/finops
api_v1_router.include_router(finops_router, dependencies=connection_deps)

# Phase A & B Analysis, Architecture, Pricing, Inventory, and Monitoring routes
api_v1_router.include_router(analysis_router, dependencies=auth_deps)
api_v1_router.include_router(architecture_router, dependencies=auth_deps)
api_v1_router.include_router(pricing_router, dependencies=auth_deps)
api_v1_router.include_router(inventory_router, dependencies=auth_deps)
api_v1_router.include_router(monitoring_router, dependencies=auth_deps)

# Live Azure connection demo: user-supplied service principal, owner-bound sessions
api_v1_router.include_router(azure_live_router, dependencies=connection_deps)

# Google Cloud Platform (GCP) Service Account authentication, connectivity, and discovery
api_v1_router.include_router(gcp_router, dependencies=auth_deps)

# Amazon Web Services (AWS) authentication, connectivity, resource discovery, and findings
api_v1_router.include_router(aws_router, dependencies=auth_deps)

# Cross-Platform Web Push & Notification Outbox APIs (Phase N1)
api_v1_router.include_router(notifications_router, dependencies=auth_deps)

# Unified Multi-Cloud Workload Optimization & Access Request Management (Phase D9)
api_v1_router.include_router(workload_optimization_router, dependencies=connection_deps)
api_v1_router.include_router(access_requests_router, dependencies=auth_deps)

# Optional Microsoft Organizational SSO (Phase D9.3)
api_v1_router.include_router(microsoft_auth_callback_router)
api_v1_router.include_router(microsoft_auth_router, dependencies=auth_deps)

# Customer-configurable automatic refresh & universal manual refresh (Phase 05.8-G)
api_v1_router.include_router(refresh_router, dependencies=connection_deps)
