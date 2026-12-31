"""One collector per service. Each returns a list of findings for one region.

Only list/describe/get calls are made. Nothing is created, changed or deleted,
and no log content, database data or object data is ever read.
"""

from __future__ import annotations

import math

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from . import lifecycle as L
from .context import ScanContext
from .model import CHARGING, FORCED, REVIEW, RISK, UPCOMING, Finding
from .util import as_utc, fmt_date, gb, major_version, money, nih_factor, vcpus_for_instance_class

LOOKAHEAD_DAYS = 180  # flag fees and forced upgrades this far ahead
H = L.HOURS_PER_MONTH


def _midnight(d) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _extra_so_far(ctx: ScanContext, created, segments, whole_hours: bool = False) -> tuple[float | None, float | None]:
    """Estimated extra paid so far, and the hours it covers.

    `segments` is [(start_date, hourly_extra), ...] in date order; each rate applies
    until the next segment starts. Counting begins when the resource was created or
    when the first segment starts, whichever is later. Assumes it ran without stops.
    """
    created = as_utc(created)
    segs = [(_midnight(d), r) for d, r in segments if d is not None and r is not None]
    if not segs:
        return None, None
    now = ctx.now
    start_all = max(segs[0][0], created) if created else segs[0][0]
    total = 0.0
    for i, (start, rate) in enumerate(segs):
        end = segs[i + 1][0] if i + 1 < len(segs) else now
        a, b = max(start, start_all), min(end, now)
        if b > a:
            total += (b - a).total_seconds() / 3600 * rate
    hours = max(0.0, (now - start_all).total_seconds() / 3600)
    if whole_hours and hours > 0 and len(segs) == 1:
        # Billed per started hour (EKS): a 10-minute cluster pays a full hour.
        total = math.ceil(hours) * segs[0][1]
    return round(total, 2), round(hours, 2)


def _price_now_after(f: Finding, base_monthly: float | None) -> None:
    if base_monthly is not None and f.monthly_extra is not None:
        f.monthly_after = round(base_monthly, 2)
        f.monthly_now = round(base_monthly + f.monthly_extra, 2)


def _paginate(client, op, key, **kw):
    for page in client.get_paginator(op).paginate(**kw):
        yield from page.get(key, [])


# ── EKS ─────────────────────────────────────────────────────────────────────


def _eks_minor(v: str) -> tuple[int, int]:
    a, b = v.split(".")[:2]
    return int(a), int(b)


def scan_eks(ctx: ScanContext, region: str) -> list[Finding]:
    eks = ctx.client("eks", region)
    names = list(_paginate(eks, "list_clusters", "clusters"))
    if not names:
        return []
    windows = ctx.eks_windows(eks)
    today = ctx.today
    standard_now = sorted(
        (v for v, w in windows.items() if w.std_end >= today and re.fullmatch(r"\d+\.\d+", v)),
        key=_eks_minor,
    )
    extra = round((L.EKS_EXTENDED_PER_HOUR - L.EKS_STANDARD_PER_HOUR) * H, 2)
    out: list[Finding] = []

    for name in names:
        c = eks.describe_cluster(name=name)["cluster"]
        ver = c.get("version", "")
        support = (c.get("upgradePolicy") or {}).get("supportType", "EXTENDED")
        w = windows.get(ver)
        if not w:
            continue
        target = standard_now[0] if standard_now else None
        steps = (_eks_minor(target)[1] - _eks_minor(ver)[1]) if target else 0
        upgrade = (
            f"Upgrade to {target}" + (f" ({steps} minor versions, one at a time)" if steps > 1 else "")
            + ": check for removed Kubernetes APIs and update add-ons and node groups at each step."
            if target else "Upgrade to a version in standard support."
        )
        base = dict(category="version", service="EKS", resource=name, region=region,
                    version=f"Kubernetes {ver}", source=w.source or L.SOURCES["eks"])

        if today >= w.std_end:
            f = Finding(
                status=CHARGING,
                detail=(f"In extended support since {fmt_date(w.es_start)}. Control plane billed "
                        f"${L.EKS_EXTENDED_PER_HOUR:.2f}/hour instead of ${L.EKS_STANDARD_PER_HOUR:.2f}."),
                action=upgrade,
                monthly_extra=extra,
                when=w.es_end,
                when_label="AWS upgrades the control plane automatically",
                **base,
            )
            hourly = L.EKS_EXTENDED_PER_HOUR - L.EKS_STANDARD_PER_HOUR
            f.hourly_extra = round(hourly, 4)
            _price_now_after(f, L.EKS_STANDARD_PER_HOUR * H)
            f.running_since = as_utc(c.get("createdAt")).isoformat() if c.get("createdAt") else None
            f.extra_so_far, f.extra_so_far_hours = _extra_so_far(ctx, c.get("createdAt"), [(w.es_start, hourly)], whole_hours=True)
            f.notes.append("EKS bills each started cluster-hour, so a cluster that ran only minutes is still billed one full hour.")
            if w.es_end and (w.es_end - today).days <= LOOKAHEAD_DAYS:
                f.notes.append(f"Extended support ends {fmt_date(w.es_end)}; after that AWS upgrades the cluster "
                               "without asking, which can break workloads that use removed APIs.")
            out.append(f)
        elif (w.std_end - today).days <= LOOKAHEAD_DAYS:
            if support == "STANDARD":
                out.append(Finding(
                    status=FORCED,
                    detail=(f"Standard support ends {fmt_date(w.std_end)} and extended support is turned off "
                            "for this cluster, so AWS will upgrade it automatically."),
                    action=upgrade + " Do it before AWS does, on your schedule.",
                    when=w.std_end,
                    when_label="AWS upgrades the control plane automatically",
                    **base,
                ))
            else:
                out.append(Finding(
                    status=UPCOMING,
                    detail=f"Standard support ends {fmt_date(w.std_end)}. The cluster then moves to extended support by default.",
                    action=upgrade,
                    future_monthly_extra=extra,
                    when=w.es_start,
                    when_label="Extended-support billing starts",
                    **base,
                ))
    return out


# ── RDS and Aurora ──────────────────────────────────────────────────────────

_ENGINE_LABEL = {
    "postgres": "PostgreSQL",
    "aurora-postgresql": "Aurora PostgreSQL",
    "mysql": "MySQL",
    "aurora-mysql": "Aurora MySQL",
}


def scan_rds(ctx: ScanContext, region: str) -> list[Finding]:
    rds = ctx.client("rds", region)
    instances = list(_paginate(rds, "describe_db_instances", "DBInstances"))
    if not instances:
        return []
    clusters = {c["DBClusterIdentifier"]: c for c in _paginate(rds, "describe_db_clusters", "DBClusters")}
    today = ctx.today
    out: list[Finding] = []

    for inst in instances:
        engine = inst.get("Engine", "")
        if engine not in L.RDS:
            continue
        major = major_version(engine, inst.get("EngineVersion", ""))
        w = ctx.rds_windows(rds, engine).get(major)
        if not w:
            continue
        aurora = engine.startswith("aurora")
        cls = inst.get("DBInstanceClass", "")
        notes: list[str] = []
        estimated = False

        if cls == "db.serverless":
            cluster = clusters.get(inst.get("DBClusterIdentifier", ""), {})
            units = float((cluster.get("ServerlessV2ScalingConfiguration") or {}).get("MinCapacity", 0.5))
            estimated = True
            notes.append(f"Aurora Serverless v2: priced on its minimum of {units:g} ACUs; the real charge is higher whenever it scales up.")
        else:
            vcpu = vcpus_for_instance_class(cls)
            if vcpu is None:
                units = None
                notes.append(f"Could not infer vCPUs for {cls}; charge not estimated.")
            else:
                units = float(vcpu)
                notes.append(f"{cls}: {vcpu} vCPUs.")
                if inst.get("MultiAZ") and not aurora:
                    units *= 2
                    notes.append("Multi-AZ: the standby is charged too, so the surcharge is doubled.")

        def monthly(rate: float) -> float | None:
            return round(units * rate * H, 2) if units is not None else None

        es_disabled = inst.get("EngineLifecycleSupport") == "open-source-rds-extended-support-disabled"
        label = _ENGINE_LABEL.get(engine, engine)
        base = dict(category="version", service="Aurora" if aurora else "RDS",
                    resource=inst["DBInstanceIdentifier"] + (f" (cluster {inst['DBClusterIdentifier']})" if inst.get("DBClusterIdentifier") else ""),
                    region=region, version=f"{label} {major}", source=w.source, estimated=estimated, notes=notes)
        if not w.verified:
            notes.append("Some dates for this version were derived, not published by AWS yet; check before quoting.")
        action = (f"Upgrade {label} {major} to a major version in standard support. Test on a snapshot first; "
                  "Blue/Green Deployments keep the cut-over short.")

        if w.es_end and today > w.es_end:
            continue
        if w.es_start and today >= w.es_start:
            in_y3 = bool(w.y3_start and today >= w.y3_start)
            rate = L.RDS_ES_PER_VCPU_HOUR_Y3 if in_y3 else L.RDS_ES_PER_VCPU_HOUR_Y1_Y2
            f = Finding(
                status=CHARGING,
                detail=(f"In extended support since {fmt_date(w.es_start)}"
                        + (", at the higher year-three rate" if in_y3 else "")
                        + f": ${rate:.3f} per vCPU-hour on top of the normal price. Reserved Instances do not cover it."),
                action=action,
                monthly_extra=monthly(rate),
                **base,
            )
            if w.y3_start and not in_y3:
                f.when, f.when_label = w.y3_start, "Surcharge doubles to the year-three rate"
                f.future_monthly_extra = monthly(L.RDS_ES_PER_VCPU_HOUR_Y3)
            else:
                f.when, f.when_label = w.es_end, "AWS upgrades the database automatically"
            if units is not None:
                f.hourly_extra = round(units * rate, 4)
                base_price = None if cls == "db.serverless" else ctx.rds_instance_price(region, cls, engine, bool(inst.get("MultiAZ")))
                _price_now_after(f, base_price * H if base_price else None)
                created = inst.get("InstanceCreateTime")
                f.running_since = as_utc(created).isoformat() if created else None
                f.extra_so_far, f.extra_so_far_hours = _extra_so_far(
                    ctx, created,
                    [(w.es_start, units * L.RDS_ES_PER_VCPU_HOUR_Y1_Y2), (w.y3_start, units * L.RDS_ES_PER_VCPU_HOUR_Y3)])
            out.append(f)
        elif (w.std_end - today).days <= LOOKAHEAD_DAYS:
            if es_disabled:
                out.append(Finding(
                    status=FORCED,
                    detail=f"Standard support ends {fmt_date(w.std_end)} and extended support is turned off, so AWS will upgrade it automatically.",
                    action=action, when=w.std_end + timedelta(days=1),
                    when_label="AWS upgrades the database automatically", **base))
            else:
                out.append(Finding(
                    status=UPCOMING,
                    detail=f"Standard support ends {fmt_date(w.std_end)}. AWS then enrolls it in extended support and starts charging.",
                    action=action, future_monthly_extra=monthly(L.RDS_ES_PER_VCPU_HOUR_Y1_Y2),
                    when=w.es_start, when_label="Extended-support charges start", **base))
    return out


# ── ElastiCache (Redis OSS) ────────────────────────────────────────────────


def scan_elasticache(ctx: ScanContext, region: str) -> list[Finding]:
    ec = ctx.client("elasticache", region)
    groups: dict[str, dict] = defaultdict(lambda: {"nodes": 0, "types": set(), "version": "", "engine": ""})
    for c in _paginate(ec, "describe_cache_clusters", "CacheClusters"):
        key = c.get("ReplicationGroupId") or c["CacheClusterId"]
        g = groups[key]
        g["nodes"] += int(c.get("NumCacheNodes", 1))
        g["types"].add(c.get("CacheNodeType", ""))
        g["version"] = c.get("EngineVersion", "")
        g["engine"] = c.get("Engine", "")
        t = c.get("CacheClusterCreateTime")
        if t and (not g.get("created") or as_utc(t) < as_utc(g["created"])):
            g["created"] = t
    today = ctx.today
    out: list[Finding] = []

    for name, g in groups.items():
        if g["engine"] != "redis":
            continue
        major = major_version("redis", g["version"])
        w = L.ELASTICACHE_REDIS.get(major)
        if not w:
            continue
        node_type = sorted(g["types"])[0] if g["types"] else ""
        price = ctx.elasticache_node_price(region, node_type) if node_type else None
        notes = [f"{g['nodes']} × {node_type} node(s)."]
        if price is None:
            notes.append("On-demand node price not available, so the premium is not estimated.")
        else:
            notes.append(f"On-demand price ${price:.4f}/node-hour from the AWS Price List API.")

        def monthly(premium: float) -> float | None:
            return round(g["nodes"] * price * premium * H, 2) if price is not None else None

        base = dict(category="version", service="ElastiCache", resource=name, region=region,
                    version=f"Redis OSS {g['version']}", source=w.source, notes=notes)
        action = "Upgrade to Valkey or to Redis OSS 7. Valkey node prices are also lower than Redis OSS."

        if w.es_end and today > w.es_end:
            continue
        if w.es_start and today >= w.es_start:
            in_y3 = bool(w.y3_start and today >= w.y3_start)
            prem = L.ELASTICACHE_ES_PREMIUM_Y3 if in_y3 else L.ELASTICACHE_ES_PREMIUM_Y1_Y2
            f = Finding(status=CHARGING,
                        detail=f"In extended support since {fmt_date(w.es_start)}: an extra {int(prem * 100)}% on every node-hour.",
                        action=action, monthly_extra=monthly(prem), **base)
            if w.y3_start and not in_y3:
                f.when, f.when_label = w.y3_start, "Premium rises to 160%"
                f.future_monthly_extra = monthly(L.ELASTICACHE_ES_PREMIUM_Y3)
            else:
                f.when, f.when_label = w.es_end, "AWS upgrades the cache automatically"
            if price is not None:
                node_hour = g["nodes"] * price
                f.hourly_extra = round(node_hour * prem, 4)
                _price_now_after(f, node_hour * H)
                f.running_since = as_utc(g["created"]).isoformat() if g.get("created") else None
                f.extra_so_far, f.extra_so_far_hours = _extra_so_far(
                    ctx, g.get("created"),
                    [(w.es_start, node_hour * L.ELASTICACHE_ES_PREMIUM_Y1_Y2), (w.y3_start, node_hour * L.ELASTICACHE_ES_PREMIUM_Y3)])
            out.append(f)
        elif (w.std_end - today).days <= LOOKAHEAD_DAYS:
            out.append(Finding(status=UPCOMING,
                               detail=f"Standard support ends {fmt_date(w.std_end)}. Then an extra 80% applies to every node-hour.",
                               action=action, future_monthly_extra=monthly(L.ELASTICACHE_ES_PREMIUM_Y1_Y2),
                               when=w.es_start, when_label="Extended-support charges start", **base))
    return out


# ── OpenSearch Service ─────────────────────────────────────────────────────

def _opensearch_action(engine: str, version: str) -> str:
    """Shortest route off the fee, from AWS's supported upgrade paths."""
    major, minor = (int(x) for x in version.split(".")[:2])
    later = " All of these versions leave standard support on 7 Nov 2027, so plan OpenSearch 3.x as the lasting fix."
    if engine == "Elasticsearch":
        if major < 5:
            return "AWS has no in-place upgrade from this version: move the data to a new domain on a version in standard support."
        if major == 5:
            return ("Upgrade to Elasticsearch " + ("" if minor == 6 else "5.6, then ") + "6.8 to stop the fee." + later)
        if major == 6 and minor < 8:
            return "Upgrade in place to Elasticsearch 6.8 to stop the fee." + later
        if major == 7 and minor < 9:
            return "Upgrade in place to Elasticsearch 7.10 or OpenSearch 1.3 to stop the fee." + later
    elif (major, minor) < (1, 3):
        return "Upgrade in place to OpenSearch 1.3 to stop the fee, then to 2.19." + later
    elif major == 2 and minor < 11:
        return "Upgrade in place to OpenSearch 2.19 to stop the fee." + later
    return "Plan the move to OpenSearch 3.x, which has no end of standard support announced."


def scan_opensearch(ctx: ScanContext, region: str) -> list[Finding]:
    client = ctx.client("opensearch", region)
    names = [d["DomainName"] for d in client.list_domain_names().get("DomainNames", [])]
    today = ctx.today
    out: list[Finding] = []

    for i in range(0, len(names), 5):  # DescribeDomains takes up to five names
        for d in client.describe_domains(DomainNames=names[i:i + 5]).get("DomainStatusList", []):
            if d.get("Deleted"):
                continue
            engine, _, ver = d.get("EngineVersion", "").partition("_")
            w = L.opensearch_window(engine, ver)
            if not w or today > w.es_end:
                continue
            cfg = d.get("ClusterConfig") or {}
            groups = [(int(cfg.get("InstanceCount") or 1), cfg.get("InstanceType", ""), "data")]
            if cfg.get("DedicatedMasterEnabled"):
                groups.append((int(cfg.get("DedicatedMasterCount") or 0), cfg.get("DedicatedMasterType", ""), "dedicated master"))
            notes = [", ".join(f"{n} × {t} {kind}" for n, t, kind in groups) + " node(s)."]
            estimated = len(groups) > 1
            if estimated:
                notes.append("AWS does not say whether dedicated master nodes pay the fee; they are counted here.")
            if cfg.get("WarmEnabled"):
                estimated = True
                notes.append("UltraWarm nodes are not included in this figure.")

            prices = [ctx.opensearch_instance_price(region, t) for _, t, _ in groups]
            node_hour = sum(n * p for (n, _, _), p in zip(groups, prices)) if None not in prices else None
            factors = [nih_factor(t) for _, t, _ in groups]
            flat = (sum(n * f for (n, _, _), f in zip(groups, factors)) * L.OPENSEARCH_ES_PER_NIH
                    if None not in factors else None)

            base = dict(category="version", service="OpenSearch", resource=d["DomainName"], region=region,
                        version=f"{engine} {ver}", source=L.SOURCES["opensearch"], notes=notes, estimated=estimated)
            action = (_opensearch_action(engine, ver)
                      + " Run the upgrade check first and test on a copy: an in-place upgrade cannot be undone.")

            if today >= w.es_start:
                full = bool(w.full_start and today >= w.full_start)
                hourly = node_hour if full else flat
                if full:
                    detail = (f"In extended support since {fmt_date(w.es_start)}. Since {fmt_date(w.full_start)} the fee equals "
                              "the instance price, so instances cost double. Storage is not affected.")
                else:
                    detail = (f"In extended support since {fmt_date(w.es_start)}: ${L.OPENSEARCH_ES_PER_NIH} per normalized "
                              "instance hour on top of the instance price.")
                if hourly is None:
                    notes.append("Instance price not available, so the fee is not estimated.")
                f = Finding(status=CHARGING, detail=detail, action=action,
                            monthly_extra=round(hourly * H, 2) if hourly is not None else None,
                            when=w.es_end, when_label="Extended support ends", **base)
                if w.full_start and not full:
                    f.when, f.when_label = w.full_start, "Fee rises to match the instance price"
                    f.future_monthly_extra = round(node_hour * H, 2) if node_hour is not None else None
                if hourly is not None:
                    f.hourly_extra = round(hourly, 4)
                    _price_now_after(f, node_hour * H if node_hour is not None else None)
                out.append(f)
            elif (w.es_start - today).days <= LOOKAHEAD_DAYS:
                out.append(Finding(
                    status=UPCOMING,
                    detail=f"Standard support ends {fmt_date(w.es_start)}. Then a flat fee per normalized instance hour applies.",
                    action=action, future_monthly_extra=round(flat * H, 2) if flat is not None else None,
                    when=w.es_start, when_label="Extended-support charges start", **base))
    return out


# ── Lambda runtimes ────────────────────────────────────────────────────────


def scan_lambda(ctx: ScanContext, region: str) -> list[Finding]:
    lam = ctx.client("lambda", region)
    by_runtime: dict[str, list[str]] = defaultdict(list)
    for fn in _paginate(lam, "list_functions", "Functions"):
        rt = fn.get("Runtime")
        if rt in L.LAMBDA:
            by_runtime[rt].append(fn["FunctionName"])
    today = ctx.today
    out: list[Finding] = []
    for rt, names in by_runtime.items():
        r = L.LAMBDA[rt]
        if r.deprecated <= today:
            detail = f"Runtime deprecated on {fmt_date(r.deprecated)}: no more security patches from AWS."
        elif (r.deprecated - today).days <= 365:
            detail = f"Runtime is deprecated on {fmt_date(r.deprecated)}."
        else:
            continue
        if r.block_update and r.block_update > today:
            when, label = r.block_update, "Updates to these functions are blocked"
        elif r.block_update:
            when, label = r.block_update, "Updates already blocked"
        else:
            when, label = r.deprecated, "Runtime deprecated"
        shown = ", ".join(sorted(names)[:8]) + (f" and {len(names) - 8} more" if len(names) > 8 else "")
        out.append(Finding(
            category="version", service="Lambda", resource=f"{len(names)} function(s) on {rt}", region=region,
            version=rt, status=RISK, detail=detail,
            action="Move these functions to a supported runtime and redeploy. No fee, but code fixes get blocked on the date shown.",
            when=when, when_label=label, source=L.SOURCES["lambda"], notes=[f"Functions: {shown}."],
        ))
    return out


# ── CloudWatch Logs ────────────────────────────────────────────────────────

LOG_STORAGE_MIN_COST = 1.0      # report never-expiring groups costing at least this per month
LOG_INGEST_MIN_COST = 20.0      # report ingestion hot spots at least this per month


def _incoming_bytes_7d(ctx: ScanContext, region: str, names: list[str]) -> dict[str, float]:
    cw = ctx.client("cloudwatch", region)
    end = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = end - timedelta(days=7)
    result: dict[str, float] = {}
    for i in range(0, len(names), 500):
        chunk = names[i:i + 500]
        queries = [{
            "Id": f"q{i + j}",
            "MetricStat": {
                "Metric": {"Namespace": "AWS/Logs", "MetricName": "IncomingBytes",
                           "Dimensions": [{"Name": "LogGroupName", "Value": n}]},
                "Period": 7 * 24 * 3600, "Stat": "Sum"},
            "ReturnData": True,
        } for j, n in enumerate(chunk)]
        token = None
        while True:
            kw = dict(MetricDataQueries=queries, StartTime=start, EndTime=end)
            if token:
                kw["NextToken"] = token
            resp = cw.get_metric_data(**kw)
            for r in resp.get("MetricDataResults", []):
                idx = int(r["Id"][1:])
                result[names[idx]] = result.get(names[idx], 0.0) + sum(r.get("Values", []))
            token = resp.get("NextToken")
            if not token:
                break
    return result


def scan_logs(ctx: ScanContext, region: str) -> list[Finding]:
    logs = ctx.client("logs", region)
    groups = list(_paginate(logs, "describe_log_groups", "logGroups"))
    if not groups:
        return []
    out: list[Finding] = []
    try:
        ingest = _incoming_bytes_7d(ctx, region, [g["logGroupName"] for g in groups])
    except Exception as e:  # noqa: BLE001 - metrics are a bonus; keep the storage findings
        ctx.error(f"{region}: could not read log ingestion metrics ({type(e).__name__})")
        ingest = {}

    no_retention = [g for g in groups if not g.get("retentionInDays")]
    for g in no_retention:
        stored = gb(g.get("storedBytes", 0) or 0)
        cost = round(stored * L.LOGS_STORAGE_PER_GB_MONTH, 2)
        if cost < LOG_STORAGE_MIN_COST:
            continue
        out.append(Finding(
            category="logs", service="CloudWatch Logs", resource=g["logGroupName"], region=region,
            status=REVIEW, detail=f"No retention set: {stored:,.0f} GB stored and growing, kept forever.",
            action="Set a retention period that matches how far back your team actually looks (often 30–90 days).",
            monthly_extra=cost, saving=cost, estimated=True, source=L.SOURCES["cloudwatch_pricing"],
            notes=["Saving shown is the most you can remove; the real figure depends on how much stored data is older than the retention you choose."],
        ))
    if no_retention:
        small = len([g for g in no_retention if gb(g.get("storedBytes", 0) or 0) * L.LOGS_STORAGE_PER_GB_MONTH < LOG_STORAGE_MIN_COST])
        if small:
            out.append(Finding(
                category="logs", service="CloudWatch Logs", resource=f"{small} smaller log group(s)", region=region,
                status=REVIEW, detail=f"{small} more log groups have no retention set. Small today, but they grow forever.",
                action="Set a default retention, for example with an account-level policy or in your Terraform modules.",
                source=L.SOURCES["cloudwatch_pricing"]))

    for g in groups:
        b7 = ingest.get(g["logGroupName"], 0.0)
        if not b7:
            continue
        gb_month = gb(b7) * 30 / 7
        ia = g.get("logGroupClass") == "INFREQUENT_ACCESS"
        price = L.LOGS_INGEST_IA_PER_GB if ia else L.LOGS_INGEST_STANDARD_PER_GB
        cost = round(gb_month * price, 2)
        if cost < LOG_INGEST_MIN_COST:
            continue
        f = Finding(
            category="logs", service="CloudWatch Logs", resource=g["logGroupName"], region=region,
            status=REVIEW, detail=f"Ingesting about {gb_month:,.0f} GB a month ({'Infrequent Access' if ia else 'Standard'} class).",
            action=("Check the log level and what your team actually searches. Drop DEBUG in production and filter noisy sources."
                    + ("" if ia else " Logs that are rarely read can go to a new Infrequent Access group at half the ingestion price.")),
            monthly_extra=cost, estimated=True, source=L.SOURCES["cloudwatch_pricing"],
            notes=["Based on the last 7 days of the IncomingBytes metric, scaled to a month."],
        )
        if not ia:
            f.saving = round(cost * 0.5, 2)
            f.notes.append("Saving assumes these logs move to Infrequent Access, which needs a new log group (the class of an existing group cannot be changed) and lacks some features, such as metric filters and Live Tail.")
        out.append(f)
    return out


# ── CloudWatch custom metrics ──────────────────────────────────────────────

METRIC_SCAN_CAP = 200_000


def scan_metrics(ctx: ScanContext, region: str) -> list[Finding]:
    cw = ctx.client("cloudwatch", region)
    per_ns: dict[str, int] = defaultdict(int)
    total = 0
    capped = False
    for m in _paginate(cw, "list_metrics", "Metrics"):
        ns = m.get("Namespace", "")
        if ns.startswith("AWS/"):
            continue
        per_ns[ns] += 1
        total += 1
        if total >= METRIC_SCAN_CAP:
            capped = True
            break
    if total <= L.METRIC_FREE:
        return []
    cost = L.custom_metric_monthly_cost(total)
    top = sorted(per_ns.items(), key=lambda kv: kv[1], reverse=True)[:5]
    notes = ["Largest namespaces: " + ", ".join(f"{ns} ({n:,})" for ns, n in top) + "."]
    if capped:
        notes.append(f"Stopped counting at {METRIC_SCAN_CAP:,} metrics; the real number is higher.")
    return [Finding(
        category="metrics", service="CloudWatch Metrics", resource=f"{total:,} custom metrics", region=region,
        status=REVIEW, detail=f"{total:,} custom metrics published in the last two weeks, about {money(cost)} a month.",
        action="Compare against the metrics your dashboards and alarms actually use, and stop publishing the rest (high-cardinality dimensions are the usual cause).",
        monthly_extra=cost, estimated=capped, source=L.SOURCES["cloudwatch_pricing"], notes=notes,
    )]


COLLECTORS = {
    "eks": scan_eks,
    "rds": scan_rds,
    "elasticache": scan_elasticache,
    "opensearch": scan_opensearch,
    "lambda": scan_lambda,
    "logs": scan_logs,
    "metrics": scan_metrics,
}
