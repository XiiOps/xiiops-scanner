from __future__ import annotations

import re
from datetime import date, datetime, timezone

_SIZE_VCPU = {"micro": 2, "small": 2, "medium": 2, "large": 2, "xlarge": 4}


def vcpus_for_instance_class(instance_class: str) -> int | None:
    """vCPU count from an RDS instance class such as db.r6g.2xlarge.

    AWS sizes are consistent across families: large = 2 vCPU, xlarge = 4,
    Nxlarge = 4N. micro/small/medium burstable classes have 2 vCPU.
    Returns None for classes we cannot infer (metal, serverless, unknown).
    """
    size = instance_class.rsplit(".", 1)[-1]
    if size in _SIZE_VCPU:
        return _SIZE_VCPU[size]
    m = re.fullmatch(r"(\d+)xlarge", size)
    if m:
        return int(m.group(1)) * 4
    return None


_NIH_FACTOR = {"nano": 0.25, "micro": 0.5, "small": 1, "medium": 2, "large": 4, "xlarge": 8}


def nih_factor(instance_type: str) -> float | None:
    """Normalization factor for an OpenSearch instance type such as m7g.medium.search."""
    parts = instance_type.split(".")
    size = parts[1] if len(parts) > 1 else ""
    if size in _NIH_FACTOR:
        return _NIH_FACTOR[size]
    m = re.fullmatch(r"(\d+)xlarge", size)
    return int(m.group(1)) * 8.0 if m else None


def major_version(engine: str, version: str) -> str:
    """Major version as AWS calendars name it."""
    if engine in ("postgres", "aurora-postgresql"):
        return version.split(".")[0]
    if engine in ("mysql", "aurora-mysql", "mariadb"):
        parts = version.split(".")
        return ".".join(parts[:2])
    if engine in ("redis", "valkey"):
        return version.split(".")[0]
    return version


def to_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        # botocore turns epoch timestamps into local-time datetimes; AWS dates are UTC.
        return (value.astimezone(timezone.utc) if value.tzinfo else value).date()
    if isinstance(value, date):
        return value
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        return None


def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + years, day=28)


def money(x: float | None) -> str:
    if x is None:
        return "–"
    if x >= 100:
        return f"${x:,.0f}"
    return f"${x:,.2f}"


def fmt_date(d: date | None) -> str:
    return d.strftime("%-d %b %Y") if d else "–"


def gb(n_bytes: float) -> float:
    return n_bytes / (1024 ** 3)


def utc_today() -> date:
    """Today's date in UTC, the timezone every provider calendar uses."""
    return datetime.now(timezone.utc).date()


def as_utc(value) -> datetime | None:
    """A timezone-aware UTC datetime from a botocore timestamp or ISO string."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return d.astimezone(timezone.utc) if d.tzinfo else d.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def ago(hours: float) -> str:
    """'14 minutes', '5 hours', '143 days'."""
    if hours <= 0 or hours * 60 < 0.5:
        return "less than a minute"
    if hours < 1:
        m = max(1, round(hours * 60))
        return f"{m} minute{'s' if m != 1 else ''}"
    if hours < 48:
        h = round(hours)
        return f"{h} hour{'s' if h != 1 else ''}"
    d = round(hours / 24)
    return f"{d} days"
