# xiiops-scan

A read-only scan that finds hidden cloud fees on **AWS**, **Google Cloud** and **Azure**. The AWS checks are listed first; see [Google Cloud](#google-cloud) and [Azure](#azure) below.

On AWS it finds and prices:

- **Version fees**: EKS clusters, RDS and Aurora databases, and ElastiCache Redis OSS caches that are already in paid extended support, or that will be within 6 months. It also flags upgrades AWS will force on a fixed date.
- **Lambda runtime deadlines**: functions on deprecated runtimes and the date AWS blocks updates to them.
- **Log and metric waste**: CloudWatch log groups with no retention, the log groups that ingest the most data, and custom metric counts.

The output is an HTML report (see `examples/sample-report.html`), a Markdown copy and JSON. The report puts the findings in fix order and shows a cost for each one.

The scan only uses list and describe calls. It never changes anything, and it never reads log contents, database data or S3 objects.

**Run it yourself, or let us run it.** The scanner is free to use under the Apache-2.0 licence. If you would rather not set it up, or you want the findings fixed, [XiiOps](https://xiiops.com/scan) runs it with read-only access and removes what it finds for a fixed price.

---

## 1. Install

You need Python 3.9 or later (AWS CloudShell works).

```bash
git clone https://github.com/XiiOps/xiiops-scanner.git
cd xiiops-scanner
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[test]'   # the [test] extra adds pytest and moto for the unit tests
```

## 2. Try it on your own account first

If your AWS profile can read EKS, RDS, ElastiCache, Lambda and CloudWatch, run:

```bash
xiiops-scan --profile my-profile --company "My test" -v
```

The report goes to `./reports/`. Open the `.html` file in a browser.

Useful flags:

| Flag | What it does |
|---|---|
| `--regions us-east-1,eu-west-1` | Scan only these regions (by default it scans every region enabled for the account) |
| `--services eks,rds` | Scan only some services: `eks, rds, elasticache, lambda, logs, metrics` |
| `--cost-explorer` | Also show extended-support charges that are already on the bill (Cost Explorer charges $0.01 per request; this makes 2–4) |
| `--no-price-lookup` | Skip the AWS Price List lookup for ElastiCache node prices |
| `--out folder` | Where to write reports |

## 3. Scanning a client's account

The client creates a read-only role that only your AWS account can assume, using an External ID that is unique to them.

1. **Make an External ID for the client** (once per client, and keep it with their records):
   ```bash
   python3 -c "import secrets; print('xiiops-' + secrets.token_urlsafe(18))"
   ```
2. **Send the client** `iam/xiiops-readonly-scan-role.yaml` along with:
   - your AWS account ID (12 digits), which goes in the `XiiOpsAccountId` parameter
   - their External ID
   
   They create the stack in CloudFormation (**Create stack → Upload a template file**), then send you the `RoleArn` from the stack's Outputs tab.
3. **Run the scan** with your own credentials:
   ```bash
   xiiops-scan --profile xiiops \
     --role-arn arn:aws:iam::<client-account-id>:role/XiiOpsReadOnlyScan \
     --external-id <their-external-id> \
     --company "Client Co" --cost-explorer
   ```
4. **Tell them to delete the stack** when the work is finished. Deleting it removes the role and all access.

The permissions in the template are the same as the policy published on <https://xiiops.com/security>. If you change one, change the other (`iam/policy.json` is a plain copy of the policy).

**Cost to the client:** reading log-ingestion metrics uses `GetMetricData`, which AWS bills at $0.01 per 1,000 metrics. That usually comes to a few cents. With `--cost-explorer` there is also about $0.04 of Cost Explorer requests.

## 4. How the numbers are worked out

- **EKS:** $0.60 per cluster-hour in extended support instead of $0.10, so $365 extra per cluster per month.
- **RDS and Aurora:** $0.10 per vCPU-hour in years 1–2 of extended support and $0.20 in year 3. vCPUs come from the instance size, and a Multi-AZ standby is counted as well. Aurora Serverless v2 is priced on its minimum ACUs, which gives a lower bound.
- **ElastiCache Redis OSS:** an 80% premium on the on-demand node price in years 1–2 and 160% in year 3. Node prices come from the AWS Price List API, using your own credentials rather than the client's.
- **CloudWatch Logs:** $0.50/GB ingestion (Standard), $0.25/GB (Infrequent Access) and $0.03/GB-month storage. Ingestion volume comes from the last 7 days of the `IncomingBytes` metric.
- **Custom metrics:** tiered from $0.30 per metric per month. The first 10 are free.

All prices are US East list prices. Other regions can be a little higher. A month is counted as 730 hours.

## 5. Keeping dates current

- **EKS and RDS/Aurora:** the scanner reads support dates from the AWS APIs `eks:DescribeClusterVersions` and `rds:DescribeDBMajorEngineVersions`. If those aren't available, it falls back to the tables in `xiiops_scan/lifecycle.py`.
- **ElastiCache and Lambda:** dates come only from those tables, because AWS has no lifecycle API for them.

Re-check the AWS pages listed in `SOURCES` about once a month, and whenever AWS announces a change. Then update the tables and `LAST_VERIFIED`. The report shows which source each date came from.

## 6. Tests

```bash
pip install -e ".[test]"
pytest -q
python3 examples/make_sample.py   # rebuilds the sample report from a mocked account
```

The tests use [moto](https://github.com/getmoto/moto) to fake an AWS account, so they make no real AWS calls.


---

## Google Cloud

Checks Cloud SQL for MySQL and PostgreSQL instances in (or entering) paid extended support, GKE clusters on the Extended channel past standard support (and clusters on other channels facing an automatic upgrade), and Cloud Logging buckets that keep logs longer than the 30 days included in the price.

It runs read-only `gcloud` list commands, so the easiest place to run it is **Google Cloud Shell**, which already has `gcloud` signed in. The account needs the **Viewer** role (`roles/viewer`) on each project.

```bash
git clone https://github.com/XiiOps/xiiops-scanner.git && cd xiiops-scanner
pip3 install --user -q .
~/.local/bin/xiiops-scan --cloud gcp --company "My test" -v                 # current project
~/.local/bin/xiiops-scan --cloud gcp --projects proj-a,proj-b --company "Client Co"
~/.local/bin/xiiops-scan --cloud gcp --all-projects --company "Client Co"
```

`--services cloudsql,gke,logging` limits the checks. A project where the Cloud SQL Admin API is not enabled is noted in the report and skipped.

**Numbers:** Cloud SQL extended support is $0.07 per vCPU-hour in years 1–2 and $0.14 in year 3 (Iowa list price), doubled for high availability; vCPUs come from the tier name. GKE Extended-channel clusters pay $0.50 per cluster-hour extra ($365 a month). GKE dates are Google's published estimates. Year three of Cloud SQL extended support is taken as starting two years after extended support began, and the report marks that as an estimate.

## Azure

Checks Azure Database for MySQL and PostgreSQL flexible servers in (or entering) paid extended support, AKS clusters on the Premium tier with Long-Term Support, and Log Analytics workspaces that keep data longer than the 31 days included.

It runs read-only `az` list commands, so the easiest place to run it is **Azure Cloud Shell**. The account needs the **Reader** role on each subscription.

```bash
git clone https://github.com/XiiOps/xiiops-scanner.git && cd xiiops-scanner
pip3 install --user -q .
~/.local/bin/xiiops-scan --cloud azure --company "My test" -v               # current subscription
~/.local/bin/xiiops-scan --cloud azure --all-subscriptions --company "Client Co"
```

**Pricing:** Microsoft sets the extended-support rate per vCore-hour by region and only shows it in the Azure pricing calculator. Without a rate, the report counts the vCores and vCore-hours affected. To get dollar figures, look up your region's rate and pass it:

```bash
~/.local/bin/xiiops-scan --cloud azure --azure-rate <USD per vCore-hour> --company "Client Co"
```

HA standbys are counted, each read replica is billed for its own vCores, and stopped servers are not charged.

## Keeping the dates current

Each cloud's dates and prices live in one file, with the page they came from and the day they were checked: `lifecycle.py` (AWS), `gcp.py` and `azure.py`. Re-check those pages monthly and bump `LAST_VERIFIED` in the file you change.

## Licence

Apache License 2.0. See [LICENSE](LICENSE).
