from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date


# Status values, in rough order of urgency
CHARGING = "charging"      # an extra fee is on the bill today
FORCED = "forced"          # AWS will upgrade it for you on a date
UPCOMING = "upcoming"      # a fee starts (or rises) on a future date
RISK = "risk"              # no fee, but a deadline that blocks changes
REVIEW = "review"          # a cost worth reviewing, saving not certain


@dataclass
class Finding:
    category: str            # "version", "logs", "metrics"
    service: str             # "EKS", "RDS", "Aurora", "ElastiCache", "OpenSearch", "Lambda", "CloudWatch Logs", "CloudWatch Metrics"
    resource: str
    region: str
    status: str
    detail: str              # one line: what we found
    action: str              # one line: what to do
    version: str = ""
    monthly_extra: float | None = None      # extra $ per month charged today
    future_monthly_extra: float | None = None  # extra $ per month once `when` arrives
    saving: float | None = None              # estimated $ per month removable (logs/metrics)
    when: date | None = None                 # the date that matters for this finding
    when_label: str = ""                     # what happens on `when`
    source: str = ""
    estimated: bool = False                  # cost involves an assumption (see notes)
    billed_vcores: int | None = None         # Azure: vCores billed for extended support (0 if stopped)
    # Price of the part the fix changes (control plane, instance or node hours), per month at 730 hours
    monthly_now: float | None = None         # what it costs now, extra included
    monthly_after: float | None = None       # what it costs after the fix
    hourly_extra: float | None = None        # the extra, per hour
    running_since: str | None = None         # when the resource was created (UTC, ISO)
    extra_so_far: float | None = None        # estimated extra paid since it was created or entered extended support
    extra_so_far_hours: float | None = None  # hours that estimate covers
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["when"] = self.when.isoformat() if self.when else None
        return d


@dataclass
class ScanResult:
    account_id: str
    company: str
    scanned_at: str
    regions_scanned: list[str]
    regions_skipped: dict[str, str]
    findings: list[Finding]
    actual_extended_support_charges: list[dict]   # from Cost Explorer, if enabled
    errors: list[str]
    data_sources: dict[str, str]                  # e.g. {"eks": "live API", "rds": "bundled table"}
    lifecycle_verified: str
    as_of: str = ""                                # date the statuses were worked out for (YYYY-MM-DD)
    cloud: str = "aws"                              # "aws", "gcp" or "azure"


PROVIDER = {"aws": "AWS", "gcp": "Google", "azure": "Azure"}


def is_auto_upgrade(label: str) -> bool:
    """True when a finding's date is the provider upgrading the resource on its own schedule."""
    first, _, rest = label.partition(" ")
    return first in PROVIDER.values() and rest.startswith("upgrades")
