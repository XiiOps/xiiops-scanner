"""Build examples/sample-report.html from a fictional, mocked AWS account (no real AWS calls)."""

import os
import sys
from datetime import date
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
    out = Path(__file__).parent
    (out / "sample-report.html").write_text(to_html(res), encoding="utf-8")
    (out / "sample-report.md").write_text(to_markdown(res), encoding="utf-8")
    print("written", out / "sample-report.html")
