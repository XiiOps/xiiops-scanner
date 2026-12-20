# Hidden-fee scan · Example Co

Azure subscription 00000000-example · scanned 2026-12-20 20:50 UTC

## Summary

- **vCores billed for extended support now:** 8 (multiply by 730 hours and your region's rate)
- **vCores entering paid extended support within 6 months:** 3
- **Log stores keeping data past the included period:** 1
- **Automatic upgrades ahead:** 0

## What you pay now, and after the fix

| Resource | Now, per month | After the fix | You save | Extra paid so far (est.) |
|---|---|---|---|---|
| Azure Database for PostgreSQL · rg/legacy | – | – | $0.00 | – |
| **Total** | **$0.00** | **$0.00** | **$0.00** | **under $0.01** |

Monthly figures are what each resource costs if it keeps running all month (730 hours) as it is set up today. "So far" counts from when it was created or entered extended support, whichever is later, so a resource created minutes ago has only paid cents so far. Storage and data transfer are not included because the fix does not change them.

## Fix plan

1. **Azure Database for MySQL · rg/billing** (eastus) — Charging now, not priced (see notes)  
   In paid extended support since 1 Oct 2026 (4 vCores + HA standby).  
   *Do:* Upgrade the major version, testing on a restored copy first.
2. **Azure Database for PostgreSQL · rg/legacy** (westeurope) — Charging now, $0.00/mo  
   In paid extended support since 1 Sep 2026 (8 vCores).  
   *Do:* Upgrade the major version, testing on a restored copy first.
3. **Azure Database for MySQL · rg/app** (eastus) — Fee starts soon, from 1 Feb 2027  
   Standard support ends 31 Jan 2027 (2 vCores).  
   *Do:* Upgrade before then to avoid the charge.
4. **Azure Database for PostgreSQL · rg/pg14** (westeurope) — Fee starts soon, from 1 Feb 2027  
   Standard support ends 31 Jan 2027 (1 vCore).  
   *Do:* Upgrade before then to avoid the charge.
5. **AKS · rg/lts** (eastus) — Review, –  
   Premium tier with Long-Term Support.  
   *Do:* Check whether this cluster still needs LTS. If it upgrades regularly, the Standard tier costs less.
6. **Log Analytics · rg/logs-prod** (eastus) — Review, –  
   Workspace retention is 730 days; Analytics logs include 31, and the rest is charged per GB per month.  
   *Do:* Set retention per table, keep long retention only where it is needed, and check the largest tables with the Usage table.

## Method

- Read-only scan: list and describe calls only. Nothing was changed, and no log content or data was read.
- Azure bills extended support per vCore-hour at a rate set by region. HA standbys count; each read replica is billed for its own vCores; stopped servers are not charged.
- vCores are read from the SKU name (Standard_D4ds_v4 = 4).
- A month is 730 hours.
- Azure database dates: bundled table (verified 17 Dec 2026).
- Extended-support rate: not supplied; costs shown as vCore-hours.
