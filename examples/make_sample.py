"""Build the sample reports in examples/ from fictional, mocked accounts (no real cloud calls)."""

import os
import sys
from datetime import date, datetime, timezone
from pathlib import Path

os.environ.update(AWS_ACCESS_KEY_ID="x", AWS_SECRET_ACCESS_KEY="x", AWS_DEFAULT_REGION="us-east-1")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from moto import mock_aws  # noqa: E402

from test_scan import _build_account  # noqa: E402
from xiiops_scan import collectors  # noqa: E402
from xiiops_scan.context import ScanContext  # noqa: E402
from xiiops_scan.report import to_html, to_markdown  # noqa: E402
from xiiops_scan.scanner import run_scan  # noqa: E402

GB = 1024 ** 3
PRICES = {"cache.m5.large": 0.156, "cache.t3.small": 0.034}  # sample values for the fictional account
ScanContext.elasticache_node_price = lambda self, region, nt: PRICES.get(nt)
# Sample on-demand instance prices for the fictional databases (hourly, US East); a real scan
# reads them from the AWS Price List API.
RDS_PRICES = {("db.r6g.xlarge", True): 0.90, ("db.m6g.large", False): 0.152, ("db.t3.medium", False): 0.068}
ScanContext.rds_instance_price = lambda self, region, cls, engine, multi_az: RDS_PRICES.get((cls, multi_az))

# The mocked resources are created "now"; give the sample a realistic history so the
# "extra paid so far" column counts from when each one entered extended support.
_real_so_far = collectors._extra_so_far
collectors._extra_so_far = lambda ctx, created, segments, whole_hours=False: _real_so_far(
    ctx, datetime(2024, 1, 1, tzinfo=timezone.utc), segments, whole_hours)
collectors._incoming_bytes_7d = lambda ctx, region, names: {"/ecs/api-prod": 140 * GB}

_real = collectors._paginate


def _paginate(client, op, key, **kw):
    for item in _real(client, op, key, **kw):
        if op == "describe_log_groups" and item["logGroupName"] == "/ecs/api-prod":
            item = {**item, "storedBytes": 2600 * GB}
        yield item


collectors._paginate = _paginate

with mock_aws():
    s = _build_account()
    res = run_scan(s, company="Example Co (sample)", regions=["us-east-1"], today=date(2026, 12, 14))
    res.errors = []  # mocked AWS lacks the live calendar APIs; not relevant to the sample
    res.scanned_at = "2026-12-14 09:00 UTC"
    out = Path(__file__).parent
    (out / "sample-report.html").write_text(to_html(res), encoding="utf-8")
    (out / "sample-report.md").write_text(to_markdown(res), encoding="utf-8")
    print("written", out / "sample-report.html")

# Google Cloud and Azure samples, from the same fixtures the unit tests use
from test_clouds import AZ, GCP, TODAY, fake  # noqa: E402
from xiiops_scan import azure, gcp  # noqa: E402

for name, res in (
    ("gcp", gcp.run_gcp_scan(company="Example Co", projects=["example-prod"], run=fake(GCP), today=TODAY)),
    ("azure", azure.run_azure_scan(company="Example Co", subscriptions=["00000000-example"], run=fake(AZ), today=TODAY)),
):
    res.scanned_at = f"{TODAY:%Y-%m-%d} 09:00 UTC"
    (out / f"sample-report-{name}.html").write_text(to_html(res), encoding="utf-8")
    (out / f"sample-report-{name}.md").write_text(to_markdown(res), encoding="utf-8")
    print("written", out / f"sample-report-{name}.html")
