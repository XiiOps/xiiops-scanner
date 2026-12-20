"""Render a ScanResult as a self-contained HTML report, Markdown and JSON."""

from __future__ import annotations

import html
import json
from dataclasses import asdict
from datetime import date

from .model import CHARGING, FORCED, REVIEW, RISK, UPCOMING, Finding, ScanResult, is_auto_upgrade
from .util import ago, fmt_date, money, utc_today

STATUS_LABEL = {
    CHARGING: "Charging now",
    FORCED: "Forced upgrade",
    UPCOMING: "Fee starts soon",
    RISK: "Deadline",
    REVIEW: "Review",
}
STATUS_CLASS = {CHARGING: "red", FORCED: "red", UPCOMING: "amber", RISK: "amber", REVIEW: "blue"}


HORIZON_DAYS = 180


def totals(r: ScanResult) -> dict:
    as_of = date.fromisoformat(r.as_of) if r.as_of else utc_today()

    def soon(f: Finding) -> bool:
        return bool(f.when and 0 <= (f.when - as_of).days <= HORIZON_DAYS)

    v = [f for f in r.findings if f.category == "version"]
    charging = sum(f.monthly_extra or 0 for f in v if f.status == CHARGING)
    upcoming = sum(f.future_monthly_extra or 0 for f in v if f.status == UPCOMING and soon(f))
    rising = sum((f.future_monthly_extra or 0) - (f.monthly_extra or 0)
                 for f in v if f.status == CHARGING and f.future_monthly_extra and soon(f))
    lm = [f for f in r.findings if f.category in ("logs", "metrics")]
    return {
        "charging_monthly": round(charging, 2),
        "charging_yearly": round(charging * 12, 2),
        "upcoming_monthly": round(upcoming + rising, 2),
        "logs_metrics_monthly": round(sum(f.monthly_extra or 0 for f in lm), 2),
        "logs_metrics_saving": round(sum(f.saving or 0 for f in lm), 2),
        "logs_items": len(lm),
        "charging_vcores": sum(f.billed_vcores or 0 for f in v if f.status == CHARGING),
        "upcoming_vcores": sum(f.billed_vcores or 0 for f in v if f.status == UPCOMING and soon(f)),
        "forced": len([f for f in r.findings if f.status == FORCED or (f.status == CHARGING and is_auto_upgrade(f.when_label))]),
        "unpriced": len([f for f in v if f.status in (CHARGING, UPCOMING) and f.monthly_extra is None and f.future_monthly_extra is None]),
        # Price now vs after the fix, for charging findings that could be fully priced
        "now_monthly": round(sum(f.monthly_now or 0 for f in v if f.status == CHARGING and f.monthly_now is not None), 2),
        "after_monthly": round(sum(f.monthly_after or 0 for f in v if f.status == CHARGING and f.monthly_now is not None), 2),
        "extra_so_far": round(sum(f.extra_so_far or 0 for f in v if f.status == CHARGING), 2),
        "extra_so_far_items": len([f for f in v if f.status == CHARGING and f.extra_so_far is not None]),
    }


def small_money(x: float | None) -> str:
    """Like money(), but says "under $0.01" instead of "$0.00"."""
    if x is not None and 0 <= x < 0.005:
        return "under $0.01"
    return money(x)


def _so_far_text(f: Finding) -> str:
    if f.extra_so_far is None or f.extra_so_far_hours is None:
        return ""
    return f"{'' if f.extra_so_far < 0.005 else 'about '}{small_money(f.extra_so_far)} extra so far, over {ago(f.extra_so_far_hours)}"


def _now_after_text(f: Finding) -> str:
    if f.monthly_now is None or f.monthly_after is None:
        return ""
    return f"{money(f.monthly_now)}/mo now → {money(f.monthly_after)}/mo after the fix"


def _charging_rows(r: ScanResult) -> list[Finding]:
    return [f for f in r.findings if f.category == "version" and f.status == CHARGING and (f.monthly_extra or 0) > 0]


RUN_RATE_NOTE = ("Monthly figures are what each resource costs if it keeps running all month (730 hours) as it is set up "
                 "today. \"So far\" counts from when it was created or entered extended support, whichever is later, "
                 "so a resource created minutes ago has only paid cents so far. Storage and data transfer are not "
                 "included because the fix does not change them.")


def to_json(r: ScanResult) -> str:
    d = asdict(r)
    d["findings"] = [f.to_dict() for f in r.findings]
    d["totals"] = totals(r)
    return json.dumps(d, indent=2, default=str)


# ── Markdown ───────────────────────────────────────────────────────────────


def _cost_cell(f: Finding) -> str:
    if f.status == CHARGING and f.monthly_extra is None:
        return "not priced (see notes)"
    if f.status == UPCOMING and f.future_monthly_extra is None:
        return f"from {fmt_date(f.when)}"
    if f.status == CHARGING:
        s = f"{money(f.monthly_extra)}/mo"
        if f.future_monthly_extra:
            s += f" → {money(f.future_monthly_extra)}/mo from {fmt_date(f.when)}"
        return s
    if f.status == UPCOMING:
        return f"{money(f.future_monthly_extra)}/mo from {fmt_date(f.when)}"
    if f.status == REVIEW and f.monthly_extra is not None:
        return f"{money(f.monthly_extra)}/mo" + (f" (save up to {money(f.saving)})" if f.saving else "")
    return "–"


def to_markdown(r: ScanResult) -> str:
    t = totals(r)
    out = [
        f"# Hidden-fee scan · {r.company}",
        "",
        f"{_scope(r)} · scanned {r.scanned_at}",
        "",
        "## Summary",
        "",
        *([f"- **vCores billed for extended support now:** {t['charging_vcores']} (multiply by 730 hours and your region's rate)",
           f"- **vCores entering paid extended support within 6 months:** {t['upcoming_vcores']}"]
          if r.cloud == "azure" and t["unpriced"] else
          [f"- **Extra for old versions, if they keep running as they are:** {money(t['charging_monthly'])}/month ({money(t['charging_yearly'])}/year). The fix removes it.",
           f"- **Extra starting or rising within 6 months:** {money(t['upcoming_monthly'])}/month"]),
        *([f"- **Extra already paid for old versions (estimate):** {small_money(t['extra_so_far'])}"] if t["extra_so_far_items"] else []),
        (f"- **Log and metric costs to review:** {money(t['logs_metrics_monthly'])}/month"
         + (f", of which up to {money(t['logs_metrics_saving'])} looks removable" if t["logs_metrics_saving"] else "")
         if r.cloud == "aws" else f"- **Log stores keeping data past the included period:** {t['logs_items']}"),
        f"- **Automatic upgrades ahead:** {t['forced']}",
        "",
        *_md_now_after(r, t),
        "## Fix plan",
        "",
    ]
    for i, f in enumerate(r.findings, 1):
        out.append(f"{i}. **{f.service} · {f.resource}** ({f.region}) — {STATUS_LABEL[f.status]}, {_cost_cell(f)}  ")
        out.append(f"   {f.detail}  ")
        extra = "; ".join(x for x in (_now_after_text(f), _so_far_text(f)) if x)
        if extra:
            out.append(f"   {extra[0].upper() + extra[1:]}.  ")
        out.append(f"   *Do:* {f.action}")
    if not r.findings:
        out.append("No hidden fees found in what was scanned.")
    if r.actual_extended_support_charges:
        out += ["", "## Already on your bill (Cost Explorer)", "", "| Period | Service | Usage type | Amount |", "|---|---|---|---|"]
        for c in r.actual_extended_support_charges:
            out.append(f"| {c['period']} | {c['service']} | {c['usage_type']} | {money(c['amount'])} |")
    out += ["", "## Method", "", *[f"- {line}" for line in _method_lines(r)]]
    return "\n".join(out) + "\n"


def _table_totals(rows: list[Finding], t: dict) -> tuple[str, str, str]:
    """Total now / after / so far for the table; '–' when some rows could not be priced."""
    priced = all(f.monthly_now is not None and f.monthly_after is not None for f in rows)
    now = money(sum(f.monthly_now for f in rows)) if priced else "–"
    after = money(sum(f.monthly_after for f in rows)) if priced else "–"
    so_far = small_money(t["extra_so_far"]) if t["extra_so_far_items"] else "–"
    return now, after, so_far


def _md_now_after(r: ScanResult, t: dict) -> list[str]:
    rows = _charging_rows(r)
    if not rows:
        return []
    out = ["## What you pay now, and after the fix", "",
           "| Resource | Now, per month | After the fix | You save | Extra paid so far (est.) |", "|---|---|---|---|---|"]
    for f in rows:
        so_far = f"{small_money(f.extra_so_far)} over {ago(f.extra_so_far_hours)}" if f.extra_so_far is not None else "–"
        out.append(f"| {f.service} · {f.resource} | {money(f.monthly_now) if f.monthly_now is not None else '–'} | "
                   f"{money(f.monthly_after) if f.monthly_after is not None else '–'} | {money(f.monthly_extra)} | {so_far} |")
    tn, ta, ts = _table_totals(rows, t)
    out.append(f"| **Total** | **{tn}** | **{ta}** | **{money(t['charging_monthly'])}** | **{ts}** |")
    out += ["", RUN_RATE_NOTE, ""]
    return out


NAMES = {"aws": "AWS", "gcp": "Google Cloud", "azure": "Azure"}


def _scope(r: ScanResult) -> str:
    n = len(r.regions_scanned)
    if r.cloud == "gcp":
        return f"Google Cloud project{'s' if n != 1 else ''} {', '.join(r.regions_scanned)}"
    if r.cloud == "azure":
        return f"Azure subscription{'s' if n != 1 else ''} {', '.join(r.regions_scanned)}"
    return f"AWS account {r.account_id} · {n} region{'s' if n != 1 else ''}"


def _method_lines(r: ScanResult) -> list[str]:
    lines = ["Read-only scan: list and describe calls only. Nothing was changed, and no log content or data was read."]
    if r.cloud == "gcp":
        lines += [
            "Cloud SQL extended support is $0.07 per vCPU-hour in years 1–2 and $0.14 in year 3 (Iowa list price), doubled for high availability. Committed use discounts do not apply to it.",
            "vCPUs are read from the tier name (db-custom-4-16384 = 4). Shared-core tiers use Google's per-instance rate.",
            "GKE clusters on the Extended channel pay $0.50 per cluster-hour on top of the $0.10 management fee once their version leaves standard support. GKE dates are Google's published estimates.",
        ]
    elif r.cloud == "azure":
        lines += [
            "Azure bills extended support per vCore-hour at a rate set by region. HA standbys count; each read replica is billed for its own vCores; stopped servers are not charged.",
            "vCores are read from the SKU name (Standard_D4ds_v4 = 4).",
        ]
    else:
        lines += [
            "Prices are AWS list prices for US East (N. Virginia); other regions can be slightly higher. Reserved Instances and Savings Plans do not cover extended-support charges.",
            "RDS and Aurora vCPUs are taken from the instance size (large = 2, xlarge = 4, Nxlarge = 4N). Multi-AZ standbys are counted.",
        ]
    lines.append("A month is 730 hours.")
    for k, v in r.data_sources.items():
        lines.append(f"{k}: {v}.")
    if r.regions_skipped:
        lines.append("Regions not scanned: " + ", ".join(f"{k} ({v})" for k, v in sorted(r.regions_skipped.items())) + ".")
    return lines


# ── HTML ───────────────────────────────────────────────────────────────────

SITE = "https://xiiops.com"
UTM = "utm_source=scanner&utm_medium=report&utm_campaign=hidden-fee-scan"

LOGO_SVG = """<svg viewBox="0 0 32 32" width="34" height="34" aria-hidden="true"><defs>
<linearGradient id="lc" x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse"><stop stop-color="#12151D"/><stop offset="1" stop-color="#0A0C12"/></linearGradient>
<linearGradient id="ls" x1="0" y1="0" x2="32" y2="32" gradientUnits="userSpaceOnUse"><stop stop-color="#00F2FF" stop-opacity=".55"/><stop offset="1" stop-color="#00F2FF" stop-opacity=".2"/></linearGradient></defs>
<rect x="1.5" y="1.5" width="29" height="29" rx="8" fill="url(#lc)" stroke="url(#ls)"/>
<path d="M9 11l4.5 5L9 21" stroke="#00F2FF" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" fill="none"/>
<path d="M16.5 21H23" stroke="#00F2FF" stroke-width="2.2" stroke-linecap="round"/></svg>"""

CSS = """
:root{--ink:#0B0F19;--muted:#4A5568;--faint:#5E6573;--line:#E3E8EF;--panel:#F6F8FB;--panel2:#EEF2F7;
--teal:#007A8C;--cyan:#00F2FF;--tealsoft:#E6FCFE;--iris:#6D4AFF;--irissoft:#F0ECFF;
--red:#B42318;--redsoft:#FEF3F2;--amber:#B54708;--ambersoft:#FFFAEB;--green:#067647;--greensoft:#ECFDF3;--blue:#175CD3;--bluesoft:#EFF8FF}
*{box-sizing:border-box}
body{margin:0;background:#fff;color:var(--ink);font:15px/1.6 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;-webkit-font-smoothing:antialiased}
a{color:var(--teal)}
.top{background:var(--ink);color:#fff}
.top .in{max-width:1040px;margin:0 auto;padding:14px 24px;display:flex;align-items:center;justify-content:space-between;gap:12px}
.logo{display:flex;align-items:center;gap:10px;text-decoration:none;font-weight:700;font-size:20px;letter-spacing:-.02em}
.logo .x{color:#fff}.logo .o{color:var(--cyan)}
.top .tag{font-size:12.5px;color:#C9D1DD}
.top .tag a{color:var(--cyan);text-decoration:none;font-weight:600;margin-left:10px;white-space:nowrap}
.hero{background:linear-gradient(180deg,#F3FBFD 0%,#fff 100%);border-bottom:1px solid var(--line)}
.wrap{max-width:1040px;margin:0 auto;padding:0 24px}
.hero .wrap{padding-top:36px;padding-bottom:30px}
.eyebrow{display:inline-flex;align-items:center;gap:8px;font-size:12px;font-weight:600;color:var(--teal);background:var(--tealsoft);border:1px solid #BDEFF5;border-radius:999px;padding:4px 12px}
h1{font-size:32px;line-height:1.15;margin:14px 0 8px;letter-spacing:-.025em}
.meta{color:var(--muted);font-size:13.5px;display:flex;flex-wrap:wrap;gap:6px 14px}
.meta span{display:inline-flex;align-items:center;gap:6px}
.ro{color:var(--green);font-weight:600}
h2{font-size:21px;letter-spacing:-.015em;margin:44px 0 6px}
.lead{color:var(--muted);margin:0 0 16px;font-size:14px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin-top:26px}
.card{background:#fff;border:1px solid var(--line);border-radius:16px;padding:18px 18px 16px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.card.main{grid-column:span 2;border-color:#FDA29B;background:linear-gradient(135deg,#fff 0%,var(--redsoft) 100%)}
@media(max-width:520px){.card.main{grid-column:auto}}
.card .v{font-size:30px;font-weight:700;letter-spacing:-.02em;font-variant-numeric:tabular-nums;line-height:1.15}
.card.main .v{font-size:38px}
.card .v small{font-size:15px;font-weight:500;color:var(--muted);margin-left:2px}
.card .l{color:var(--muted);font-size:13.5px;margin-top:6px}
.red{color:var(--red)}.amber{color:var(--amber)}.green{color:var(--green)}.blue{color:var(--blue)}.teal{color:var(--teal)}
.box{border:1px solid var(--line);border-radius:16px;overflow:hidden;overflow-x:auto;background:#fff}
table{width:100%;border-collapse:collapse;font-size:14px}
th,td{text-align:left;padding:12px 14px;border-bottom:1px solid var(--line);vertical-align:top}
th{background:var(--panel);color:var(--faint);font-weight:600;font-size:11.5px;text-transform:uppercase;letter-spacing:.06em}
tr:last-child td{border-bottom:0}
tr.total td{background:var(--panel);font-weight:700}
.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.sub{color:var(--faint);font-size:12.5px;font-weight:400}
.note{color:var(--faint);font-size:12.5px;margin-top:10px}
.plan{list-style:none;padding:0;margin:0;counter-reset:n}
.item{border:1px solid var(--line);border-radius:16px;padding:18px 18px 16px 64px;margin-bottom:12px;position:relative;counter-increment:n;background:#fff}
.item:before{content:counter(n);position:absolute;left:18px;top:18px;width:30px;height:30px;border-radius:10px;background:var(--ink);color:var(--cyan);font-weight:700;font-size:14px;display:flex;align-items:center;justify-content:center}
.item .row{display:flex;justify-content:space-between;gap:10px 18px;flex-wrap:wrap}
.item .res{font-weight:650;font-size:15.5px}
.tags{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}
.tagc{font-size:12px;color:var(--muted);background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:1px 8px}
.pill{display:inline-block;font-size:12px;font-weight:600;border-radius:999px;padding:2px 10px;white-space:nowrap}
.pill.red{background:var(--redsoft);color:var(--red)}.pill.amber{background:var(--ambersoft);color:var(--amber)}.pill.blue{background:var(--bluesoft);color:var(--blue)}
.cost{font-weight:700;font-variant-numeric:tabular-nums;text-align:right}
.detail{margin-top:10px}
.facts{display:flex;flex-wrap:wrap;gap:6px 18px;margin-top:8px;font-size:13px;color:var(--muted)}
.facts b{color:var(--ink);font-weight:600}
.do{margin-top:12px;background:var(--tealsoft);border:1px solid #BDEFF5;border-radius:10px;padding:10px 12px;font-size:14px}
.do b{color:var(--teal)}
.notes{margin:10px 0 0;padding-left:18px;color:var(--faint);font-size:12.5px}
.cta{margin-top:44px;background:var(--ink);color:#fff;border-radius:20px;padding:28px;position:relative;overflow:hidden}
.cta:after{content:"";position:absolute;right:-60px;top:-60px;width:220px;height:220px;border-radius:50%;background:radial-gradient(circle,rgba(0,242,255,.25),transparent 70%)}
.cta h3{margin:0 0 6px;font-size:22px;letter-spacing:-.015em}
.cta p{margin:0;color:#C9D1DD;max-width:620px}
.cta ul{margin:14px 0 0;padding:0;list-style:none;display:grid;gap:6px;color:#E6EBF2;font-size:14px}
.cta li:before{content:"✓";color:var(--cyan);font-weight:700;margin-right:8px}
.btns{display:flex;flex-wrap:wrap;gap:10px;margin-top:20px;position:relative;z-index:1}
.btn{display:inline-block;text-decoration:none;font-weight:600;font-size:14.5px;border-radius:12px;padding:11px 18px}
.btn.p{background:var(--cyan);color:var(--ink)}.btn.s{border:1px solid rgba(255,255,255,.25);color:#fff}
.method{color:var(--muted);font-size:13.5px;padding-left:18px}.method li{margin-bottom:5px}
footer{margin-top:56px;background:var(--ink);color:#C9D1DD;font-size:12.5px}
footer .in{max-width:1040px;margin:0 auto;padding:26px 24px 34px;display:flex;justify-content:space-between;align-items:flex-start;gap:16px;flex-wrap:wrap}
footer .logo{font-size:17px}footer .fine{max-width:560px;line-height:1.6}
footer a{color:var(--cyan);text-decoration:none}
code{font-size:12.5px;background:var(--panel);padding:1px 5px;border-radius:5px}
@media(max-width:640px){
.top .tag span{display:none}
table.stack,table.stack tbody{display:block;width:100%}
table.stack tr:first-child{display:none}
table.stack tr{display:block;border-bottom:1px solid var(--line);padding:8px 0}
table.stack tr:last-child{border-bottom:0}
table.stack td{display:flex;justify-content:space-between;align-items:baseline;gap:12px;border:0;padding:4px 14px;text-align:right}
table.stack td:before{content:attr(data-label);color:var(--faint);font-size:12.5px;font-weight:500;text-align:left}
table.stack td:first-child{display:block;text-align:left;padding-top:6px}
table.stack td:first-child:before{content:none}
}
@media print{.top,.cta,footer{-webkit-print-color-adjust:exact;print-color-adjust:exact}.item,.card,.box{break-inside:avoid}}
"""


def _e(s) -> str:
    return html.escape(str(s))


def _link(path: str = "/scan") -> str:
    return f"{SITE}{path}?{UTM}"


def _logo(href: bool = True) -> str:
    inner = f'{LOGO_SVG}<span><span class="x">Xii</span><span class="o">Ops</span></span>'
    return f'<a class="logo" href="{_link("/")}">{inner}</a>' if href else f'<span class="logo">{inner}</span>'


def _finding_li(f: Finding) -> str:
    cls = STATUS_CLASS[f.status]
    cost = _cost_cell(f)
    notes = "".join(f"<li>{_e(n)}</li>" for n in f.notes)
    tags = "".join(f"<span class='tagc'>{_e(x)}</span>" for x in (f.region, f.version) if x)
    facts = []
    if f.when and f.status != REVIEW:
        facts.append(f"<span>{_e(f.when_label)}: <b>{_e(fmt_date(f.when))}</b></span>")
    if f.monthly_now is not None and f.monthly_after is not None:
        facts.append(f"<span>Now <b>{_e(money(f.monthly_now))}/mo</b> → after the fix <b class='green'>{_e(money(f.monthly_after))}/mo</b></span>")
    so_far = _so_far_text(f)
    if so_far:
        facts.append(f"<span>{_e(so_far[0].upper() + so_far[1:])}</span>")
    return f"""<li class="item"><div class="row"><div><div class="res">{_e(f.service)} · {_e(f.resource)}</div>
<div class="tags"><span class="pill {cls}">{STATUS_LABEL[f.status]}</span>{tags}</div></div>
<div class="cost {cls}">{_e(cost)}</div></div>
<div class="detail">{_e(f.detail)}</div>
{f'<div class="facts">{"".join(facts)}</div>' if facts else ''}
<div class="do"><b>What to do:</b> {_e(f.action)}</div>
{f'<ul class="notes">{notes}</ul>' if notes else ''}</li>"""


def _li_money(f: Finding) -> str:  # kept for callers; the HTML item now shows these as facts
    parts = [x for x in (_now_after_text(f), _so_far_text(f)) if x]
    if not parts:
        return ""
    text = "; ".join(parts)
    return f"<div class='sub'>{_e(text[0].upper() + text[1:])}.</div>"


def _now_after_table(r: ScanResult, t: dict) -> str:
    rows = _charging_rows(r)
    if not rows:
        return ""
    body = ""
    for f in rows:
        so_far = (f"<span>{small_money(f.extra_so_far)}<span class='sub' style='display:block'>over {_e(ago(f.extra_so_far_hours))}</span></span>"
                  if f.extra_so_far is not None else "–")
        body += (f"<tr><td><b>{_e(f.service)}</b> · {_e(f.resource)}<div class='sub'>{_e(f.version)} · {_e(f.region)}</div></td>"
                 f"<td class='num' data-label='Now'>{money(f.monthly_now) if f.monthly_now is not None else '–'}</td>"
                 f"<td class='num' data-label='After the fix'>{money(f.monthly_after) if f.monthly_after is not None else '–'}</td>"
                 f"<td class='num green' data-label='You save'><b>{money(f.monthly_extra)}</b></td>"
                 f"<td class='num' data-label='Extra paid so far'>{so_far}</td></tr>")
    tn, ta, ts = _table_totals(rows, t)
    body += (f"<tr class='total'><td>Total</td><td class='num' data-label='Now'>{tn}</td>"
             f"<td class='num' data-label='After the fix'>{ta}</td>"
             f"<td class='num green' data-label='You save'>{money(t['charging_monthly'])}</td>"
             f"<td class='num' data-label='Extra paid so far'>{ts}</td></tr>")
    return (f"<h2>What you pay now, and after the fix</h2>"
            f"<p class='lead'>Per month, for the resources already paying extra for an old version.</p>"
            f"<div class='box'><table class='stack'>"
            f"<tr><th>Resource</th><th class='num'>Now</th><th class='num'>After the fix</th><th class='num'>You save</th><th class='num'>Extra paid so far (est.)</th></tr>"
            f"{body}</table></div><p class='note'>{_e(RUN_RATE_NOTE)}</p>")


def _money_cards(r: ScanResult, t: dict) -> str:
    if r.cloud == "azure" and t["unpriced"]:
        return (f'<div class="card main"><div class="v red">{t["charging_vcores"]}<span class="sub"> vCores</span></div>'
                '<div class="l">Billed for extended support now. Multiply by 730 hours and your region&#39;s rate.</div></div>'
                f'<div class="card"><div class="v amber">{t["upcoming_vcores"]}<span class="sub"> vCores</span></div>'
                '<div class="l">Entering paid extended support in the next 6 months</div></div>')
    so_far = (f'<div class="card"><div class="v">{small_money(t["extra_so_far"])}</div>'
              '<div class="l">Extra already paid for old versions (estimate, since each one was created or entered extended support)</div></div>'
              if t["extra_so_far_items"] else "")
    return (f'<div class="card main"><div class="v red">{money(t["charging_monthly"])}<small>/mo</small></div>'
            f'<div class="l">Extra for old versions if they keep running as they are ({money(t["charging_yearly"])} a year). The fix removes it.</div></div>'
            + so_far +
            f'<div class="card"><div class="v amber">{money(t["upcoming_monthly"])}<small>/mo</small></div>'
            '<div class="l">Extra starting or rising in the next 6 months</div></div>')


def _logs_card(r: ScanResult, t: dict) -> str:
    if r.cloud == "aws":
        return (f'<div class="card"><div class="v blue">{money(t["logs_metrics_monthly"])}<small>/mo</small></div>'
                '<div class="l">Log and metric costs to review'
                + (f', up to <span class="green">{money(t["logs_metrics_saving"])}</span> removable' if t["logs_metrics_saving"] else '')
                + '</div></div>')
    return (f'<div class="card"><div class="v blue">{t["logs_items"]}</div>'
            '<div class="l">Log stores keeping data past the included period</div></div>')


def _cta(r: ScanResult, t: dict) -> str:
    if t["charging_monthly"] or t["upcoming_monthly"]:
        head = f"Want these fees gone? We remove them for a fixed price."
        sub = (f"This scan found {money(t['charging_monthly'])} a month in extra charges"
               + (f" and {money(t['upcoming_monthly'])} a month about to start" if t["upcoming_monthly"] else "")
               + ". XiiOps plans and carries out the upgrades with you, safely, and keeps watching for the next deadline.")
    else:
        head = "Keep it that way."
        sub = "Provider deadlines move every few months. XiiOps can re-run this scan monthly and warn you before the next fee starts."
    return f"""<section class="cta"><h3>{_e(head)}</h3><p>{_e(sub)}</p>
<ul><li>Fixed price, agreed before any work starts</li><li>Staging first, one version at a time, with a tested rollback</li><li>Changes delivered as code you own</li></ul>
<div class="btns"><a class="btn p" href="{_link('/scan')}">Get these fixed</a><a class="btn s" href="{_link('/services/cost')}">How the fix works</a></div></section>"""


def to_html(r: ScanResult) -> str:
    t = totals(r)
    plan = "\n".join(_finding_li(f) for f in r.findings) or "<p class='lead'>No hidden fees found in what was scanned.</p>"
    ce = ""
    if r.actual_extended_support_charges:
        rows = "".join(f"<tr><td>{_e(c['period'])}</td><td>{_e(c['service'])}</td><td><code>{_e(c['usage_type'])}</code></td>"
                       f"<td class='num red'>{money(c['amount'])}</td></tr>" for c in r.actual_extended_support_charges)
        ce = f"""<h2>Already on your bill</h2><p class="lead">Extended-support lines from Cost Explorer.</p>
<div class="box"><table><tr><th>Period</th><th>Service</th><th>Usage type</th><th class="num">Amount</th></tr>{rows}</table></div>"""
    unpriced = (f"<p class='note'>{t['unpriced']} finding(s) could not be priced automatically; see their notes.</p>"
                if t["unpriced"] else "")
    method = "".join(f"<li>{_e(x)}</li>" for x in _method_lines(r))
    errors = ("<h2>Scan notes</h2><ul class='method'>" + "".join(f"<li>{_e(e)}</li>" for e in r.errors) + "</ul>") if r.errors else ""
    provider = NAMES.get(r.cloud, "the provider")
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Hidden-fee scan · {_e(r.company)} · XiiOps</title><style>{CSS}</style></head><body>
<header class="top"><div class="in">{_logo()}<div class="tag"><span>Hidden cloud fees, found and removed</span> <a href="{_link('/scan')}">Get them fixed →</a></div></div></header>
<section class="hero"><div class="wrap">
<span class="eyebrow">Hidden-fee scan report</span>
<h1>{_e(r.company)}</h1>
<div class="meta"><span>{_e(_scope(r))}</span><span>Scanned {_e(r.scanned_at)}</span><span class="ro">● Read-only</span></div>
<div class="cards">
 {_money_cards(r, t)}
 {_logs_card(r, t)}
 <div class="card"><div class="v">{t['forced']}</div><div class="l">Automatic upgrades {_e(provider)} will do on its own schedule</div></div>
</div>
{unpriced}
</div></section>
<main class="wrap">
{_now_after_table(r, t)}
<h2>Fix plan, in order</h2><p class="lead">Most urgent first. Each item has its cost, its date and what to do.</p>
<ol class="plan">{plan}</ol>
{ce}
{_cta(r, t)}
<h2>How this was worked out</h2><ul class="method">{method}</ul>
{errors}
</main>
<footer><div class="in"><div>{_logo()}<div style="margin-top:8px">Hidden cloud fees, found and removed.</div></div>
<div class="fine">Figures are estimates from {_e(provider)} list prices and your resource inventory; your invoice is the final word.<br><a href="{_link('/')}">xiiops.com</a> · <a href="mailto:support@xiiops.com">support@xiiops.com</a> · <a href="{_link('/scan')}">Get these fixed</a></div></div></footer>
</body></html>"""
