"""xiiops-scan: read-only scan for hidden cloud fees on AWS, Google Cloud and Azure.

Examples
  # Google Cloud: run in Cloud Shell (uses your gcloud login and current project)
  xiiops-scan --cloud gcp --company "My Co"
  xiiops-scan --cloud gcp --projects proj-a,proj-b --company "My Co"

  # Azure: run in Azure Cloud Shell (uses your az login and current subscription)
  xiiops-scan --cloud azure --company "My Co" --azure-rate <USD per vCore-hour for your region>

  # scan your own account with a local profile
  xiiops-scan --profile my-account --company "My Co"

  # scan a client account through the read-only role they created
  xiiops-scan --profile xiiops --role-arn arn:aws:iam::123456789012:role/XiiOpsReadOnlyScan \
      --external-id <their-external-id> --company "Client Co" --cost-explorer
"""

from __future__ import annotations

import argparse
import logging
import re
import sys
from datetime import date
from pathlib import Path

import boto3

from .collectors import COLLECTORS
from .report import to_html, to_json, to_markdown, totals
from .scanner import run_scan
from .util import money, utc_today


def _assume(base: boto3.Session, role_arn: str, external_id: str | None) -> boto3.Session:
    kw = dict(RoleArn=role_arn, RoleSessionName="xiiops-scan", DurationSeconds=3600)
    if external_id:
        kw["ExternalId"] = external_id
    creds = base.client("sts").assume_role(**kw)["Credentials"]
    return boto3.Session(
        aws_access_key_id=creds["AccessKeyId"],
        aws_secret_access_key=creds["SecretAccessKey"],
        aws_session_token=creds["SessionToken"],
    )


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="xiiops-scan", description="Read-only scan for hidden cloud fees.",
                                formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("--cloud", choices=["aws", "gcp", "azure"], default="aws", help="Which cloud to scan (default: aws)")
    p.add_argument("--projects", help="Google Cloud: comma-separated project IDs (default: the current gcloud project)")
    p.add_argument("--all-projects", action="store_true", help="Google Cloud: scan every active project you can see")
    p.add_argument("--subscriptions", help="Azure: comma-separated subscription IDs (default: the current az subscription)")
    p.add_argument("--all-subscriptions", action="store_true", help="Azure: scan every enabled subscription you can see")
    p.add_argument("--azure-rate", type=float,
                   help="Azure: extended-support price in USD per vCore-hour for your region (from the Azure pricing calculator)")
    p.add_argument("--profile", help="AWS profile for your own credentials")
    p.add_argument("--role-arn", help="Read-only role to assume in the account being scanned")
    p.add_argument("--external-id", help="External ID required by that role")
    p.add_argument("--company", default="Your company", help="Name shown on the report")
    p.add_argument("--regions", help="Comma-separated regions (default: every region enabled for the account)")
    p.add_argument("--services", help=f"Comma-separated subset of checks. AWS: {', '.join(COLLECTORS)}; "
                   "gcp: cloudsql, gke, logging; azure: mysql, postgres, aks, loganalytics")
    p.add_argument("--cost-explorer", action="store_true",
                   help="Also read extended-support charges already billed (Cost Explorer charges $0.01 per request; this makes 2–4)")
    p.add_argument("--no-price-lookup", action="store_true", help="Skip the AWS Price List lookups for RDS, ElastiCache and OpenSearch prices (the 'now' and 'after the fix' columns then show '-')")
    p.add_argument("--out", default="reports", help="Output folder (default: ./reports)")
    p.add_argument("--today", help=argparse.SUPPRESS)  # for testing: YYYY-MM-DD
    p.add_argument("-v", "--verbose", action="store_true")
    a = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO if a.verbose else logging.WARNING, format="%(message)s")

    if a.cloud in ("gcp", "azure"):
        return _main_other(a)

    base = boto3.Session(profile_name=a.profile) if a.profile else boto3.Session()
    session = _assume(base, a.role_arn, a.external_id) if a.role_arn else base
    services = [s.strip() for s in (a.services or ",".join(COLLECTORS)).split(",") if s.strip()]
    bad = [s for s in services if s not in COLLECTORS]
    if bad:
        p.error(f"unknown service(s): {', '.join(bad)}")

    result = run_scan(
        session,
        company=a.company,
        regions=[r.strip() for r in a.regions.split(",")] if a.regions else None,
        services=services,
        pricing_session=None if a.no_price_lookup else base,
        cost_explorer=a.cost_explorer,
        today=date.fromisoformat(a.today) if a.today else None,
    )

    stem = _write(result, a.company, a.out, result.account_id)
    t = totals(result)
    nf, nr = len(result.findings), len(result.regions_scanned)
    print(f"Account {result.account_id}: {nf} finding{'s' if nf != 1 else ''} across {nr} region{'s' if nr != 1 else ''}")
    print(f"  Extra for old versions:   {money(t['charging_monthly'])}/month if left as they are"
          + (f" ({money(t['now_monthly'])} now → {money(t['after_monthly'])} after the fix)" if t['now_monthly'] else ""))
    if t["extra_so_far_items"]:
        print(f"  Extra paid so far (est.): {money(t['extra_so_far'])}")
    print(f"  Starting within 6 months: {money(t['upcoming_monthly'])}/month")
    print(f"  Logs and metrics:         {money(t['logs_metrics_monthly'])}/month to review"
          + (f" (up to {money(t['logs_metrics_saving'])} removable)" if t['logs_metrics_saving'] else ""))
    if result.errors:
        print(f"  {len(result.errors)} scan note(s), see the report")
    print(f"Report: {stem.with_suffix('.html')}")
    return 0


def _write(result, company: str, out_dir: str, scope: str) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^a-z0-9]+", "-", company.lower()).strip("-") or "scan"
    scope_slug = re.sub(r"[^a-z0-9]+", "-", scope.lower()).strip("-")[:40] or "scan"
    stem = out / f"{slug}-{scope_slug}-{utc_today():%Y%m%d}"
    stem.with_suffix(".html").write_text(to_html(result), encoding="utf-8")
    stem.with_suffix(".md").write_text(to_markdown(result), encoding="utf-8")
    stem.with_suffix(".json").write_text(to_json(result), encoding="utf-8")
    return stem


def _main_other(a) -> int:
    from . import azure, gcp
    from .cloudcli import CliError, available, az_runner, gcloud_runner

    today = date.fromisoformat(a.today) if a.today else None
    checks = [s.strip() for s in a.services.split(",")] if a.services else None
    try:
        if a.cloud == "gcp":
            if not available("gcloud"):
                print("gcloud is not installed. Run this in Google Cloud Shell, or install the Google Cloud CLI.")
                return 2
            bad = [c for c in checks or [] if c not in gcp.CHECKS]
            if bad:
                print(f"Unknown check(s): {', '.join(bad)}. Choose from: {', '.join(gcp.CHECKS)}")
                return 2
            given = [x.strip() for x in a.projects.split(",")] if a.projects else None
            scope = gcp.projects_from(gcloud_runner, given, a.all_projects)
            result = gcp.run_gcp_scan(company=a.company, projects=scope, checks=checks, today=today)
            tag = "gcp-" + (scope[0] if len(scope) == 1 else f"{len(scope)}-projects")
        else:
            if not available("az"):
                print("az is not installed. Run this in Azure Cloud Shell, or install the Azure CLI.")
                return 2
            bad = [c for c in checks or [] if c not in azure.CHECKS]
            if bad:
                print(f"Unknown check(s): {', '.join(bad)}. Choose from: {', '.join(azure.CHECKS)}")
                return 2
            given = [x.strip() for x in a.subscriptions.split(",")] if a.subscriptions else None
            scope = azure.subscriptions_from(az_runner, given, a.all_subscriptions)
            result = azure.run_azure_scan(company=a.company, subscriptions=scope, checks=checks,
                                          rate=a.azure_rate, today=today)
            tag = "azure-" + (scope[0][:8] if len(scope) == 1 else f"{len(scope)}-subscriptions")
    except CliError as e:
        print(f"Could not start the scan: {e}")
        return 2

    stem = _write(result, a.company, a.out, tag)
    t = totals(result)
    print(f"{len(result.findings)} findings across {len(scope)} {'project' if a.cloud == 'gcp' else 'subscription'}(s)")
    print(f"  Extra charged now:        {money(t['charging_monthly'])}/month")
    print(f"  Starting within 6 months: {money(t['upcoming_monthly'])}/month")
    if t["unpriced"]:
        print(f"  {t['unpriced']} finding(s) not priced (see notes{'; pass --azure-rate' if a.cloud == 'azure' else ''})")
    if result.errors:
        print(f"  {len(result.errors)} scan note(s), see the report")
    print(f"Report: {stem.with_suffix('.html')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
