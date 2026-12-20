"""Regression tests for issues found in the live AWS test of 20 Dec 2026."""

import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from xiiops_scan.collectors import _extra_so_far
from xiiops_scan.context import ScanContext
from xiiops_scan.model import CHARGING, REVIEW, Finding, ScanResult
from xiiops_scan.report import to_html, to_markdown, totals
from xiiops_scan.util import to_date


def test_to_date_uses_utc_whatever_the_local_timezone():
    # botocore hands back AWS's midnight-UTC dates as local-time datetimes.
    la = datetime(2026, 7, 29, 0, 0, tzinfo=timezone.utc).astimezone(ZoneInfo("America/Los_Angeles"))
    assert la.date() == date(2026, 7, 28)          # the bug
    assert to_date(la) == date(2026, 7, 29)        # the fix
    karachi = datetime(2026, 7, 29, 0, 0, tzinfo=timezone.utc).astimezone(ZoneInfo("Asia/Karachi"))
    assert to_date(karachi) == date(2026, 7, 29)


def _product(usagetype, usd):
    return json.dumps({
        "product": {"attributes": {"usagetype": usagetype}},
        "terms": {"OnDemand": {"t": {"priceDimensions": {"d": {"unit": "Hrs", "pricePerUnit": {"USD": usd}}}}}},
    })


class _FakePricing:
    def __init__(self, items):
        self.items = items

    def client(self, *a, **k):
        return self

    def get_products(self, **kw):
        return {"PriceList": self.items}


def test_elasticache_price_skips_extended_support_products_in_any_order():
    items = [
        _product("USE1-ExtendedSupportYr3-NodeUsage:cache.t4g.micro", "0.026"),
        _product("USE1-ExtendedSupportYr1_Yr2-NodeUsage:cache.t4g.micro", "0.013"),
        _product("NodeUsage:cache.t4g.micro", "0.016"),
    ]
    ctx = ScanContext(session=None, pricing_session=_FakePricing(items), today=date(2026, 12, 20))
    assert ctx.elasticache_node_price("us-east-1", "cache.t4g.micro") == 0.016


def test_rds_price_skips_extended_support_products():
    items = [
        _product("RDS:ExtendedSupport:Yr1-Yr2:PostgreSQL", "0.10"),
        _product("InstanceUsage:db.t4g.micro", "0.016"),
    ]
    ctx = ScanContext(session=None, pricing_session=_FakePricing(items), today=date(2026, 12, 20))
    assert ctx.rds_instance_price("us-east-1", "db.t4g.micro", "postgres", False) == 0.016


def test_extra_so_far_counts_only_since_creation():
    ctx = SimpleNamespace(now=datetime(2026, 12, 20, 19, 5, tzinfo=timezone.utc))
    created = ctx.now - timedelta(minutes=14)
    cost, hours = _extra_so_far(ctx, created, [(date(2026, 7, 29), 0.50)])
    assert hours == round(14 / 60, 2)
    assert cost == round(14 / 60 * 0.50, 2)          # cents, not $365


def test_extra_so_far_since_entering_extended_support_and_rate_steps():
    ctx = SimpleNamespace(now=datetime(2026, 3, 11, 0, 0, tzinfo=timezone.utc))
    created = datetime(2020, 1, 1, tzinfo=timezone.utc)
    # 10 days at $0.20/h, then the rate doubles for the last 0 days
    cost, hours = _extra_so_far(ctx, created, [(date(2026, 3, 1), 0.20), (date(2028, 3, 1), 0.40)])
    assert hours == 240
    assert cost == 48.0


def _result(findings):
    return ScanResult(account_id="123456789012", company="T", scanned_at="2026-12-20 19:05 UTC",
                      regions_scanned=["us-east-1"], regions_skipped={}, findings=findings,
                      actual_extended_support_charges=[], errors=[], data_sources={},
                      lifecycle_verified="2026-12-14", as_of="2026-12-20")


def test_summary_shows_now_after_and_so_far_and_hides_zero_removable():
    eks = Finding(category="version", service="EKS", resource="c1", region="us-east-1", status=CHARGING,
                  detail="d", action="a", version="Kubernetes 1.33", monthly_extra=365.0,
                  monthly_now=438.0, monthly_after=73.0, hourly_extra=0.5,
                  extra_so_far=0.12, extra_so_far_hours=0.23)
    metrics = Finding(category="metrics", service="CloudWatch Metrics", resource="15 custom metrics",
                      region="us-east-1", status=REVIEW, detail="d", action="a", monthly_extra=1.5)
    r = _result([eks, metrics])
    t = totals(r)
    assert (t["now_monthly"], t["after_monthly"], t["extra_so_far"]) == (438.0, 73.0, 0.12)
    html, md = to_html(r), to_markdown(r)
    assert "$0.00 removable" not in html and "$0.00 looks removable" not in md
    assert "What you pay now, and after the fix" in html and "What you pay now, and after the fix" in md
    assert "over 14 minutes" in html
    assert "if they keep running as they are" in html


def test_ago_wording():
    from xiiops_scan.util import ago
    assert ago(0) == "less than a minute"
    assert ago(10 / 60) == "10 minutes"
    assert ago(5) == "5 hours"


def test_eks_so_far_rounds_up_to_started_hours():
    ctx = SimpleNamespace(now=datetime(2026, 12, 20, 19, 40, tzinfo=timezone.utc))
    created = ctx.now - timedelta(minutes=10)
    cost, hours = _extra_so_far(ctx, created, [(date(2026, 7, 29), 0.50)], whole_hours=True)
    assert cost == 0.50 and hours == round(10 / 60, 2)


def test_real_scan_measures_so_far_up_to_the_actual_time():
    """Through run_scan with no --today: a cluster created seconds ago has paid one started hour."""
    import boto3
    from moto import mock_aws
    from xiiops_scan.scanner import run_scan

    with mock_aws():
        s = boto3.Session(region_name="us-east-1")
        role = s.client("iam").create_role(RoleName="r", AssumeRolePolicyDocument="{}")["Role"]["Arn"]
        s.client("eks").create_cluster(name="old", version="1.33", roleArn=role,
                                       resourcesVpcConfig={"subnetIds": ["subnet-1"]})
        r = run_scan(s, company="T", regions=["us-east-1"], services=["eks"])
    f = next(x for x in r.findings if x.resource == "old")
    assert f.status == CHARGING
    assert f.extra_so_far == 0.50          # was $0.00 when "now" was pinned to noon UTC
    assert f.extra_so_far_hours is not None and f.extra_so_far_hours < 0.1
