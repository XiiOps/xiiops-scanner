"""Read-only scan of Google Cloud projects for hidden fees.

Checks
  * Cloud SQL for MySQL / PostgreSQL instances on versions in (or entering) paid extended support
  * GKE clusters on the Extended release channel past standard support, and
    clusters on other channels facing an automatic upgrade
  * Cloud Logging buckets that keep logs longer than the 30 days included in the price

Every date and price below was read from the Google page in SOURCES on
LAST_VERIFIED. Re-check those pages before changing anything, and bump
LAST_VERIFIED when you do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone

from .cloudcli import CliError, Runner, gcloud_runner
from .model import CHARGING, FORCED, REVIEW, RISK, UPCOMING, Finding, ScanResult
from .util import add_years, fmt_date, utc_today

LAST_VERIFIED = date(2026, 12, 17)
HOURS_PER_MONTH = 730
UPCOMING_DAYS = 400       # report fees starting within this many days
UPGRADE_WARN_DAYS = 120   # warn about automatic GKE upgrades this far ahead

SOURCES = {
    "cloudsql_versions": "https://cloud.google.com/sql/docs/db-versions",
    "cloudsql_extended": "https://cloud.google.com/sql/docs/mysql/extended-support",
    "cloudsql_pricing": "https://cloud.google.com/sql/pricing",
    "gke_schedule": "https://cloud.google.com/kubernetes-engine/docs/release-schedule",
    "gke_pricing": "https://cloud.google.com/kubernetes-engine/pricing",
    "logging_pricing": "https://cloud.google.com/stackdriver/pricing",
}

# ── Cloud SQL ──────────────────────────────────────────────────────────────
# Extended support, per vCPU-hour (Iowa list price). HA (REGIONAL) instances pay double.
SQL_YEAR12 = 0.07
SQL_YEAR3 = 0.14
# Shared-core instances are priced per instance-hour: (years 1–2, year 3)
SQL_SHARED = {"db-f1-micro": (0.018, 0.035), "db-g1-small": (0.035, 0.07)}
# Charges for versions that entered extended support on 1 Feb 2025 were waived until 30 Apr 2025.
SQL_WAIVER_END = date(2025, 5, 1)


@dataclass(frozen=True)
class SqlWindow:
    es_start: date      # extended support starts
    deprecated: date    # version deprecated


SQL = {
    "MYSQL_5_6": SqlWindow(date(2025, 2, 1), date(2028, 2, 1)),
    "MYSQL_5_7": SqlWindow(date(2025, 2, 1), date(2028, 2, 1)),
    "MYSQL_8_0": SqlWindow(date(2027, 1, 1), date(2029, 7, 1)),
    "POSTGRES_9_6": SqlWindow(date(2025, 2, 1), date(2028, 2, 1)),
    "POSTGRES_10": SqlWindow(date(2025, 2, 1), date(2028, 2, 1)),
    "POSTGRES_11": SqlWindow(date(2025, 2, 1), date(2028, 2, 1)),
    "POSTGRES_12": SqlWindow(date(2025, 2, 1), date(2028, 2, 1)),
    "POSTGRES_13": SqlWindow(date(2026, 2, 1), date(2029, 2, 1)),
    "POSTGRES_14": SqlWindow(date(2027, 2, 1), date(2030, 2, 1)),
    "POSTGRES_15": SqlWindow(date(2028, 2, 1), date(2031, 2, 1)),
    "POSTGRES_16": SqlWindow(date(2029, 2, 1), date(2032, 2, 1)),
    "POSTGRES_17": SqlWindow(date(2030, 2, 1), date(2033, 2, 1)),
}


def sql_vcpus(tier: str) -> int | None:
    """vCPUs from a Cloud SQL tier: db-custom-4-16384, db-perf-optimized-N-8, db-n1-standard-4 …"""
    m = re.fullmatch(r"db-custom-(\d+)-\d+", tier)
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"db-perf-optimized-N-(\d+)", tier)  # Enterprise Plus
    if m:
        return int(m.group(1))
    m = re.fullmatch(r"db-n1-(?:standard|highmem)-(\d+)", tier)
    if m:
        return int(m.group(1))
    return None


def _sql_billing_start(w: SqlWindow) -> date:
    return max(w.es_start, SQL_WAIVER_END)


def _sql_monthly(tier: str, ha: bool, year3: bool) -> float | None:
    if tier in SQL_SHARED:
        rate = SQL_SHARED[tier][1 if year3 else 0]
        return round(rate * (2 if ha else 1) * HOURS_PER_MONTH, 2)
    v = sql_vcpus(tier)
    if v is None:
        return None
    rate = SQL_YEAR3 if year3 else SQL_YEAR12
    return round(v * rate * (2 if ha else 1) * HOURS_PER_MONTH, 2)


def cloud_sql(run: Runner, project: str, today: date) -> list[Finding]:
    out: list[Finding] = []
    for inst in run(["sql", "instances", "list", f"--project={project}"]) or []:
        ver = inst.get("databaseVersion", "")
        w = SQL.get(ver)
        if not w:
            continue
        settings = inst.get("settings", {})
        tier = settings.get("tier", "")
        ha = settings.get("availabilityType") == "REGIONAL"
        stopped = settings.get("activationPolicy") == "NEVER"
        name = inst.get("name", "?")
        region = inst.get("region", project)
        billing = _sql_billing_start(w)
        year3 = add_years(w.es_start, 2)
        pretty = ver.replace("_", " ").replace("MYSQL", "MySQL").replace("POSTGRES", "PostgreSQL")
        pretty = re.sub(r"(\d) (\d)", r"\1.\2", pretty)
        size = f"{sql_vcpus(tier)} vCPU" if sql_vcpus(tier) else tier
        base = dict(category="version", service="Cloud SQL", resource=f"{project}/{name}", region=region,
                    version=pretty, source=SOURCES["cloudsql_pricing"])
        notes = [f"Tier {tier}{', high availability (rate doubled)' if ha else ''}."]
        if sql_vcpus(tier) is None and tier not in SQL_SHARED:
            notes.append("vCPU count could not be read from the tier; cost not calculated.")

        if today >= w.deprecated:
            out.append(Finding(status=FORCED, detail=f"{pretty} is past its deprecation date ({fmt_date(w.deprecated)}).",
                               action="Upgrade to a supported major version now.", when=w.deprecated,
                               when_label="Google upgrades it automatically", notes=notes, **base))
            continue
        if today >= billing:
            in_y3 = today >= year3
            f = Finding(status=CHARGING,
                        detail=f"{pretty} is in paid extended support ({size}).",
                        action=("Upgrade to MySQL 8.4" if ver.startswith("MYSQL") else
                                "Upgrade to PostgreSQL 16 or later") + ", testing on a clone first.",
                        monthly_extra=0.0 if stopped else _sql_monthly(tier, ha, in_y3),
                        notes=notes, **base)
            if not in_y3:
                f.future_monthly_extra = None if stopped else _sql_monthly(tier, ha, True)
                f.when, f.when_label = year3, "Rate doubles (year three)"
                f.notes.append("Year three is taken as starting two years after extended support began.")
                f.estimated = True
            else:
                f.when, f.when_label = w.deprecated, "Google upgrades it automatically"
            if stopped:
                f.notes.append("Instance is stopped, so it is not charged until it is started again.")
            out.append(f)
        elif (billing - today).days <= UPCOMING_DAYS:
            out.append(Finding(status=UPCOMING,
                               detail=f"{pretty} enters paid extended support on {fmt_date(billing)} ({size}).",
                               action="Upgrade before that date to avoid the charge.",
                               future_monthly_extra=None if stopped else _sql_monthly(tier, ha, False),
                               when=billing, when_label="Extended-support charges start", notes=notes, **base))
    return out


# ── GKE ────────────────────────────────────────────────────────────────────
GKE_MGMT_PER_HOUR = 0.10
GKE_EXTENDED_EXTRA_PER_HOUR = 0.50


@dataclass(frozen=True)
class GkeWindow:
    std_end: date   # end of standard support (Google estimate)
    ext_end: date   # end of extended support (Google estimate)


# From Google's release schedule (estimated dates), page updated 15 Dec 2026.
GKE = {
    "1.31": GkeWindow(date(2026, 1, 16), date(2026, 10, 22)),
    "1.32": GkeWindow(date(2026, 4, 27), date(2027, 2, 11)),
    "1.33": GkeWindow(date(2026, 8, 12), date(2027, 6, 12)),
    "1.34": GkeWindow(date(2027, 1, 25), date(2027, 11, 25)),
    "1.35": GkeWindow(date(2027, 4, 11), date(2028, 2, 11)),
    "1.36": GkeWindow(date(2027, 8, 9), date(2028, 6, 9)),
    "1.37": GkeWindow(date(2027, 12, 22), date(2028, 10, 22)),
}
GKE_EXTRA_MONTHLY = round(GKE_EXTENDED_EXTRA_PER_HOUR * HOURS_PER_MONTH, 2)  # 365.0


def _minor(v: str) -> str:
    m = re.match(r"(\d+)\.(\d+)", v or "")
    return f"{m.group(1)}.{m.group(2)}" if m else ""


def gke(run: Runner, project: str, today: date) -> list[Finding]:
    out: list[Finding] = []
    for c in run(["container", "clusters", "list", f"--project={project}"]) or []:
        minor = _minor(c.get("currentMasterVersion", ""))
        channel = (c.get("releaseChannel") or {}).get("channel", "UNSPECIFIED") or "UNSPECIFIED"
        extended = channel == "EXTENDED"
        name, loc = c.get("name", "?"), c.get("location", project)
        base = dict(category="version", service="GKE", resource=f"{project}/{name}", region=loc,
                    version=f"{minor} · {channel.lower()} channel", source=SOURCES["gke_schedule"])
        w = GKE.get(minor)
        if not w:
            older = minor and tuple(map(int, minor.split("."))) < (1, 31)
            if older:
                out.append(Finding(status=FORCED, detail=f"Version {minor} is past the end of extended support.",
                                   action="Upgrade one minor version at a time to a supported version.",
                                   when_label="Google upgrades it automatically", **base))
            continue
        if extended and w.std_end <= today < w.ext_end:
            out.append(Finding(status=CHARGING,
                               detail=f"Extended channel, past standard support since {fmt_date(w.std_end)}: "
                                      f"+${GKE_EXTENDED_EXTRA_PER_HOUR:.2f} per cluster-hour.",
                               action="Upgrade the control plane one minor version at a time, then the node pools.",
                               monthly_extra=GKE_EXTRA_MONTHLY, when=w.ext_end,
                               monthly_now=round((GKE_MGMT_PER_HOUR + GKE_EXTENDED_EXTRA_PER_HOUR) * HOURS_PER_MONTH, 2),
                               monthly_after=round(GKE_MGMT_PER_HOUR * HOURS_PER_MONTH, 2),
                               hourly_extra=GKE_EXTENDED_EXTRA_PER_HOUR,
                               when_label="Google upgrades it automatically",
                               notes=["Google publishes these dates as estimates."], **base))
        elif extended and 0 < (w.std_end - today).days <= UPCOMING_DAYS:
            out.append(Finding(status=UPCOMING,
                               detail=f"Extended channel: the extended-support fee starts when {minor} leaves standard support.",
                               action="Upgrade before that date, or keep it and budget for the fee.",
                               future_monthly_extra=GKE_EXTRA_MONTHLY, when=w.std_end,
                               when_label="Extended-support fee starts",
                               notes=["Google publishes these dates as estimates."], **base))
        elif not extended and (w.std_end - today).days <= UPGRADE_WARN_DAYS:
            out.append(Finding(status=RISK,
                               detail=f"{channel.title()} channel: no fee, but GKE upgrades the cluster when {minor} "
                                      "leaves standard support.",
                               action="Upgrade on your own schedule before that date, after checking for deprecated APIs.",
                               when=w.std_end, when_label="Google upgrades it automatically",
                               notes=["Google publishes these dates as estimates."], **base))
    return out


# ── Cloud Logging ──────────────────────────────────────────────────────────
LOG_INCLUDED_DAYS = 30


def logging_buckets(run: Runner, project: str, today: date) -> list[Finding]:
    out: list[Finding] = []
    for b in run(["logging", "buckets", "list", f"--project={project}"]) or []:
        full = b.get("name", "")
        bucket_id = full.rsplit("/", 1)[-1]
        days = int(b.get("retentionDays") or 0)
        if bucket_id == "_Required" or days <= LOG_INCLUDED_DAYS:
            continue
        loc = full.split("/locations/")[-1].split("/")[0] if "/locations/" in full else "global"
        out.append(Finding(category="logs", service="Cloud Logging", resource=f"{project}/{bucket_id}", region=loc,
                           status=REVIEW,
                           detail=f"Keeps logs for {days} days; everything past {LOG_INCLUDED_DAYS} days costs "
                                  "$0.01 per GiB per month.",
                           action="Check how far back your team really searches, and lower the retention or route "
                                  "older logs to Cloud Storage.",
                           source=SOURCES["logging_pricing"],
                           notes=["Volume per bucket is on the Logs Storage page in the console."]))
    return out


CHECKS = {"cloudsql": cloud_sql, "gke": gke, "logging": logging_buckets}


def projects_from(run: Runner, given: list[str] | None, all_projects: bool) -> list[str]:
    if given:
        return given
    if all_projects:
        return sorted(p["projectId"] for p in run(["projects", "list"]) or [] if p.get("lifecycleState", "ACTIVE") == "ACTIVE")
    cur = run(["config", "get-value", "project"])
    if isinstance(cur, str) and cur:
        return [cur]
    raise CliError("No project set. Pass --projects or run: gcloud config set project PROJECT_ID")


def run_gcp_scan(*, company: str, projects: list[str], run: Runner = gcloud_runner,
                 checks: list[str] | None = None, today: date | None = None) -> ScanResult:
    today = today or utc_today()
    checks = checks or list(CHECKS)
    findings: list[Finding] = []
    errors: list[str] = []
    for p in projects:
        for name in checks:
            try:
                findings.extend(CHECKS[name](run, p, today))
            except CliError as e:
                errors.append(f"{p} {name}: {e}")
    from .scanner import fix_order  # local import avoids a boto3 import cycle at module load

    return ScanResult(
        account_id=",".join(projects),
        company=company,
        scanned_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        regions_scanned=projects,
        regions_skipped={},
        findings=fix_order(findings, today),
        actual_extended_support_charges=[],
        errors=sorted(errors),
        data_sources={"Cloud SQL and GKE dates": f"bundled table (verified {LAST_VERIFIED:%d %b %Y})"},
        lifecycle_verified=LAST_VERIFIED.isoformat(),
        as_of=today.isoformat(),
        cloud="gcp",
    )
