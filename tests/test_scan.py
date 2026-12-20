import io
import json
import zipfile
from datetime import date

import boto3
import pytest
from moto import mock_aws

from xiiops_scan import lifecycle as L
from xiiops_scan.context import ScanContext
from xiiops_scan.model import CHARGING, FORCED, RISK, UPCOMING
from xiiops_scan.report import to_html, to_json, to_markdown, totals
from xiiops_scan.scanner import run_scan
from xiiops_scan.lifecycle import custom_metric_monthly_cost
from xiiops_scan.util import major_version, vcpus_for_instance_class

TODAY = date(2026, 12, 14)
R = "us-east-1"


def _zip():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("app.py", "def handler(e, c):\n    return 1\n")
    return buf.getvalue()


def _build_account():
    s = boto3.Session(region_name=R)
    iam = s.client("iam")
    role = iam.create_role(RoleName="r", AssumeRolePolicyDocument="{}")["Role"]["Arn"]
    eks = s.client("eks")
    for name, ver in [("prod-old", "1.33"), ("prod-next", "1.35"), ("prod-new", "1.37")]:
        eks.create_cluster(name=name, version=ver, roleArn=role,
                           resourcesVpcConfig={"subnetIds": ["subnet-1"]})
    rds = s.client("rds")
    rds.create_db_instance(DBInstanceIdentifier="orders-pg12", Engine="postgres", EngineVersion="12.22",
                           DBInstanceClass="db.r6g.xlarge", MultiAZ=True, AllocatedStorage=20,
                           MasterUsername="u", MasterUserPassword="password123")
    rds.create_db_instance(DBInstanceIdentifier="billing-pg14", Engine="postgres", EngineVersion="14.15",
                           DBInstanceClass="db.m6g.large", AllocatedStorage=20,
                           MasterUsername="u", MasterUserPassword="password123")
    rds.create_db_instance(DBInstanceIdentifier="legacy-mysql", Engine="mysql", EngineVersion="8.0.40",
                           DBInstanceClass="db.t3.medium", AllocatedStorage=20,
                           MasterUsername="u", MasterUserPassword="password123")
    ec = s.client("elasticache")
    ec.create_cache_cluster(CacheClusterId="sessions", Engine="redis", EngineVersion="6.2.6",
                            CacheNodeType="cache.m5.large", NumCacheNodes=1)
    ec.create_cache_cluster(CacheClusterId="old-cache", Engine="redis", EngineVersion="5.0.6",
                            CacheNodeType="cache.t3.small", NumCacheNodes=1)
    lam = s.client("lambda")
    lam.create_function(FunctionName="nightly-job", Runtime="python3.9", Role=role,
                        Handler="app.handler", Code={"ZipFile": _zip()})
    lam.create_function(FunctionName="api", Runtime="python3.13", Role=role,
                        Handler="app.handler", Code={"ZipFile": _zip()})
    logs = s.client("logs")
    logs.create_log_group(logGroupName="/ecs/api-prod")
    logs.create_log_group(logGroupName="/aws/lambda/kept")
    logs.put_retention_policy(logGroupName="/aws/lambda/kept", retentionInDays=30)
    cw = s.client("cloudwatch")
    cw.put_metric_data(Namespace="App/Orders",
                       MetricData=[{"MetricName": f"m{i}", "Value": 1.0} for i in range(25)])
    return s


@pytest.fixture
def aws(monkeypatch):
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
    monkeypatch.setenv("AWS_DEFAULT_REGION", R)
    with mock_aws():
        yield _build_account()


def _by(result, resource_prefix):
    return [f for f in result.findings if f.resource.startswith(resource_prefix)]


def test_end_to_end(aws, monkeypatch):
    monkeypatch.setattr(ScanContext, "elasticache_node_price", lambda self, region, nt: {"cache.m5.large": 0.156, "cache.t3.small": 0.034}.get(nt))
    res = run_scan(aws, company="Test Co", regions=[R], today=TODAY)

    old = _by(res, "prod-old")[0]
    assert old.status == CHARGING and old.monthly_extra == 365.0
    assert old.when == date(2027, 7, 29)
    nxt = _by(res, "prod-next")[0]
    assert nxt.status == UPCOMING and nxt.when == date(2027, 3, 27) and nxt.future_monthly_extra == 365.0
    assert not _by(res, "prod-new")

    pg12 = _by(res, "orders-pg12")[0]
    # 4 vCPU x2 (Multi-AZ) x $0.10 x 730
    assert pg12.status == CHARGING and pg12.monthly_extra == 584.0
    assert pg12.when == date(2027, 3, 1) and pg12.future_monthly_extra == 1168.0
    pg14 = _by(res, "billing-pg14")[0]
    assert pg14.status == UPCOMING and pg14.when == date(2027, 3, 1) and pg14.future_monthly_extra == 146.0
    my = _by(res, "legacy-mysql")[0]
    assert my.status == CHARGING and my.monthly_extra == 146.0

    sess = _by(res, "sessions")[0]
    assert sess.status == UPCOMING and sess.when == date(2027, 2, 1)
    assert sess.future_monthly_extra == round(0.156 * 0.8 * 730, 2)
    oc = _by(res, "old-cache")[0]
    assert oc.status == CHARGING and oc.monthly_extra == round(0.034 * 0.8 * 730, 2)

    lam = [f for f in res.findings if f.service == "Lambda"]
    assert len(lam) == 1 and lam[0].status == RISK and lam[0].version == "python3.9"

    met = [f for f in res.findings if f.service == "CloudWatch Metrics"]
    assert met and met[0].monthly_extra == round(15 * 0.30, 2)

    t = totals(res)
    assert t["charging_monthly"] == round(365 + 584 + 146 + 0.034 * 0.8 * 730, 2)

    html = to_html(res)
    assert "Test Co" in html and "orders-pg12" in html and "<script" not in html
    json.loads(to_json(res))
    assert "Fix plan" in to_markdown(res)


def test_forced_upgrade_when_extended_support_disabled(aws, monkeypatch):
    real_client = ScanContext.client

    def client(self, service, region):
        c = real_client(self, service, region)
        if service == "eks":
            orig = c.describe_cluster

            def describe_cluster(**kw):
                out = orig(**kw)
                out["cluster"]["upgradePolicy"] = {"supportType": "STANDARD"}
                return out
            c.describe_cluster = describe_cluster
        return c

    monkeypatch.setattr(ScanContext, "client", client)
    res = run_scan(aws, company="X", regions=[R], services=["eks"], today=TODAY)
    nxt = _by(res, "prod-next")[0]
    assert nxt.status == FORCED and nxt.when == date(2027, 3, 27)
    assert res.findings[0].resource == "prod-next"  # forced upgrades come first in the fix plan


def test_totals_only_count_rises_within_six_months(aws):
    res = run_scan(aws, company="X", regions=[R], services=["rds"], today=TODAY)
    t = totals(res)
    # PG12 rises by 584 on 1 Mar 2027 (inside 6 months); PG14 starts at 146 on 1 Mar 2027;
    # MySQL 8.0 rises in Aug 2028 (outside), so it is not counted.
    assert t["upcoming_monthly"] == 584.0 + 146.0


def test_fix_order_puts_urgent_first(aws):
    res = run_scan(aws, company="X", regions=[R], today=date(2027, 2, 1))
    # by Feb 2027, EKS 1.32 would be forced soon; with our fixtures the first item is a charging/forced item
    assert res.findings[0].status in (CHARGING, FORCED)


def test_helpers():
    assert vcpus_for_instance_class("db.r6g.large") == 2
    assert vcpus_for_instance_class("db.m5.2xlarge") == 8
    assert vcpus_for_instance_class("db.t3.micro") == 2
    assert vcpus_for_instance_class("db.r6g.24xlarge") == 96
    assert vcpus_for_instance_class("db.serverless") is None
    assert major_version("aurora-mysql", "8.0.mysql_aurora.3.04.0") == "8.0"
    assert major_version("aurora-mysql", "5.7.mysql_aurora.2.11.2") == "5.7"
    assert major_version("postgres", "14.10") == "14"
    assert custom_metric_monthly_cost(10) == 0
    assert custom_metric_monthly_cost(10_010) == 3000.0


def test_lifecycle_tables_are_consistent():
    for table in [L.EKS, *L.RDS.values(), L.ELASTICACHE_REDIS]:
        for v, w in table.items():
            # EKS bills from the end-of-standard-support day itself; RDS and ElastiCache from the day after.
            assert w.es_start is None or w.es_start >= w.std_end, v
            assert w.es_end is None or w.es_start is None or w.es_end > w.es_start, v
            assert w.y3_start is None or (w.es_start < w.y3_start < w.es_end), v
