"""AWS end-of-support calendars and extended-support list prices.

The scanner prefers live data from AWS APIs where they exist:
  * EKS   -> eks:DescribeClusterVersions
  * RDS   -> rds:DescribeDBMajorEngineVersions
The tables below are the fallback, and the only source for ElastiCache,
OpenSearch Service and Lambda (AWS has no lifecycle API for those).

Every table was checked against the AWS page in its SOURCE entry on
LAST_VERIFIED. Re-check the pages before changing anything here, and bump
LAST_VERIFIED when you do. Rows marked verified=False were derived (for
example "start + 2 years"), not read from AWS; the report says so.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

LAST_VERIFIED = date(2026, 12, 14)

SOURCES = {
    "eks": "https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html",
    "eks_pricing": "https://aws.amazon.com/eks/pricing/",
    "rds_postgres": "https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-release-calendar.html",
    "rds_mysql": "https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/MySQL.Concepts.VersionMgmt.html",
    "aurora_postgres": "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/aurorapostgresql-release-calendar.html",
    "aurora_mysql": "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraMySQLReleaseNotes/AuroraMySQL.release-calendars.html",
    "rds_pricing": "https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/extended-support-charges.html",
    "elasticache": "https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/extended-support-versions.html",
    "elasticache_pricing": "https://aws.amazon.com/elasticache/pricing/",
    "opensearch": "https://docs.aws.amazon.com/opensearch-service/latest/developerguide/what-is.html",
    "opensearch_pricing": "https://aws.amazon.com/opensearch-service/pricing/",
    "lambda": "https://docs.aws.amazon.com/lambda/latest/dg/runtime-support-policy.html",
    "cloudwatch_pricing": "https://aws.amazon.com/cloudwatch/pricing/",
}

HOURS_PER_MONTH = 730

# ── Prices (US East list prices; other regions can differ) ──────────────────

EKS_STANDARD_PER_HOUR = 0.10
EKS_EXTENDED_PER_HOUR = 0.60

RDS_ES_PER_VCPU_HOUR_Y1_Y2 = 0.100
RDS_ES_PER_VCPU_HOUR_Y3 = 0.200
# Aurora Serverless v2 is charged per ACU-hour at the same rates.

ELASTICACHE_ES_PREMIUM_Y1_Y2 = 0.80  # 80% on top of the on-demand node-hour price
ELASTICACHE_ES_PREMIUM_Y3 = 1.60

# OpenSearch Service: flat fee per normalized instance hour (NIH). Older versions whose
# extended support AWS prolonged pay 100% of the instance price instead (see OPENSEARCH).
OPENSEARCH_ES_PER_NIH = 0.0065

LOGS_INGEST_STANDARD_PER_GB = 0.50
LOGS_INGEST_IA_PER_GB = 0.25
LOGS_STORAGE_PER_GB_MONTH = 0.03

# Custom metrics, per metric per month, tiered.
METRIC_TIERS = [(10_000, 0.30), (240_000, 0.10), (750_000, 0.05), (float("inf"), 0.02)]
METRIC_FREE = 10


def custom_metric_monthly_cost(count: int) -> float:
    remaining = max(0, count - METRIC_FREE)
    cost = 0.0
    for size, price in METRIC_TIERS:
        take = min(remaining, size)
        cost += take * price
        remaining -= take
        if remaining <= 0:
            break
    return round(cost, 2)


# ── Calendars ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Window:
    """Support window for one major version.

    std_end:    last day of standard support
    es_start:   first day extended-support charges apply
    y3_start:   first day of the higher year-three rate (None if not applicable)
    es_end:     last day of extended support; after this AWS upgrades for you
    verified:   False if any date was derived rather than read from AWS
    """

    std_end: date
    es_start: date | None
    y3_start: date | None
    es_end: date | None
    verified: bool = True
    source: str = ""


D = date

# EKS: Kubernetes minor version -> window (extended support has no year-three tier).
# Billing for extended support starts at the beginning of the end-of-standard-support
# day (UTC), so es_start equals std_end.
EKS = {
    "1.37": Window(D(2027, 12, 1), D(2027, 12, 1), None, D(2028, 12, 1), source=SOURCES["eks"]),
    "1.36": Window(D(2027, 8, 2), D(2027, 8, 2), None, D(2028, 8, 2), source=SOURCES["eks"]),
    "1.35": Window(D(2027, 3, 27), D(2027, 3, 27), None, D(2028, 3, 27), source=SOURCES["eks"]),
    "1.34": Window(D(2026, 12, 2), D(2026, 12, 2), None, D(2027, 12, 2), source=SOURCES["eks"]),
    "1.33": Window(D(2026, 7, 29), D(2026, 7, 29), None, D(2027, 7, 29), source=SOURCES["eks"]),
    "1.32": Window(D(2026, 3, 23), D(2026, 3, 23), None, D(2027, 3, 23), source=SOURCES["eks"]),
}

_PG = {
    "11": Window(D(2024, 2, 29), D(2024, 4, 1), D(2026, 4, 1), D(2027, 3, 31)),
    "12": Window(D(2025, 2, 28), D(2025, 3, 1), D(2027, 3, 1), D(2028, 2, 29)),
    "13": Window(D(2026, 2, 28), D(2026, 3, 1), D(2028, 3, 1), D(2029, 2, 28)),
    "14": Window(D(2027, 2, 28), D(2027, 3, 1), D(2029, 3, 1), D(2030, 2, 28)),
    "15": Window(D(2028, 2, 29), D(2028, 3, 1), D(2030, 3, 1), D(2031, 2, 28)),
    "16": Window(D(2029, 2, 28), D(2029, 3, 1), D(2031, 3, 1), D(2032, 2, 28)),
}

# RDS / Aurora: engine -> major version -> window
RDS = {
    "postgres": {k: Window(**{**v.__dict__, "source": SOURCES["rds_postgres"]}) for k, v in _PG.items()},
    "aurora-postgresql": {k: Window(**{**v.__dict__, "source": SOURCES["aurora_postgres"]}) for k, v in _PG.items()},
    "mysql": {
        # MySQL 5.7 extended support was extended to 30 Jun 2029 (AWS, June 2026).
        "5.7": Window(D(2024, 2, 29), D(2024, 3, 1), D(2026, 3, 1), D(2029, 6, 30), source=SOURCES["rds_mysql"]),
        # Standard end verified; year-three and end dates derived (+2y / +3y).
        "8.0": Window(D(2026, 7, 31), D(2026, 8, 1), D(2028, 8, 1), D(2029, 7, 31), verified=False, source=SOURCES["rds_mysql"]),
    },
    "aurora-mysql": {
        "5.7": Window(D(2024, 10, 31), D(2024, 12, 1), D(2026, 12, 1), D(2029, 6, 30), source=SOURCES["aurora_mysql"]),
        "8.0": Window(D(2028, 4, 30), D(2028, 5, 1), None, D(2029, 7, 31), source=SOURCES["aurora_mysql"]),
    },
}

# ElastiCache Redis OSS major version -> window
ELASTICACHE_REDIS = {
    "4": Window(D(2026, 1, 31), D(2026, 2, 1), D(2028, 2, 1), D(2029, 1, 31), source=SOURCES["elasticache"]),
    "5": Window(D(2026, 1, 31), D(2026, 2, 1), D(2028, 2, 1), D(2029, 1, 31), source=SOURCES["elasticache"]),
    "6": Window(D(2027, 1, 31), D(2027, 2, 1), D(2029, 2, 1), D(2030, 1, 31), source=SOURCES["elasticache"]),
}



@dataclass(frozen=True)
class SearchWindow:
    """Support window for a range of OpenSearch Service engine versions.

    es_start:    day standard support ends and the flat fee per NIH starts
    full_start:  day the fee becomes equal to the instance price (None if it never does)
    es_end:      end of extended support
    """

    engine: str
    first: tuple[int, int]
    last: tuple[int, int]
    es_start: date
    full_start: date | None
    es_end: date


# OpenSearch Service (AWS announcement of 7 Aug 2026; checked 31 Dec 2026)
_OLD, _FULL, _NEXT = D(2025, 11, 7), D(2026, 11, 7), D(2027, 11, 7)
OPENSEARCH = [
    SearchWindow("Elasticsearch", (1, 5), (5, 5), _OLD, _FULL, _NEXT),
    SearchWindow("Elasticsearch", (5, 6), (5, 6), _OLD, None, D(2028, 11, 7)),
    SearchWindow("Elasticsearch", (6, 0), (6, 7), _OLD, _FULL, _NEXT),
    SearchWindow("Elasticsearch", (6, 8), (6, 8), _NEXT, None, D(2030, 11, 7)),
    SearchWindow("Elasticsearch", (7, 1), (7, 8), _OLD, _FULL, _NEXT),
    SearchWindow("Elasticsearch", (7, 9), (7, 9), _NEXT, None, D(2028, 11, 7)),
    SearchWindow("Elasticsearch", (7, 10), (7, 10), _NEXT, None, D(2030, 11, 7)),
    SearchWindow("OpenSearch", (1, 0), (1, 2), _OLD, _FULL, _NEXT),
    SearchWindow("OpenSearch", (1, 3), (1, 3), _NEXT, None, D(2030, 11, 7)),
    SearchWindow("OpenSearch", (2, 3), (2, 9), _OLD, _FULL, _NEXT),
    SearchWindow("OpenSearch", (2, 11), (2, 17), _NEXT, None, D(2028, 11, 7)),
    SearchWindow("OpenSearch", (2, 19), (2, 19), _NEXT, None, D(2030, 11, 7)),
]


def opensearch_window(engine: str, version: str) -> SearchWindow | None:
    try:
        major, minor = (int(x) for x in version.split(".")[:2])
    except ValueError:
        return None
    for w in OPENSEARCH:
        if w.engine == engine and w.first <= (major, minor) <= w.last:
            return w
    return None


@dataclass(frozen=True)
class Runtime:
    deprecated: date
    block_create: date | None
    block_update: date | None


# Lambda runtimes that are deprecated or scheduled within ~12 months of LAST_VERIFIED.
LAMBDA = {
    "nodejs22.x": Runtime(D(2027, 5, 30), D(2027, 7, 29), D(2027, 8, 31)),
    "python3.11": Runtime(D(2027, 6, 30), D(2027, 7, 29), D(2027, 8, 31)),
    "java17": Runtime(D(2027, 6, 30), D(2027, 7, 29), D(2027, 8, 31)),
    "java11": Runtime(D(2027, 6, 30), D(2027, 7, 29), D(2027, 8, 31)),
    "java8.al2": Runtime(D(2027, 6, 30), D(2027, 7, 29), D(2027, 8, 31)),
    "ruby3.3": Runtime(D(2027, 3, 31), D(2027, 7, 29), D(2027, 8, 31)),
    "dotnet8": Runtime(D(2026, 11, 10), D(2027, 7, 29), D(2027, 8, 31)),
    "python3.10": Runtime(D(2026, 10, 31), D(2027, 7, 29), D(2027, 8, 31)),
    "provided.al2": Runtime(D(2026, 7, 31), D(2027, 7, 29), D(2027, 8, 31)),
    "nodejs20.x": Runtime(D(2026, 4, 30), D(2027, 7, 29), D(2027, 8, 31)),
    "ruby3.2": Runtime(D(2026, 3, 31), D(2027, 7, 29), D(2027, 8, 31)),
    "python3.9": Runtime(D(2025, 12, 15), D(2027, 7, 29), D(2027, 8, 31)),
    "nodejs18.x": Runtime(D(2025, 9, 1), D(2027, 7, 29), D(2027, 8, 31)),
    "dotnet6": Runtime(D(2024, 12, 20), D(2027, 7, 29), D(2027, 8, 31)),
    "python3.8": Runtime(D(2024, 10, 14), D(2027, 7, 29), D(2027, 8, 31)),
    "nodejs16.x": Runtime(D(2024, 6, 12), D(2027, 7, 29), D(2027, 8, 31)),
    "java8": Runtime(D(2024, 1, 8), D(2024, 2, 8), D(2027, 8, 31)),
    "go1.x": Runtime(D(2024, 1, 8), D(2024, 2, 8), D(2027, 8, 31)),
    "provided": Runtime(D(2024, 1, 8), D(2024, 2, 8), D(2027, 8, 31)),
    "ruby2.7": Runtime(D(2023, 12, 7), D(2024, 1, 9), D(2027, 8, 31)),
    "nodejs14.x": Runtime(D(2023, 12, 4), D(2024, 1, 9), D(2027, 8, 31)),
    "python3.7": Runtime(D(2023, 12, 4), D(2024, 1, 9), D(2027, 8, 31)),
    "dotnetcore3.1": Runtime(D(2023, 4, 3), D(2023, 4, 3), D(2023, 5, 3)),
    "nodejs12.x": Runtime(D(2023, 3, 31), D(2023, 3, 31), D(2023, 4, 30)),
    "python3.6": Runtime(D(2022, 7, 18), D(2022, 7, 18), D(2022, 8, 29)),
    "python2.7": Runtime(D(2021, 7, 15), D(2021, 7, 15), D(2022, 5, 30)),
}
