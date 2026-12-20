from datetime import date

import pytest

from xiiops_scan import azure, gcp
from xiiops_scan.cloudcli import CliError
from xiiops_scan.model import CHARGING, FORCED, REVIEW, RISK, UPCOMING
from xiiops_scan.report import to_html, to_markdown, totals

TODAY = date(2026, 12, 17)


def fake(responses):
    """Runner that answers by matching the start of the argument list."""
    def run(args):
        for prefix, value in responses.items():
            if tuple(args[: len(prefix)]) == prefix:
                if isinstance(value, Exception):
                    raise value
                return value
        return []
    return run


GCP = {
    ("sql", "instances", "list"): [
        {"name": "orders", "region": "us-central1", "databaseVersion": "POSTGRES_12",
         "settings": {"tier": "db-custom-4-16384", "availabilityType": "REGIONAL", "activationPolicy": "ALWAYS"}},
        {"name": "shop", "region": "us-central1", "databaseVersion": "MYSQL_8_0",
         "settings": {"tier": "db-n1-standard-2", "availabilityType": "ZONAL", "activationPolicy": "ALWAYS"}},
        {"name": "tiny", "region": "us-central1", "databaseVersion": "MYSQL_5_7",
         "settings": {"tier": "db-f1-micro", "availabilityType": "ZONAL", "activationPolicy": "NEVER"}},
        {"name": "new", "region": "us-central1", "databaseVersion": "POSTGRES_17",
         "settings": {"tier": "db-custom-2-8192"}},
    ],
    ("container", "clusters", "list"): [
        {"name": "ext-old", "location": "us-central1", "currentMasterVersion": "1.33.5-gke.100",
         "releaseChannel": {"channel": "EXTENDED"}},
        {"name": "ext-next", "location": "us-central1", "currentMasterVersion": "1.34.2-gke.1",
         "releaseChannel": {"channel": "EXTENDED"}},
        {"name": "reg", "location": "us-central1-a", "currentMasterVersion": "1.34.2-gke.1",
         "releaseChannel": {"channel": "REGULAR"}},
        {"name": "fresh", "location": "us-central1-a", "currentMasterVersion": "1.36.1-gke.1",
         "releaseChannel": {"channel": "STABLE"}},
    ],
    ("logging", "buckets", "list"): [
        {"name": "projects/p1/locations/global/buckets/_Required", "retentionDays": 400},
        {"name": "projects/p1/locations/global/buckets/_Default", "retentionDays": 365},
        {"name": "projects/p1/locations/global/buckets/short", "retentionDays": 30},
    ],
}


def by(findings, name):
    return next(f for f in findings if f.resource.endswith("/" + name))


def test_gcp_cloud_sql():
    r = gcp.run_gcp_scan(company="T", projects=["p1"], run=fake(GCP), today=TODAY)
    orders = by(r.findings, "orders")
    assert orders.status == CHARGING
    assert orders.monthly_extra == pytest.approx(4 * 0.07 * 2 * 730)        # HA doubles
    assert orders.future_monthly_extra == pytest.approx(4 * 0.14 * 2 * 730)  # year three
    assert orders.when == date(2027, 2, 1)
    shop = by(r.findings, "shop")
    assert shop.status == UPCOMING and shop.when == date(2027, 1, 1)
    assert shop.future_monthly_extra == pytest.approx(2 * 0.07 * 730)
    tiny = by(r.findings, "tiny")
    assert tiny.status == CHARGING and tiny.monthly_extra == 0.0          # stopped
    assert not any(f.resource.endswith("/new") for f in r.findings)      # PG17 too far away


def test_gcp_gke():
    r = gcp.run_gcp_scan(company="T", projects=["p1"], run=fake(GCP), today=TODAY)
    old = by(r.findings, "ext-old")
    assert old.status == CHARGING and old.monthly_extra == 365.0 and old.when == date(2027, 6, 12)
    nxt = by(r.findings, "ext-next")
    assert nxt.status == UPCOMING and nxt.when == date(2027, 1, 25)
    reg = by(r.findings, "reg")
    assert reg.status == RISK and reg.monthly_extra is None
    assert not any(f.resource.endswith("/fresh") for f in r.findings)


def test_gcp_logging_and_report():
    r = gcp.run_gcp_scan(company="T", projects=["p1"], run=fake(GCP), today=TODAY)
    logs = [f for f in r.findings if f.service == "Cloud Logging"]
    assert [f.resource for f in logs] == ["p1/_Default"]
    t = totals(r)
    assert t["charging_monthly"] == pytest.approx(408.8 + 365.0)
    html = to_html(r)
    assert "Google Cloud project p1" in html and "AWS account" not in html
    assert "Automatic upgrades Google" in html
    assert "Google Cloud project p1" in to_markdown(r)


def test_gcp_errors_are_notes():
    run = fake({("sql", "instances", "list"): CliError("Cloud SQL Admin API has not been used in project p1")})
    r = gcp.run_gcp_scan(company="T", projects=["p1"], run=run, checks=["cloudsql"], today=TODAY)
    assert r.findings == [] and "Cloud SQL Admin API" in r.errors[0]


def test_sql_vcpus():
    assert gcp.sql_vcpus("db-custom-8-32768") == 8
    assert gcp.sql_vcpus("db-n1-highmem-16") == 16
    assert gcp.sql_vcpus("db-perf-optimized-N-4") == 4
    assert gcp.sql_vcpus("db-f1-micro") is None


AZ = {
    ("mysql", "flexible-server", "list"): [
        {"name": "billing", "resourceGroup": "rg", "location": "eastus", "version": "5.7",
         "sku": {"name": "Standard_D4ds_v4"}, "highAvailability": {"mode": "ZoneRedundant"}, "state": "Ready"},
        {"name": "app", "resourceGroup": "rg", "location": "eastus", "version": "8.0.21",
         "sku": {"name": "Standard_D2ds_v4"}, "highAvailability": {"mode": "Disabled"}, "state": "Ready"},
        {"name": "new", "resourceGroup": "rg", "location": "eastus", "version": "8.4",
         "sku": {"name": "Standard_D2ds_v4"}},
    ],
    ("postgres", "flexible-server", "list"): [
        {"name": "legacy", "resourceGroup": "rg", "location": "westeurope", "version": "12",
         "sku": {"name": "Standard_E8ds_v5"}, "highAvailability": {"mode": "Disabled"}, "state": "Stopped"},
        {"name": "pg14", "resourceGroup": "rg", "location": "westeurope", "version": "14",
         "sku": {"name": "Standard_B1ms"}, "state": "Ready"},
    ],
    ("aks", "list"): [
        {"name": "lts", "resourceGroup": "rg", "location": "eastus", "kubernetesVersion": "1.30.4",
         "sku": {"tier": "Premium"}, "supportPlan": "AKSLongTermSupport"},
        {"name": "std", "resourceGroup": "rg", "location": "eastus", "kubernetesVersion": "1.33.1",
         "sku": {"tier": "Standard"}, "supportPlan": "KubernetesOfficial"},
    ],
    ("monitor", "log-analytics", "workspace", "list"): [
        {"name": "logs-prod", "resourceGroup": "rg", "location": "eastus", "retentionInDays": 730},
        {"name": "logs-dev", "resourceGroup": "rg", "location": "eastus", "retentionInDays": 30},
    ],
}


def test_azure_without_rate_counts_vcore_hours():
    r = azure.run_azure_scan(company="T", subscriptions=["sub-1"], run=fake(AZ), today=TODAY)
    billing = by(r.findings, "billing")
    assert billing.status == CHARGING and billing.monthly_extra is None
    assert any("8 billed vCores = 5,840 vCore-hours" in n for n in billing.notes)
    app = by(r.findings, "app")
    assert app.status == UPCOMING and app.when == date(2027, 2, 1)
    assert not any(f.resource.endswith("/new") for f in r.findings)
    legacy = by(r.findings, "legacy")
    assert legacy.status == CHARGING and legacy.monthly_extra == 0.0     # stopped
    assert by(r.findings, "pg14").when == date(2027, 2, 1)
    assert by(r.findings, "lts").status == REVIEW
    assert not any(f.resource.endswith("/std") for f in r.findings)
    assert [f.resource for f in r.findings if f.service == "Log Analytics"] == ["rg/logs-prod"]
    assert totals(r)["unpriced"] >= 2
    html = to_html(r)
    assert "Azure subscription sub-1" in html and "not priced (see notes)" in html
    t = totals(r)
    assert t["charging_vcores"] == 8 and t["upcoming_vcores"] == 3      # billing (HA) now; app + pg14 soon
    assert "vCores</span>" in html and "$0.00<span" not in html


def test_azure_with_rate():
    r = azure.run_azure_scan(company="T", subscriptions=["sub-1"], run=fake(AZ), rate=0.1, today=TODAY)
    assert by(r.findings, "billing").monthly_extra == pytest.approx(8 * 730 * 0.1)
    assert by(r.findings, "app").future_monthly_extra == pytest.approx(2 * 730 * 0.1)


def test_sku_vcores():
    assert azure.sku_vcores("Standard_D4ds_v4") == 4
    assert azure.sku_vcores("Standard_B1ms") == 1
    assert azure.sku_vcores("Standard_E16ads_v5") == 16
    assert azure.sku_vcores("") is None


def test_cli_rejects_missing_tool(monkeypatch, capsys):
    from xiiops_scan import cli
    monkeypatch.setattr("xiiops_scan.cloudcli.available", lambda tool: False)
    assert cli.main(["--cloud", "gcp"]) == 2
    assert "Cloud Shell" in capsys.readouterr().out
