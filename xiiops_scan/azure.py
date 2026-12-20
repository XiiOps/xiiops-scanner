"""Read-only scan of Azure subscriptions for hidden fees.

Checks
  * Azure Database for MySQL / PostgreSQL flexible servers on versions in (or entering) paid extended support
  * AKS clusters on the Premium tier with Long-Term Support
  * Log Analytics workspaces that keep data longer than the 31 days included

Microsoft sets the extended-support rate per vCore-hour by region and does not
publish it outside its pricing calculator, so this scanner counts vCore-hours
and prices them only when you pass --azure-rate (USD per vCore-hour for your
region).

Every date below was read from the Microsoft page in SOURCES on LAST_VERIFIED.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, timezone

from .cloudcli import CliError, Runner, az_runner
from .model import CHARGING, REVIEW, RISK, UPCOMING, Finding, ScanResult
from .util import fmt_date, utc_today

LAST_VERIFIED = date(2026, 12, 17)
HOURS_PER_MONTH = 730
UPCOMING_DAYS = 400
LOG_INCLUDED_DAYS = 31

SOURCES = {
    "mysql": "https://learn.microsoft.com/en-us/azure/mysql/concepts-version-policy",
    "postgres": "https://learn.microsoft.com/en-us/azure/postgresql/configure-maintain/extended-support",
    "aks_lts": "https://learn.microsoft.com/en-us/azure/aks/long-term-support",
    "monitor_pricing": "https://azure.microsoft.com/en-us/pricing/details/monitor/",
}


@dataclass(frozen=True)
class DbWindow:
    std_end: date        # last day of Azure standard support
    billing_start: date  # first day extended support is billed
    ext_end: date        # last day of extended support


MYSQL = {
    "5.7": DbWindow(date(2026, 9, 30), date(2026, 10, 1), date(2029, 3, 31)),
    "8.0": DbWindow(date(2027, 1, 31), date(2027, 2, 1), date(2029, 5, 31)),
}
POSTGRES = {
    # 11–13: standard support ended 31 Jul 2026; one-month grace period, billed from 1 Sep 2026
    "11": DbWindow(date(2026, 7, 31), date(2026, 9, 1), date(2027, 3, 31)),
    "12": DbWindow(date(2026, 7, 31), date(2026, 9, 1), date(2027, 11, 13)),
    "13": DbWindow(date(2026, 7, 31), date(2026, 9, 1), date(2028, 11, 12)),
    # 14: extended support starts 1 Feb 2027; Microsoft has not said whether a grace period applies
    "14": DbWindow(date(2027, 1, 31), date(2027, 2, 1), date(2029, 11, 11)),
}


def sku_vcores(sku: str) -> int | None:
    """vCores from a flexible-server SKU name such as Standard_D4ds_v4 or Standard_B1ms."""
    m = re.match(r"(?:Standard_)?[A-Za-z]+?(\d+)", sku or "")
    return int(m.group(1)) if m else None


def _major(engine: str, version: str) -> str:
    v = str(version or "")
    if engine == "mysql":
        parts = v.split(".")
        return ".".join(parts[:2]) if len(parts) >= 2 else v
    return v.split(".")[0]


def _servers(run: Runner, sub: str, engine: str, today: date, rate: float | None) -> list[Finding]:
    table = MYSQL if engine == "mysql" else POSTGRES
    service = "Azure Database for MySQL" if engine == "mysql" else "Azure Database for PostgreSQL"
    out: list[Finding] = []
    for s in run([engine, "flexible-server", "list", "--subscription", sub]) or []:
        major = _major(engine, s.get("version", ""))
        w = table.get(major)
        if not w:
            continue
        sku = (s.get("sku") or {}).get("name", "")
        vc = sku_vcores(sku)
        ha_mode = (s.get("highAvailability") or {}).get("mode", "Disabled") or "Disabled"
        ha = ha_mode not in ("Disabled", "")
        billed_vcores = vc * (2 if ha else 1) if vc else None
        stopped = str(s.get("state", "")).lower() == "stopped"
        vcore_hours = billed_vcores * HOURS_PER_MONTH if billed_vcores else None
        monthly = round(vcore_hours * rate, 2) if (vcore_hours and rate) else None
        name = s.get("name", "?")
        rg = s.get("resourceGroup", "")
        notes = [f"SKU {sku}{f', HA {ha_mode} (standby vCores billed too)' if ha else ''}."]
        if vcore_hours:
            notes.append(f"{billed_vcores} billed vCore{'s' if billed_vcores != 1 else ''} = {vcore_hours:,} vCore-hours a month."
                         + ("" if rate else " Multiply by your region's extended-support rate, or rerun with --azure-rate."))
        else:
            notes.append("vCore count could not be read from the SKU.")
        if s.get("replicationRole") == "Replica":
            notes.append("This is a read replica; it is billed for its own vCores.")
        base = dict(category="version", service=service, resource=f"{rg}/{name}" if rg else name,
                    region=s.get("location", sub), version=f"{'MySQL' if engine == 'mysql' else 'PostgreSQL'} {major}",
                    source=SOURCES[engine if engine == "mysql" else "postgres"], estimated=rate is not None)
        size = f"{vc} vCore{'s' if vc != 1 else ''}{' + HA standby' if ha else ''}" if vc else sku
        if stopped:
            notes.append("Server is stopped, so it is not charged until it is started again.")
        if today > w.ext_end:
            out.append(Finding(status=RISK, detail=f"Past the end of extended support ({fmt_date(w.ext_end)}); "
                                                   "no more security fixes.",
                               action="Upgrade to a supported major version now.", notes=notes, **base))
        elif today >= w.billing_start:
            out.append(Finding(status=CHARGING, detail=f"In paid extended support since {fmt_date(w.billing_start)} ({size}).",
                               action="Upgrade the major version, testing on a restored copy first.",
                               monthly_extra=0.0 if stopped else monthly, when=w.ext_end,
                               billed_vcores=0 if stopped else billed_vcores,
                               when_label="Extended support ends", notes=notes, **base))
        elif (w.billing_start - today).days <= UPCOMING_DAYS:
            out.append(Finding(status=UPCOMING, detail=f"Standard support ends {fmt_date(w.std_end)} ({size}).",
                               action="Upgrade before then to avoid the charge.",
                               future_monthly_extra=None if stopped else monthly, when=w.billing_start,
                               billed_vcores=0 if stopped else billed_vcores,
                               when_label="Extended-support charges start", notes=notes, **base))
    return out


def mysql(run: Runner, sub: str, today: date, rate: float | None) -> list[Finding]:
    return _servers(run, sub, "mysql", today, rate)


def postgres(run: Runner, sub: str, today: date, rate: float | None) -> list[Finding]:
    return _servers(run, sub, "postgres", today, rate)


def aks(run: Runner, sub: str, today: date, rate: float | None) -> list[Finding]:
    out: list[Finding] = []
    for c in run(["aks", "list", "--subscription", sub]) or []:
        tier = (c.get("sku") or {}).get("tier", "")
        plan = c.get("supportPlan", "")
        if tier != "Premium" and plan != "AKSLongTermSupport":
            continue
        out.append(Finding(category="version", service="AKS", resource=f"{c.get('resourceGroup', '')}/{c.get('name', '?')}",
                           region=c.get("location", sub), status=REVIEW, version=str(c.get("kubernetesVersion", "")),
                           detail=f"{tier or 'Unknown'} tier{' with Long-Term Support' if plan == 'AKSLongTermSupport' else ''}.",
                           action="Check whether this cluster still needs LTS. If it upgrades regularly, the Standard tier costs less.",
                           source=SOURCES["aks_lts"],
                           notes=["LTS is only available on the Premium tier. Compare tier prices for your region on the AKS pricing page."]))
    return out


def log_analytics(run: Runner, sub: str, today: date, rate: float | None) -> list[Finding]:
    out: list[Finding] = []
    for ws in run(["monitor", "log-analytics", "workspace", "list", "--subscription", sub]) or []:
        days = int(ws.get("retentionInDays") or 0)
        if days <= LOG_INCLUDED_DAYS:
            continue
        out.append(Finding(category="logs", service="Log Analytics", resource=f"{ws.get('resourceGroup', '')}/{ws.get('name', '?')}",
                           region=ws.get("location", sub), status=REVIEW,
                           detail=f"Workspace retention is {days} days; Analytics logs include {LOG_INCLUDED_DAYS}, "
                                  "and the rest is charged per GB per month.",
                           action="Set retention per table, keep long retention only where it is needed, and check the "
                                  "largest tables with the Usage table.",
                           source=SOURCES["monitor_pricing"],
                           notes=["Workspaces with Microsoft Sentinel may include longer retention."]))
    return out


CHECKS = {"mysql": mysql, "postgres": postgres, "aks": aks, "loganalytics": log_analytics}


def subscriptions_from(run: Runner, given: list[str] | None, all_subs: bool) -> list[str]:
    if given:
        return given
    if all_subs:
        return sorted(s["id"] for s in run(["account", "list"]) or [] if s.get("state", "Enabled") == "Enabled")
    cur = run(["account", "show"])
    if isinstance(cur, dict) and cur.get("id"):
        return [cur["id"]]
    raise CliError("No subscription selected. Pass --subscriptions or run: az account set --subscription ID")


def run_azure_scan(*, company: str, subscriptions: list[str], run: Runner = az_runner,
                   checks: list[str] | None = None, rate: float | None = None,
                   today: date | None = None) -> ScanResult:
    today = today or utc_today()
    checks = checks or list(CHECKS)
    findings: list[Finding] = []
    errors: list[str] = []
    for sub in subscriptions:
        for name in checks:
            try:
                findings.extend(CHECKS[name](run, sub, today, rate))
            except CliError as e:
                errors.append(f"{sub} {name}: {e}")
    from .scanner import fix_order

    sources = {"Azure database dates": f"bundled table (verified {LAST_VERIFIED:%d %b %Y})"}
    sources["Extended-support rate"] = (f"${rate} per vCore-hour, supplied with --azure-rate" if rate
                                        else "not supplied; costs shown as vCore-hours")
    return ScanResult(
        account_id=",".join(subscriptions),
        company=company,
        scanned_at=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        regions_scanned=subscriptions,
        regions_skipped={},
        findings=fix_order(findings, today),
        actual_extended_support_charges=[],
        errors=sorted(errors),
        data_sources=sources,
        lifecycle_verified=LAST_VERIFIED.isoformat(),
        as_of=today.isoformat(),
        cloud="azure",
    )
