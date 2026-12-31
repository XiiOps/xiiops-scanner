"""Shared state for one scan: caches for lifecycle data and prices, and the error log."""

from __future__ import annotations

import json
import threading
from datetime import date, datetime, time, timedelta, timezone

from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from . import lifecycle as L
from .util import add_years, to_date, utc_today

BOTO_CONFIG = Config(
    retries={"max_attempts": 8, "mode": "adaptive"},
    connect_timeout=10,
    read_timeout=30,
    user_agent_extra="xiiops-scan",
)


class ScanContext:
    def __init__(self, session, pricing_session=None, today: date | None = None):
        self.session = session
        self.pricing_session = pricing_session
        self.today = today or utc_today()
        # Used for "extra paid so far". With a fixed --today, measure up to noon UTC that day.
        self.now = (datetime.combine(today, time(12), tzinfo=timezone.utc) if today
                    else datetime.now(timezone.utc))
        self.errors: list[str] = []
        self.data_sources: dict[str, str] = {}
        self._lock = threading.Lock()
        self._eks_windows: dict[str, L.Window] | None = None
        self._rds_windows: dict[str, dict[str, L.Window]] = {}
        self._ec_prices: dict[tuple[str, str], float | None] = {}
        self._rds_prices: dict[tuple, float | None] = {}
        self._os_prices: dict[tuple[str, str], float | None] = {}

    # ── helpers ────────────────────────────────────────────────────────────

    def client(self, service: str, region: str):
        return self.session.client(service, region_name=region, config=BOTO_CONFIG)

    def error(self, msg: str) -> None:
        with self._lock:
            self.errors.append(msg)

    def source(self, key: str, value: str) -> None:
        with self._lock:
            # "live API" wins over "bundled table" if any region got live data
            if self.data_sources.get(key) != "live AWS API":
                self.data_sources[key] = value

    # ── EKS ────────────────────────────────────────────────────────────────

    def eks_windows(self, eks_client) -> dict[str, L.Window]:
        with self._lock:
            if self._eks_windows is not None:
                return self._eks_windows
        windows = dict(L.EKS)
        live = False
        try:
            pages = eks_client.get_paginator("describe_cluster_versions").paginate(includeAll=True)
            for page in pages:
                for v in page.get("clusterVersions", []):
                    ver = v.get("clusterVersion")
                    std_end = to_date(v.get("endOfStandardSupportDate"))
                    es_end = to_date(v.get("endOfExtendedSupportDate"))
                    if ver and std_end:
                        windows[ver] = L.Window(std_end, std_end, None, es_end, source=L.SOURCES["eks"])
                        live = True
        except (ClientError, BotoCoreError, AttributeError, KeyError, NotImplementedError) as e:  # noqa: PERF203
            self.error(f"EKS version calendar API unavailable, used bundled dates ({type(e).__name__})")
        with self._lock:
            self._eks_windows = windows
        self.source("EKS dates", "live AWS API" if live else f"bundled table (verified {L.LAST_VERIFIED:%d %b %Y})")
        return windows

    # ── RDS / Aurora ───────────────────────────────────────────────────────

    def rds_windows(self, rds_client, engine: str) -> dict[str, L.Window]:
        with self._lock:
            if engine in self._rds_windows:
                return self._rds_windows[engine]
        bundled = L.RDS.get(engine, {})
        windows = dict(bundled)
        live = False
        try:
            pages = rds_client.get_paginator("describe_db_major_engine_versions").paginate(Engine=engine)
            for page in pages:
                for mv in page.get("DBMajorEngineVersions", []):
                    major = mv.get("MajorEngineVersion")
                    std = es = None
                    for lc in mv.get("SupportedEngineLifecycles", []):
                        if lc.get("LifecycleSupportName") == "open-source-rds-standard-support":
                            std = lc
                        elif lc.get("LifecycleSupportName") == "open-source-rds-extended-support":
                            es = lc
                    if not major or not std:
                        continue
                    std_end = to_date(std.get("LifecycleSupportEndDate"))
                    es_end = to_date(es.get("LifecycleSupportEndDate")) if es else None
                    b = bundled.get(major)
                    if b and b.std_end == std_end:
                        es_start, y3, verified = b.es_start, b.y3_start, b.verified
                    else:
                        es_start = std_end + timedelta(days=1) if es else None
                        y3 = add_years(es_start, 2) if es_start else None
                        verified = False
                    windows[major] = L.Window(std_end, es_start, y3, es_end or (b.es_end if b else None), verified,
                                              b.source if b else L.SOURCES["rds_pricing"])
                    live = True
        except (ClientError, BotoCoreError, AttributeError, KeyError, NotImplementedError) as e:
            self.error(f"RDS version calendar API unavailable for {engine}, used bundled dates ({type(e).__name__})")
        with self._lock:
            self._rds_windows[engine] = windows
        self.source("RDS and Aurora dates", "live AWS API" if live else f"bundled table (verified {L.LAST_VERIFIED:%d %b %Y})")
        return windows

    # ── ElastiCache prices (AWS Price List API, operator's own credentials) ──

    def _on_demand_price(self, service_code: str, filters: dict[str, str], accept) -> float | None:
        """First on-demand hourly USD price among products whose attributes pass `accept`.

        The Price List returns extended-support usage types next to the normal ones
        (for example USE1-ExtendedSupportYr1_Yr2-NodeUsage:cache.t4g.micro), in no
        guaranteed order, so every product is checked rather than the first taken.
        """
        if self.pricing_session is None:
            return None
        pricing = self.pricing_session.client("pricing", region_name="us-east-1", config=BOTO_CONFIG)
        kwargs = dict(
            ServiceCode=service_code,
            Filters=[{"Type": "TERM_MATCH", "Field": k, "Value": v} for k, v in filters.items()],
            MaxResults=100,
        )
        while True:
            resp = pricing.get_products(**kwargs)
            for raw in resp.get("PriceList", []):
                item = json.loads(raw) if isinstance(raw, str) else raw
                attrs = item.get("product", {}).get("attributes", {})
                if not accept(attrs):
                    continue
                for term in item.get("terms", {}).get("OnDemand", {}).values():
                    for dim in term.get("priceDimensions", {}).values():
                        if dim.get("unit", "Hrs") not in ("Hrs", "Hours", "hour"):
                            continue
                        usd = float(dim.get("pricePerUnit", {}).get("USD", "0") or 0)
                        if usd > 0:
                            return usd
            token = resp.get("NextToken")
            if not token:
                return None
            kwargs["NextToken"] = token

    def elasticache_node_price(self, region: str, node_type: str) -> float | None:
        key = (region, node_type)
        with self._lock:
            if key in self._ec_prices:
                return self._ec_prices[key]
        price = None
        try:
            price = self._on_demand_price(
                "AmazonElastiCache",
                {"instanceType": node_type, "regionCode": region, "cacheEngine": "Redis"},
                lambda a: "ExtendedSupport" not in a.get("usagetype", "")
                and a.get("usagetype", "").endswith(f"NodeUsage:{node_type}"),
            )
        except (ClientError, BotoCoreError, ValueError) as e:
            self.error(f"Price lookup failed for {node_type} in {region} ({type(e).__name__})")
        with self._lock:
            self._ec_prices[key] = price
        return price

    def opensearch_instance_price(self, region: str, instance_type: str) -> float | None:
        """On-demand hourly price of one OpenSearch Service instance (no storage, no extended support)."""
        key = (region, instance_type)
        with self._lock:
            if key in self._os_prices:
                return self._os_prices[key]
        price = None
        try:
            price = self._on_demand_price(
                "AmazonES",
                {"instanceType": instance_type, "regionCode": region},
                lambda a: "ESInstance" in a.get("usagetype", "") and "ExtendedSupport" not in a.get("usagetype", ""),
            )
        except (ClientError, BotoCoreError, ValueError) as e:
            self.error(f"Price lookup failed for {instance_type} in {region} ({type(e).__name__})")
        with self._lock:
            self._os_prices[key] = price
        return price

    _RDS_ENGINE = {
        "postgres": "PostgreSQL",
        "mysql": "MySQL",
        "aurora-postgresql": "Aurora PostgreSQL",
        "aurora-mysql": "Aurora MySQL",
    }

    def rds_instance_price(self, region: str, instance_class: str, engine: str, multi_az: bool) -> float | None:
        """On-demand hourly price of the instance itself (no storage, no extended support)."""
        key = (region, instance_class, engine, multi_az)
        with self._lock:
            if key in self._rds_prices:
                return self._rds_prices[key]
        price = None
        db_engine = self._RDS_ENGINE.get(engine)
        if db_engine:
            aurora = engine.startswith("aurora")
            filters = {"instanceType": instance_class, "regionCode": region, "databaseEngine": db_engine}
            if not aurora:
                filters["deploymentOption"] = "Multi-AZ" if multi_az else "Single-AZ"
            try:
                price = self._on_demand_price(
                    "AmazonRDS", filters,
                    lambda a: ("InstanceUsage" in a.get("usagetype", "") or "Multi-AZUsage" in a.get("usagetype", ""))
                    and "ExtendedSupport" not in a.get("usagetype", "")
                    and "IOOptimized" not in a.get("usagetype", ""),
                )
            except (ClientError, BotoCoreError, ValueError) as e:
                self.error(f"Price lookup failed for {instance_class} {engine} in {region} ({type(e).__name__})")
        with self._lock:
            self._rds_prices[key] = price
        return price
