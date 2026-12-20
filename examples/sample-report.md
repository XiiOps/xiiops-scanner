# Hidden-fee scan · Example Co (sample)

AWS account 123456789012 · 1 region · scanned 2026-12-20 20:50 UTC

## Summary

- **Extra for old versions, if they keep running as they are:** $1,115/month ($13,378/year). The fix removes it.
- **Extra starting or rising within 6 months:** $1,186/month
- **Extra already paid for old versions (estimate):** under $0.01
- **Log and metric costs to review:** $382/month, of which up to $228 looks removable
- **Automatic upgrades ahead:** 1

## What you pay now, and after the fix

| Resource | Now, per month | After the fix | You save | Extra paid so far (est.) |
|---|---|---|---|---|
| RDS · orders-pg12 | – | – | $584 | under $0.01 over less than a minute |
| EKS · prod-old | $438 | $73.00 | $365 | under $0.01 over less than a minute |
| RDS · legacy-mysql | – | – | $146 | under $0.01 over less than a minute |
| ElastiCache · old-cache | $44.68 | $24.82 | $19.86 | under $0.01 over less than a minute |
| **Total** | **$483** | **$97.82** | **$1,115** | **under $0.01** |

Monthly figures are what each resource costs if it keeps running all month (730 hours) as it is set up today. "So far" counts from when it was created or entered extended support, whichever is later, so a resource created minutes ago has only paid cents so far. Storage and data transfer are not included because the fix does not change them.

## Fix plan

1. **RDS · orders-pg12** (us-east-1) — Charging now, $584/mo → $1,168/mo from 1 Mar 2027  
   In extended support since 1 Mar 2025: $0.100 per vCPU-hour on top of the normal price. Reserved Instances do not cover it.  
   Under $0.01 extra so far, over less than a minute.  
   *Do:* Upgrade PostgreSQL 12 to a major version in standard support. Test on a snapshot first; Blue/Green Deployments keep the cut-over short.
2. **EKS · prod-old** (us-east-1) — Charging now, $365/mo  
   In extended support since 29 Jul 2026. Control plane billed $0.60/hour instead of $0.10.  
   $438/mo now → $73.00/mo after the fix; under $0.01 extra so far, over less than a minute.  
   *Do:* Upgrade to 1.35 (2 minor versions, one at a time): check for removed Kubernetes APIs and update add-ons and node groups at each step.
3. **RDS · legacy-mysql** (us-east-1) — Charging now, $146/mo → $292/mo from 1 Aug 2028  
   In extended support since 1 Aug 2026: $0.100 per vCPU-hour on top of the normal price. Reserved Instances do not cover it.  
   Under $0.01 extra so far, over less than a minute.  
   *Do:* Upgrade MySQL 8.0 to a major version in standard support. Test on a snapshot first; Blue/Green Deployments keep the cut-over short.
4. **ElastiCache · old-cache** (us-east-1) — Charging now, $19.86/mo → $39.71/mo from 1 Feb 2028  
   In extended support since 1 Feb 2026: an extra 80% on every node-hour.  
   $44.68/mo now → $24.82/mo after the fix; under $0.01 extra so far, over less than a minute.  
   *Do:* Upgrade to Valkey or to Redis OSS 7. Valkey node prices are also lower than Redis OSS.
5. **ElastiCache · sessions** (us-east-1) — Fee starts soon, $91.10/mo from 1 Feb 2027  
   Standard support ends 31 Jan 2027. Then an extra 80% applies to every node-hour.  
   *Do:* Upgrade to Valkey or to Redis OSS 7. Valkey node prices are also lower than Redis OSS.
6. **RDS · billing-pg14** (us-east-1) — Fee starts soon, $146/mo from 1 Mar 2027  
   Standard support ends 28 Feb 2027. AWS then enrolls it in extended support and starts charging.  
   *Do:* Upgrade PostgreSQL 14 to a major version in standard support. Test on a snapshot first; Blue/Green Deployments keep the cut-over short.
7. **EKS · prod-next** (us-east-1) — Fee starts soon, $365/mo from 27 Mar 2027  
   Standard support ends 27 Mar 2027. The cluster then moves to extended support by default.  
   *Do:* Upgrade to 1.35: check for removed Kubernetes APIs and update add-ons and node groups at each step.
8. **Lambda · 1 function(s) on python3.9** (us-east-1) — Deadline, –  
   Runtime deprecated on 15 Dec 2025: no more security patches from AWS.  
   *Do:* Move these functions to a supported runtime and redeploy. No fee, but code fixes get blocked on the date shown.
9. **CloudWatch Logs · /ecs/api-prod** (us-east-1) — Review, $300/mo (save up to $150)  
   Ingesting about 600 GB a month (Standard class).  
   *Do:* Check the log level and what your team actually searches. Drop DEBUG in production and filter noisy sources. Logs that are rarely read can go to a new Infrequent Access group at half the ingestion price.
10. **CloudWatch Logs · /ecs/api-prod** (us-east-1) — Review, $78.00/mo (save up to $78.00)  
   No retention set: 2,600 GB stored and growing, kept forever.  
   *Do:* Set a retention period that matches how far back your team actually looks (often 30–90 days).
11. **CloudWatch Metrics · 25 custom metrics** (us-east-1) — Review, $4.50/mo  
   25 custom metrics published in the last two weeks, about $4.50 a month.  
   *Do:* Compare against the metrics your dashboards and alarms actually use, and stop publishing the rest (high-cardinality dimensions are the usual cause).

## Method

- Read-only scan: list and describe calls only. Nothing was changed, and no log content or data was read.
- Prices are AWS list prices for US East (N. Virginia); other regions can be slightly higher. Reserved Instances and Savings Plans do not cover extended-support charges.
- RDS and Aurora vCPUs are taken from the instance size (large = 2, xlarge = 4, Nxlarge = 4N). Multi-AZ standbys are counted.
- A month is 730 hours.
- EKS dates: bundled table (verified 14 Dec 2026).
- ElastiCache dates: bundled table (verified 14 Dec 2026).
- Lambda runtime dates: bundled table (verified 14 Dec 2026).
- RDS and Aurora dates: bundled table (verified 14 Dec 2026).
