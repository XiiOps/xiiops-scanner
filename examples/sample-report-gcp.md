# Hidden-fee scan · Example Co

Google Cloud project example-prod · scanned 2026-12-20 20:50 UTC

## Summary

- **Extra for old versions, if they keep running as they are:** $774/month ($9,286/year). The fix removes it.
- **Extra starting or rising within 6 months:** $876/month
- **Log stores keeping data past the included period:** 1
- **Automatic upgrades ahead:** 1

## What you pay now, and after the fix

| Resource | Now, per month | After the fix | You save | Extra paid so far (est.) |
|---|---|---|---|---|
| Cloud SQL · example-prod/orders | – | – | $409 | – |
| GKE · example-prod/ext-old | – | – | $365 | – |
| Cloud SQL · example-prod/tiny | – | – | $0.00 | – |
| **Total** | **$0.00** | **$0.00** | **$774** | **under $0.01** |

Monthly figures are what each resource costs if it keeps running all month (730 hours) as it is set up today. "So far" counts from when it was created or entered extended support, whichever is later, so a resource created minutes ago has only paid cents so far. Storage and data transfer are not included because the fix does not change them.

## Fix plan

1. **Cloud SQL · example-prod/orders** (us-central1) — Charging now, $409/mo → $818/mo from 1 Feb 2027  
   PostgreSQL 12 is in paid extended support (4 vCPU).  
   *Do:* Upgrade to PostgreSQL 16 or later, testing on a clone first.
2. **GKE · example-prod/ext-old** (us-central1) — Charging now, $365/mo  
   Extended channel, past standard support since 12 Aug 2026: +$0.50 per cluster-hour.  
   *Do:* Upgrade the control plane one minor version at a time, then the node pools.
3. **Cloud SQL · example-prod/tiny** (us-central1) — Charging now, $0.00/mo  
   MySQL 5.7 is in paid extended support (db-f1-micro).  
   *Do:* Upgrade to MySQL 8.4, testing on a clone first.
4. **Cloud SQL · example-prod/shop** (us-central1) — Fee starts soon, $102/mo from 1 Jan 2027  
   MySQL 8.0 enters paid extended support on 1 Jan 2027 (2 vCPU).  
   *Do:* Upgrade before that date to avoid the charge.
5. **GKE · example-prod/ext-next** (us-central1) — Fee starts soon, $365/mo from 25 Jan 2027  
   Extended channel: the extended-support fee starts when 1.34 leaves standard support.  
   *Do:* Upgrade before that date, or keep it and budget for the fee.
6. **GKE · example-prod/reg** (us-central1-a) — Deadline, –  
   Regular channel: no fee, but GKE upgrades the cluster when 1.34 leaves standard support.  
   *Do:* Upgrade on your own schedule before that date, after checking for deprecated APIs.
7. **Cloud Logging · example-prod/_Default** (global) — Review, –  
   Keeps logs for 365 days; everything past 30 days costs $0.01 per GiB per month.  
   *Do:* Check how far back your team really searches, and lower the retention or route older logs to Cloud Storage.

## Method

- Read-only scan: list and describe calls only. Nothing was changed, and no log content or data was read.
- Cloud SQL extended support is $0.07 per vCPU-hour in years 1–2 and $0.14 in year 3 (Iowa list price), doubled for high availability. Committed use discounts do not apply to it.
- vCPUs are read from the tier name (db-custom-4-16384 = 4). Shared-core tiers use Google's per-instance rate.
- GKE clusters on the Extended channel pay $0.50 per cluster-hour on top of the $0.10 management fee once their version leaves standard support. GKE dates are Google's published estimates.
- A month is 730 hours.
- Cloud SQL and GKE dates: bundled table (verified 17 Dec 2026).
