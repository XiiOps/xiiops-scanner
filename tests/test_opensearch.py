from datetime import date

import boto3
import pytest
from moto import mock_aws

from xiiops_scan import lifecycle as L
from xiiops_scan.collectors import scan_opensearch
from xiiops_scan.context import ScanContext
from xiiops_scan.model import CHARGING, UPCOMING
from xiiops_scan.util import nih_factor

R = "us-east-1"
PRICE = {"m7g.medium.search": 0.068, "m7g.large.search": 0.136}


@pytest.fixture
def scan(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing", "AWS_DEFAULT_REGION": R}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(ScanContext, "opensearch_instance_price", lambda self, region, t: PRICE.get(t))
    with mock_aws():
        s = boto3.Session(region_name=R)

        def run(domains, today=date(2026, 12, 31)):
            c = s.client("opensearch")
            for name, version, cfg in domains:
                c.create_domain(DomainName=name, EngineVersion=version, ClusterConfig=cfg)
            return {f.resource: f for f in scan_opensearch(ScanContext(s, today=today), R)}

        yield run


def _nodes(n, t="m7g.medium.search", **kw):
    return {"InstanceType": t, "InstanceCount": n, **kw}


def test_fee_equals_instance_price_since_november_2026(scan):
    f = scan([("logs", "OpenSearch_2.5", _nodes(3))])["logs"]
    assert f.status == CHARGING
    assert f.monthly_extra == round(3 * 0.068 * 730, 2)
    assert f.monthly_now == round(2 * f.monthly_after, 2)
    assert f.when == date(2027, 11, 7) and "2.19" in f.action and not f.estimated


def test_flat_fee_versions(scan):
    # The AWS example: m7g.medium for 24 hours is 0.0065 x 24 x 2 = $0.312
    f = scan([("old", "Elasticsearch_5.6", _nodes(1))])["old"]
    assert round(f.hourly_extra * 24, 3) == 0.312
    # before November 2026 every old version paid the flat fee, with the rise ahead
    f = scan([("early", "Elasticsearch_7.4", _nodes(1))], today=date(2026, 10, 1))["early"]
    assert f.monthly_extra == round(0.0065 * 2 * 730, 2)
    assert f.when == date(2026, 11, 7) and f.future_monthly_extra == round(0.068 * 730, 2)


def test_masters_counted_and_flagged(scan):
    f = scan([("mstr", "Elasticsearch_7.1", _nodes(2, "m7g.large.search", DedicatedMasterEnabled=True,
                                               DedicatedMasterCount=3, DedicatedMasterType="m7g.medium.search"))])["mstr"]
    assert f.monthly_extra == round((2 * 0.136 + 3 * 0.068) * 730, 2)
    assert f.estimated


def test_supported_versions_and_missing_price(scan):
    found = scan([(f"dom{i}", "OpenSearch_2.19", _nodes(1)) for i in range(6)]
                 + [("new", "OpenSearch_3.1", _nodes(1)), ("nop", "OpenSearch_1.2", _nodes(1, "r5.large.search"))])
    assert set(found) == {"nop"}
    assert found["nop"].monthly_extra is None and any("not estimated" in n for n in found["nop"].notes)


def test_upcoming_from_mid_2027(scan):
    f = scan([("next", "OpenSearch_2.19", _nodes(1))], today=date(2027, 8, 1))["next"]
    assert f.status == UPCOMING and f.when == date(2027, 11, 7)
    assert f.future_monthly_extra == round(0.0065 * 2 * 730, 2) and "3.x" in f.action


def test_version_table():
    w = lambda e, v: L.opensearch_window(e, v)
    assert w("Elasticsearch", "7.10").es_end == date(2030, 11, 7)
    assert w("Elasticsearch", "7.8").full_start and not w("Elasticsearch", "7.9").full_start
    assert w("Elasticsearch", "6.7").full_start and not w("Elasticsearch", "6.8").full_start
    assert w("OpenSearch", "2.9").full_start and not w("OpenSearch", "2.11").full_start
    assert w("OpenSearch", "3.1") is None and w("OpenSearch", "bad") is None
    assert [nih_factor(f"m7g.{s}.search") for s in ("medium", "large", "xlarge", "2xlarge", "12xlarge")] == [2, 4, 8, 16, 96]
