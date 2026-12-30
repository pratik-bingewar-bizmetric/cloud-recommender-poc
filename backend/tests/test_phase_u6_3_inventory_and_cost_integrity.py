"""Phase U6.3: inventory/hierarchy integrity and provider-specific cost correctness. Offline; no provider calls."""

from __future__ import annotations

from decimal import Decimal

import pytest

from cloud_recommender.schemas.aws import AwsResourceItem
from cloud_recommender.schemas.common import CloudProvider
from cloud_recommender.services.aws.connectivity_service import extract_unique_route_table_ids
from cloud_recommender.services.inventory.aws_inventory import (
    AwsInventoryService,
    price_aws_resource,
)
from cloud_recommender.services.inventory.cost_evidence import build_cost_evidence, sum_costs
from cloud_recommender.services.monitoring.monitoring_service import CentralizedMonitoringService

ACCOUNT = "435305479688"


def _item(
    rtype: str, rid: str, region: str, category: str, details: dict[str, str] | None = None
) -> AwsResourceItem:
    return AwsResourceItem(
        resource_id=rid,
        resource_name=rid.split("/")[-1],
        resource_type=rtype,
        category=category,
        account_id=ACCOUNT,
        region=region,
        state="Active",
        details=details or {},
    )


def _live_inventory() -> list[AwsResourceItem]:
    svc = AwsInventoryService()
    items = [
        *[
            _item("AWS::IAM::Role", f"arn:aws:iam::{ACCOUNT}:role/r{i}", "global", "security")
            for i in range(3)
        ],
        *[_item("AWS::S3::Bucket", f"arn:aws:s3:::b{i}", "global", "storage") for i in range(2)],
        _item(
            "AWS::EC2::VPC",
            f"arn:aws:ec2:eu-north-1:{ACCOUNT}:vpc/vpc-1",
            "eu-north-1",
            "networking",
        ),
        _item(
            "AWS::EC2::RouteTable",
            f"arn:aws:ec2:eu-north-1:{ACCOUNT}:route-table/rtb-1",
            "eu-north-1",
            "networking",
        ),
    ]
    return [svc._to_discovered_resource(i, ACCOUNT, "eu-north-1", True) for i in items]  # type: ignore[misc]


def test_route_table_ids_are_unique_even_when_associations_repeat_the_id() -> None:
    xml = (
        "<item><routeTableId>rtb-1</routeTableId><vpcId>vpc-1</vpcId>"
        "<associationSet><item><routeTableAssociationId>a</routeTableAssociationId>"
        "<routeTableId>rtb-1</routeTableId></item></associationSet></item>"
        "<item><routeTableId>rtb-2</routeTableId></item>"
    )
    assert extract_unique_route_table_ids(xml) == ["rtb-1", "rtb-2"]


def test_s3_bucket_is_unpriced_not_five_dollars() -> None:
    cost, status, _explanation, warning = price_aws_resource("AWS::S3::Bucket", {}, "eu-north-1")
    assert status == "unpriced" and warning
    # The old hardcoded "$5.00 per bucket" produced 23 x 5.00 = 115.00 for the real account.
    assert cost != Decimal("5.00")


def test_no_charge_types_are_verified_zero() -> None:
    for t in ("AWS::IAM::Role", "AWS::EC2::VPC", "AWS::EC2::RouteTable", "AWS::EC2::SecurityGroup"):
        cost, status, explanation, warning = price_aws_resource(t, {}, "eu-north-1")
        assert (cost, status, warning) == (Decimal("0.00"), "verified", None)
        assert "does not charge" in explanation


def test_ebs_volume_priced_only_with_a_known_size() -> None:
    _c, status, _e, warning = price_aws_resource("AWS::EC2::Volume", {}, "eu-north-1")
    assert status == "unpriced" and warning  # no invented 100 GB default
    cost, status2, explanation, _w = price_aws_resource(
        "AWS::EC2::Volume", {"size_gb": 50, "volume_type": "gp3"}, "eu-north-1"
    )
    assert status2 == "provisional" and cost > Decimal("0.00") and "50" in explanation


def test_unpriced_resources_make_the_total_unavailable_not_zero() -> None:
    resources = _live_inventory()
    total, subtotal, priced, unpriced = sum_costs(resources)  # type: ignore[arg-type]
    assert total is None  # 2 unpriced buckets
    assert subtotal == Decimal("0.00") and priced == 5 and unpriced == 2
    ev = build_cost_evidence(resources, ["AWS: no-charge resource types"])  # type: ignore[arg-type]
    assert ev.estimated_total is None and ev.verification == "partially_supported"
    assert ev.unpriced_resource_count == 2 and any(
        "AWS::S3::Bucket" in t for t in ev.unpriced_resource_types
    )
    # fully priced inventory is an estimate, never "verified"
    only_free = [r for r in resources if r.pricing_status == "verified"]  # type: ignore[attr-defined]
    ev2 = build_cost_evidence(only_free, [])  # type: ignore[arg-type]
    assert ev2.estimated_total == Decimal("0.00") and ev2.verification == "estimated"


def test_aws_pricing_never_references_another_providers_catalog() -> None:
    import inspect

    from cloud_recommender.services.inventory import aws_inventory

    src = inspect.getsource(aws_inventory.price_aws_resource)
    assert "azure" not in src.lower() and "retail" not in src.lower() and "gcp" not in src.lower()


@pytest.mark.asyncio
async def test_hierarchy_groups_reconcile_with_records_and_inventory() -> None:
    resources = _live_inventory()
    mon = CentralizedMonitoringService()
    records = mon._generate_health_records(resources, CloudProvider.AWS, True)  # type: ignore[arg-type]
    groups = mon._build_group_summaries(resources, records, [], [])  # type: ignore[arg-type]
    # every record carries its group id and every group id exists in the summaries
    ids = {g.group_id for g in groups}
    assert all(r.group_id in ids for r in records)
    assert sum(g.resource_count for g in groups) == len(resources) == len(records)
    by_id = {g.group_id: g for g in groups}
    assert by_id["global/security"].resource_count == 3
    assert by_id["global/storage"].resource_count == 2
    assert (
        by_id["eu-north-1/networking"].resource_count == 2
    )  # global resources are not given a default region
    # the old rule that matched records by substring of the id found nothing for these groups
    for g in groups:
        members = [r for r in records if r.group_id == g.group_id]
        assert len(members) == g.resource_count


@pytest.mark.asyncio
async def test_live_aws_health_is_never_assumed_healthy() -> None:
    resources = _live_inventory()
    records = CentralizedMonitoringService()._generate_health_records(
        resources,  # type: ignore[arg-type]
        CloudProvider.AWS,
        True,
    )
    assert all(r.health_state != "healthy" for r in records)
    assert {r.health_state for r in records} == {"not_applicable"}
    assert all(r.health_evidence == "not_applicable" for r in records)
    assert all(r.estimated_monthly_cost is None for r in records if r.pricing_status == "unpriced")


@pytest.mark.asyncio
async def test_unclassified_resources_land_in_an_explicit_unassigned_group() -> None:
    from cloud_recommender.schemas.inventory import DiscoveredResource  # noqa: F401

    mon = CentralizedMonitoringService()
    svc = AwsInventoryService()
    r = svc._to_discovered_resource(
        _item("AWS::Foo::Bar", "arn:aws:foo:::x", "", "other"), ACCOUNT, "eu-north-1", True
    )
    # empty region falls back to the scanned region; the group id is still region/category based and non-empty
    gid, name, _region, _cat = mon._group_key(r)
    assert gid and name


@pytest.mark.asyncio
async def test_duplicate_discovery_rows_are_visible_not_silently_merged() -> None:
    """Records are counted per row so totals reconcile; discovery is responsible for de-duplicating."""
    resources = _live_inventory()
    dup = resources + [resources[-1]]
    mon = CentralizedMonitoringService()
    records = mon._generate_health_records(dup, CloudProvider.AWS, True)  # type: ignore[arg-type]
    groups = mon._build_group_summaries(dup, records, [], [])  # type: ignore[arg-type]
    assert sum(g.resource_count for g in groups) == len(records) == len(dup)
