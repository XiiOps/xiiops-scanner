from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone

from botocore.exceptions import BotoCoreError, ClientError, EndpointConnectionError

from . import lifecycle as L
from .collectors import COLLECTORS
from .context import BOTO_CONFIG, ScanContext
from .model import CHARGING, FORCED, REVIEW, RISK, UPCOMING, Finding, ScanResult, is_auto_upgrade
from .util import utc_today

log = logging.getLogger("xiiops_scan")

# Errors that mean "this region is not enabled for the account" rather than a real problem.
REGION_OFF = {"UnrecognizedClientException", "InvalidClientTokenId", "AuthFailure", "OptInRequired"}


def default_regions(session) -> list[str]:
    return sorted(session.get_available_regions("ec2"))


def _region_enabled(ctx: ScanContext, region: str) -> tuple[bool, str]:
    try:
        ctx.client("lambda", region).list_functions(MaxItems=1)
        return True, ""
    except ClientError as e:
        code = e.response.get("Error", {}).get("Code", "")
        if code in REGION_OFF:
            return False, "not enabled for this account"
        return True, ""  # access problems are reported by the collectors themselves
    except EndpointConnectionError:
        return False, "endpoint not reachable"


def _scan_region(ctx: ScanContext, region: str, services: list[str]) -> list[Finding]:
    found: list[Finding] = []
    for name in services:
        try:
            found.extend(COLLECTORS[name](ctx, region))
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            ctx.error(f"{region} {name}: {code or 'error'} ({e.operation_name})")
        except EndpointConnectionError:
            pass  # service not offered in this region
        except BotoCoreError as e:
            ctx.error(f"{region} {name}: {type(e).__name__}")
    return found


def actual_extended_support_charges(session, today: date) -> tuple[list[dict], str | None]:
    """Extended-support lines already billed, from Cost Explorer.

    Makes at most a few requests (Cost Explorer charges $0.01 per request).
    """
    ce = session.client("ce", region_name="us-east-1", config=BOTO_CONFIG)
    first_this = today.replace(day=1)
    first_last = (first_this - timedelta(days=1)).replace(day=1)
    periods = [(first_last, first_this, "last month")]
    if today > first_this:
        periods.append((first_this, today, "this month so far"))
    rows: list[dict] = []
    try:
        for start, end, label in periods:
            token = None
            while True:
                kw = dict(TimePeriod={"Start": start.isoformat(), "End": end.isoformat()},
                          Granularity="MONTHLY", Metrics=["UnblendedCost"],
                          GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}, {"Type": "DIMENSION", "Key": "USAGE_TYPE"}])
                if token:
                    kw["NextPageToken"] = token
                resp = ce.get_cost_and_usage(**kw)
                for res in resp.get("ResultsByTime", []):
                    for grp in res.get("Groups", []):
                        service, usage = grp["Keys"]
                        flat = usage.lower().replace("-", "").replace("_", "")
                        if "extendedsupport" not in flat:
                            continue
                        amount = float(grp["Metrics"]["UnblendedCost"]["Amount"])
                        if amount > 0.005:
                            rows.append({"period": label, "service": service, "usage_type": usage, "amount": round(amount, 2)})
                token = resp.get("NextPageToken")
                if not token:
                    break
    except (ClientError, BotoCoreError) as e:
        code = e.response.get("Error", {}).get("Code", "") if isinstance(e, ClientError) else type(e).__name__
        return rows, f"Cost Explorer not available ({code})"
    return rows, None


_ORDER = {FORCED: 0, CHARGING: 1, UPCOMING: 2, RISK: 3, REVIEW: 4}


def fix_order(findings: list[Finding], today: date) -> list[Finding]:
    """Order for the fix plan.

    1. Forced upgrades and extended-support ends inside 120 days, soonest first (risk of an unplanned upgrade)
    2. Fees being charged now, largest first
    3. Fees starting soon, soonest first
    4. Runtime deadlines, then log and metric savings, largest first
    """
    def key(f: Finding):
        urgent_forced = f.status == FORCED or (
            f.status == CHARGING and f.when and is_auto_upgrade(f.when_label) and (f.when - today).days <= 120)
        if urgent_forced:
            return (0, f.when or date.max, 0)
        if f.status == CHARGING:
            return (1, date.min, -(f.monthly_extra or 0))
        if f.status == UPCOMING:
            return (2, f.when or date.max, -(f.future_monthly_extra or 0))
        if f.status == RISK:
            return (3, f.when or date.max, 0)
        return (4, date.min, -(f.saving or f.monthly_extra or 0))
    return sorted(findings, key=key)


def run_scan(session, *, company: str, regions: list[str] | None = None, services: list[str] | None = None,
             pricing_session=None, cost_explorer: bool = False, today: date | None = None,
             workers: int = 8) -> ScanResult:
    # Pass `today` through untouched: ScanContext treats a given date as a fixed --today
    # (and measures "so far" up to noon that day); None means the real current time.
    ctx = ScanContext(session, pricing_session=pricing_session, today=today)
    today = ctx.today
    account = session.client("sts", config=BOTO_CONFIG).get_caller_identity()["Account"]
    services = services or list(COLLECTORS)
    regions = regions or default_regions(session)

    enabled, skipped = [], {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_region_enabled, ctx, r): r for r in regions}
        for fut in as_completed(futures):
            ok, why = fut.result()
            (enabled.append(futures[fut]) if ok else skipped.__setitem__(futures[fut], why))
    enabled.sort()

    findings: list[Finding] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(_scan_region, ctx, r, services): r for r in enabled}
        for fut in as_completed(futures):
            findings.extend(fut.result())
            log.info("scanned %s", futures[fut])

    charges: list[dict] = []
    if cost_explorer:
        charges, err = actual_extended_support_charges(session, today)
        if err:
            ctx.error(err)

    if "elasticache" in services:
        ctx.source("ElastiCache dates", f"bundled table (verified {L.LAST_VERIFIED:%d %b %Y})")
    if "opensearch" in services:
        ctx.source("OpenSearch dates", "bundled table (verified 31 Dec 2026)")
    if "lambda" in services:
        ctx.source("Lambda runtime dates", f"bundled table (verified {L.LAST_VERIFIED:%d %b %Y})")

    return ScanResult(
        account_id=account,
        company=company,
        scanned_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        regions_scanned=enabled,
        regions_skipped=skipped,
        findings=fix_order(findings, today),
        actual_extended_support_charges=charges,
        errors=sorted(ctx.errors),
        data_sources=dict(sorted(ctx.data_sources.items())),
        lifecycle_verified=L.LAST_VERIFIED.isoformat(),
        as_of=today.isoformat(),
    )
