"""Compare a provider-CLI resource inventory with the application's inventory by canonical resource id (U6.3).

The result lists matched, missing (in the CLI list only), additional (in the app only) and explicitly
excluded ids with reasons, plus both observation timestamps. It never forces the two counts to agree.
Azure resource ids are case-insensitive, so ids are compared case-folded and trimmed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime


def canonical_id(resource_id: str) -> str:
    return resource_id.strip().rstrip("/").lower()


@dataclass(frozen=True)
class InventoryReconciliation:
    cli_count: int
    app_count: int
    matched: list[str]
    missing_from_app: list[str]
    additional_in_app: list[str]
    excluded: dict[str, str]
    duplicate_cli_ids: list[str]
    duplicate_app_ids: list[str]
    cli_observed_at: datetime | None
    app_observed_at: datetime | None
    explained: bool = field(default=False)
    summary: str = ""


def reconcile_inventories(
    cli_ids: Iterable[str],
    app_ids: Iterable[str],
    exclusion_reasons: Mapping[str, str] | None = None,
    cli_observed_at: datetime | None = None,
    app_observed_at: datetime | None = None,
) -> InventoryReconciliation:
    """`exclusion_reasons` maps a resource id (any case) to why the app intentionally does not list it."""
    cli_list = [canonical_id(i) for i in cli_ids]
    app_list = [canonical_id(i) for i in app_ids]
    cli, app = set(cli_list), set(app_list)
    reasons = {canonical_id(k): v for k, v in (exclusion_reasons or {}).items()}
    missing_all = sorted(cli - app)
    excluded = {i: reasons[i] for i in missing_all if i in reasons}
    missing = [i for i in missing_all if i not in excluded]
    additional = sorted(app - cli)

    def dup(xs: list[str]) -> list[str]:
        return sorted({i for i in xs if xs.count(i) > 1})

    explained = not missing and not additional
    if explained and excluded:
        summary = f"The {len(cli_list)}-resource CLI inventory differs by {len(excluded)} intentionally excluded resource(s)."
    elif explained:
        summary = "Both inventories contain the same resources."
    else:
        summary = (
            f"{len(missing)} CLI resource(s) are unexplained-missing from the application and "
            f"{len(additional)} application resource(s) are not in the CLI list."
        )
    return InventoryReconciliation(
        cli_count=len(cli_list),
        app_count=len(app_list),
        matched=sorted(cli & app),
        missing_from_app=missing,
        additional_in_app=additional,
        excluded=excluded,
        duplicate_cli_ids=dup(cli_list),
        duplicate_app_ids=dup(app_list),
        cli_observed_at=cli_observed_at,
        app_observed_at=app_observed_at,
        explained=explained,
        summary=summary,
    )
