# xiiops-scan

**Find the hidden fees on your AWS, Google Cloud or Azure bill, with a read-only scan you can run yourself in about 10 minutes.**

Cloud providers keep old Kubernetes and database versions running after their support date, but they charge extra for it. Nothing breaks, so the invoice is usually the first warning. For example, an EKS cluster on an old Kubernetes version costs $0.60 an hour instead of $0.10, which is $365 extra every month for each cluster. Logs that are kept forever, and metrics nobody looks at, add to the bill in the same quiet way.

This tool lists those fees in your account. For each one, it shows what it costs now, what it would cost after the fix, the date the charge starts or rises, and what to do about it.

It is made by [XiiOps](https://xiiops.com). The support dates it checks are also on the [cloud end-of-support calendar](https://xiiops.com/end-of-support-calendar).

![The top of a sample report](examples/sample-report.png)

*The top of a sample report for a fictional company. To see the whole thing, download [`examples/sample-report.html`](examples/sample-report.html) and open it in a browser.*

---

## Contents

1. [What it checks](#1-what-it-checks)
2. [Is it safe to run?](#2-is-it-safe-to-run)
3. [Run it on AWS](#3-run-it-on-aws)
4. [Run it on Google Cloud](#4-run-it-on-google-cloud)
5. [Run it on Azure](#5-run-it-on-azure)
6. [Reading the report](#6-reading-the-report)
7. [All options](#7-all-options)
8. [Ready-made examples](#8-ready-made-examples)
9. [Permissions it needs](#9-permissions-it-needs)
10. [What a scan costs](#10-what-a-scan-costs)
11. [Troubleshooting](#11-troubleshooting)
12. [Let XiiOps run it for you](#12-let-xiiops-run-it-for-you)
13. [How the numbers are worked out](#13-how-the-numbers-are-worked-out)
14. [For contributors](#14-for-contributors)

---

## 1. What it checks

| Cloud | Old versions that cost extra | Logs and metrics |
|---|---|---|
| **AWS** | EKS clusters, RDS and Aurora databases, ElastiCache Redis OSS caches, OpenSearch and Elasticsearch domains, Lambda runtimes | CloudWatch log groups with no retention, the log groups that ingest the most data, custom metric counts |
| **Google Cloud** | GKE clusters (Extended channel fees and automatic upgrades), Cloud SQL for MySQL and PostgreSQL | Cloud Logging buckets that keep logs longer than the free 30 days |
| **Azure** | Azure Database for MySQL and PostgreSQL flexible servers, AKS clusters on Long-Term Support | Log Analytics workspaces that keep data longer than the included period |

It reports what is **already being charged**, what **starts charging in the next 6 months**, and upgrades the provider will **force on a fixed date**.

## 2. Is it safe to run?

Yes. The scanner only reads.

- It only makes **list and describe** calls. It never creates, changes or deletes anything.
- It reads **settings and versions**, for example "this database runs PostgreSQL 12 on 4 vCPUs". It never reads the contents of your logs, databases, storage buckets or code.
- When you run it yourself, **nothing leaves your account**. The report is written to a folder on the machine where you run it. It is not uploaded anywhere.
- All the code is in this repository, so you or your security team can read exactly what runs.

## 3. Run it on AWS

The easiest place is **AWS CloudShell**: a terminal inside the AWS console that is already signed in as you. There is nothing to install on your computer.

**You need:** an AWS user or role that can read your resources. If you can open the EKS, RDS and CloudWatch pages in the console, you almost certainly have enough. The exact list is in [section 9](#9-permissions-it-needs).

**Step 1: open CloudShell.** Sign in to the AWS console. Click the terminal icon `>_` in the top bar, or search for "CloudShell". Any region is fine: the scanner checks every region by itself.

**Step 2: install the scanner.** Copy and paste these lines, then press Enter:

```bash
git clone https://github.com/XiiOps/xiiops-scanner.git
cd xiiops-scanner
python3 -m venv .venv
source .venv/bin/activate
pip install .
```

What these do, line by line: download the code, go into its folder, create a private Python environment for it, switch that environment on, and install the scanner into it.

**Step 3: run the scan.** Replace `Your company` with your company's name. The name is only printed on the report.

```bash
xiiops-scan --company "Your company" -v
```

It usually takes 2 to 5 minutes, because it looks at every region. When it finishes, it prints a short summary and the name of the report file, like this:

```
Account 123456789012: 11 findings across 17 regions
  Extra for old versions:   $1,115/month if left as they are ($1,919 now → $804 after the fix)
  Extra paid so far (est.): $15,066
  Starting within 6 months: $1,186/month
  Logs and metrics:         $382/month to review (up to $228 removable)
Report: reports/your-company-123456789012-20261221.html
```

**Step 4: download and open the report.** In CloudShell, click **Actions → Download file** and type the path it printed, starting with the `xiiops-scanner` folder. For the example above:

```
xiiops-scanner/reports/your-company-123456789012-20261221.html
```

Open the downloaded `.html` file in any web browser. [Section 6](#6-reading-the-report) explains what is in it.

**Next time:** CloudShell keeps your files, so you only need to switch the environment back on and run the scan:

```bash
cd ~/xiiops-scanner && source .venv/bin/activate
git pull && pip install .     # optional: update to the latest version first
xiiops-scan --company "Your company"
```

**Running it on your own computer instead:** you need Python 3.9 or newer and `git`, and AWS credentials set up with `aws configure` or `aws sso login`. Then follow steps 2 to 4 in your terminal. If you use a named profile, add `--profile <profile-name>`. The report is in the `reports` folder inside `xiiops-scanner`.

## 4. Run it on Google Cloud

The easiest place is **Google Cloud Shell**, which is already signed in with `gcloud`.

**You need:** the **Viewer** role (`roles/viewer`) on each project you want to scan.

**Step 1: open Cloud Shell.** In the Google Cloud console, click the terminal icon `>_` at the top right.

**Step 2: install the scanner.** Same as on AWS:

```bash
git clone https://github.com/XiiOps/xiiops-scanner.git
cd xiiops-scanner
python3 -m venv .venv
source .venv/bin/activate
pip install .
```

**Step 3: run the scan.** Pick one:

```bash
# the project Cloud Shell is currently set to
xiiops-scan --cloud gcp --company "Your company" -v

# specific projects: project IDs, separated by commas, no spaces
xiiops-scan --cloud gcp --projects my-prod-project,my-staging-project --company "Your company" -v

# every active project you can see
xiiops-scan --cloud gcp --all-projects --company "Your company" -v
```

Not sure of your project IDs? Run `gcloud projects list` and use the values in the `PROJECT_ID` column.

**Step 4: download the report.** Use the file name it printed:

```bash
cloudshell download reports/<the file name it printed>.html
```

Or use the **⋮ (More) → Download** menu in Cloud Shell and type `xiiops-scanner/reports/<the file name>.html`.

If a project does not have the Cloud SQL Admin API turned on, the report says so and skips Cloud SQL for that project. Everything else is still checked.

## 5. Run it on Azure

The easiest place is **Azure Cloud Shell** in **Bash** mode, which is already signed in with `az`.

**You need:** the **Reader** role on each subscription you want to scan.

**Step 1: open Cloud Shell.** In the Azure portal, click the terminal icon `>_` in the top bar and choose **Bash**.

**Step 2: install the scanner.** Same as on AWS:

```bash
git clone https://github.com/XiiOps/xiiops-scanner.git
cd xiiops-scanner
python3 -m venv .venv
source .venv/bin/activate
pip install .
```

**Step 3: run the scan.** Pick one:

```bash
# the subscription Cloud Shell is currently set to
xiiops-scan --cloud azure --company "Your company" -v

# specific subscriptions: subscription IDs, separated by commas, no spaces
xiiops-scan --cloud azure --subscriptions <subscription-id-1>,<subscription-id-2> --company "Your company" -v

# every enabled subscription you can see
xiiops-scan --cloud azure --all-subscriptions --company "Your company" -v
```

Not sure of your subscription IDs? Run `az account list -o table` and use the `SubscriptionId` column.

**About Azure prices:** Microsoft only shows the extended-support price per vCore-hour in the [Azure pricing calculator](https://azure.microsoft.com/pricing/calculator/), and it differs by region. Without it, the report counts the vCores and vCore-hours affected instead of dollars. For dollar figures, look up your region's rate and pass it as a plain number in US dollars:

```bash
xiiops-scan --cloud azure --azure-rate <your region's rate> --company "Your company"
```

For example `--azure-rate 0.05` means $0.05 per vCore-hour. That number only shows the format; use your region's real rate.

**Step 4: download the report.** In Cloud Shell, click **Manage files → Download** and type `xiiops-scanner/reports/<the file name it printed>.html`.

## 6. Reading the report

Each scan writes **three files** with the same name into the `reports` folder, or the folder you choose with `--out`:

| File | What it is for |
|---|---|
| `.html` | The report to read. Open it in a browser, or print it to PDF. |
| `.md` | The same report as plain text, handy for a ticket or wiki page. |
| `.json` | The same data for scripts and spreadsheets. |

The file name is your company name, the account, project or subscription, and the date, for example `your-company-123456789012-20261221.html`.

**The cards at the top** sum up the whole scan:

| Card | What it means |
|---|---|
| **Extra for old versions** (red) | What old versions add to your bill every month if nothing changes, and the yearly total. Upgrading removes it. |
| **Extra already paid** | An estimate of what you have already paid for old versions, counted from when each resource was created or reached its extra-charge date, whichever is later. A resource created minutes ago shows only cents. |
| **Extra starting or rising in the next 6 months** | Fees that have not started yet, or that will go up, within 6 months. |
| **Log and metric costs to review** | Monthly log and metric costs worth checking, and how much of it can likely be removed. |
| **Automatic upgrades** | Resources the provider will upgrade on its own schedule, which can break things if nobody prepares. |

**"What you pay now, and after the fix"** is a table of every resource paying extra today: what it costs per month now, what it would cost after the upgrade, and the difference. Storage and data transfer are not included, because the upgrade does not change them.

**The fix plan** lists every finding, most urgent first. Each one has a label:

| Label | Meaning |
|---|---|
| **Charging now** | An extra fee is already on your bill. |
| **Forced upgrade** | The provider will upgrade it on a set date, whether you are ready or not. |
| **Fee starts soon** | No fee yet, but one starts on the date shown. |
| **Deadline** | No fee, but after the date shown you can no longer update it, for example an old Lambda runtime. |
| **Review** | A cost worth checking, such as logs kept forever. The saving depends on what you still need. |

Each finding also shows the date that matters, the price now and after the fix where it applies, and **What to do**.

**How this was worked out**, at the end, lists the prices used and where each date came from. Anything that could not be checked is listed under **Scan notes**.

All figures are estimates from public list prices and your resource settings. Your invoice is the final word.

## 7. All options

Type `xiiops-scan --help` to see them in the terminal too.

- Values with spaces need quotes, for example `--company "Acme Ltd"`.
- Lists are separated by commas with **no spaces**, for example `--regions us-east-1,eu-west-1`.
- A "switch" takes no value: you just add it, for example `-v`.

### Options for every cloud

| Option | What it does | Value to pass | If you leave it out |
|---|---|---|---|
| `--cloud` | Chooses which cloud to scan. | `aws`, `gcp` or `azure` | `aws` |
| `--company` | The name printed on the report and used in the file name. | Any text, e.g. `"Acme Ltd"` | `Your company` |
| `--services` | Runs only some of the checks. | A list of names from the table below | Every check for that cloud |
| `--out` | The folder the report files go into. It is created if it does not exist. | A folder path, e.g. `my-reports` | `reports` |
| `-v`, `--verbose` | Prints progress while it runs. | Switch | Only the summary is printed |
| `-h`, `--help` | Shows the options and stops. | Switch | |

Names for `--services`:

| Cloud | Names |
|---|---|
| AWS | `eks`, `rds` (RDS and Aurora), `elasticache`, `opensearch` (OpenSearch Service, including Elasticsearch domains), `lambda`, `logs` (CloudWatch Logs), `metrics` (CloudWatch custom metrics) |
| Google Cloud | `cloudsql`, `gke`, `logging` |
| Azure | `mysql`, `postgres`, `aks`, `loganalytics` |

### AWS only

| Option | What it does | Value to pass | If you leave it out |
|---|---|---|---|
| `--regions` | Scans only these regions. Faster if you know where your resources are. | Region codes, e.g. `us-east-1,eu-west-1` | Every region enabled for the account |
| `--profile` | Uses a named profile from your AWS credentials. Not needed in CloudShell. | The profile name, e.g. `prod` | Your default credentials |
| `--cost-explorer` | Also lists extended-support charges **already on your bill**, from Cost Explorer. AWS charges $0.01 per Cost Explorer request, and this makes 2 to 4. | Switch | Not read |
| `--no-price-lookup` | Skips the AWS Price List lookups for database, cache and OpenSearch prices. "Now" and "after the fix" then show "–", and so do the ElastiCache and OpenSearch fees that are based on the node price. | Switch | Prices are looked up |
| `--role-arn` | Scans **another** AWS account through a read-only role created there. See [section 12](#12-let-xiiops-run-it-for-you). | The role's ARN, e.g. `arn:aws:iam::123456789012:role/XiiOpsReadOnlyScan` | Scans the account you are signed in to |
| `--external-id` | The secret code that role requires. Use it with `--role-arn`. | The External ID set when the role was created | |

### Google Cloud only

| Option | What it does | Value to pass | If you leave it out |
|---|---|---|---|
| `--projects` | Scans these projects. | Project IDs, e.g. `my-prod-project,my-staging-project` | The project `gcloud` is set to |
| `--all-projects` | Scans every active project you can see. | Switch | |

### Azure only

| Option | What it does | Value to pass | If you leave it out |
|---|---|---|---|
| `--subscriptions` | Scans these subscriptions. | Subscription IDs, separated by commas | The subscription `az` is set to |
| `--all-subscriptions` | Scans every enabled subscription you can see. | Switch | |
| `--azure-rate` | Turns vCore counts into dollar amounts. | Your region's extended-support price in US dollars per vCore-hour, as a plain number | The report shows vCores and vCore-hours instead of dollars |

## 8. Ready-made examples

```bash
# AWS: everything, every region
xiiops-scan --company "Acme Ltd"

# AWS: only two regions (faster)
xiiops-scan --company "Acme Ltd" --regions us-east-1,eu-west-1

# AWS: only Kubernetes and databases
xiiops-scan --company "Acme Ltd" --services eks,rds

# AWS: also show charges already billed (costs about $0.04)
xiiops-scan --company "Acme Ltd" --cost-explorer

# AWS: from your own computer, with a named profile, reports in another folder
xiiops-scan --profile prod --company "Acme Ltd" --out ~/Desktop/scan

# Google Cloud: two projects, only Cloud SQL and GKE
xiiops-scan --cloud gcp --projects shop-prod,shop-dev --services cloudsql,gke --company "Acme Ltd"

# Azure: every subscription, with your region's rate
xiiops-scan --cloud azure --all-subscriptions --azure-rate <rate> --company "Acme Ltd"
```

## 9. Permissions it needs

**AWS:** read-only access to these actions. The same list is in [`iam/policy.json`](iam/policy.json).

```
eks:Describe*, eks:List*
rds:Describe*, rds:List*
elasticache:Describe*
es:ListDomainNames, es:DescribeDomains
lambda:GetFunction*, lambda:ListFunctions
logs:Describe*, logs:ListTagsForResource
cloudwatch:Describe*, cloudwatch:List*, cloudwatch:GetMetricData
ce:GetCostAndUsage, ce:GetCostForecast      (only used with --cost-explorer)
tag:GetResources, sts:GetCallerIdentity
pricing:GetProducts                         (prices for "now" and "after the fix")
```

If `pricing:GetProducts` is missing, the scan still runs; "now" and "after the fix" show "–", fees based on a node price are not estimated, and the report adds a scan note.

**Google Cloud:** the **Viewer** role (`roles/viewer`) on each project.

**Azure:** the **Reader** role on each subscription.

## 10. What a scan costs

Almost nothing.

- **AWS:** reading log volumes uses CloudWatch `GetMetricData`, which AWS bills at $0.01 per 1,000 metrics, so usually a few cents at most. With `--cost-explorer`, there are also 2 to 4 Cost Explorer requests at $0.01 each.
- **Google Cloud and Azure:** the list commands it runs are free.
- **AWS CloudShell and Google Cloud Shell** are free. **Azure Cloud Shell** can run without storage (choose the option that needs no storage account); if you attach storage instead, Azure bills a few cents for the file share.

## 11. Troubleshooting

| What you see | What to do |
|---|---|
| `xiiops-scan: command not found` | The private environment is off. Run `cd ~/xiiops-scanner && source .venv/bin/activate`, then try again. |
| `AccessDenied` or `not authorized` in the scan notes | Your user is missing one of the permissions in [section 9](#9-permissions-it-needs). The rest of the scan still works; only that check is skipped. |
| A region is listed as not scanned | That region is not enabled for your account. This is normal. |
| `gcloud is not installed` or `az is not installed` | Run it in Google Cloud Shell or Azure Cloud Shell, or install the Google Cloud CLI or Azure CLI and sign in first. |
| Cloud SQL Admin API is not enabled | That project does not use Cloud SQL, or the API is off. Nothing to do. |
| Azure findings say "not priced" | Add your region's rate with `--azure-rate`. See [section 5](#5-run-it-on-azure). |
| Nothing was found | Good news: your versions are current and your logs have retention set. Run it again before the next support date on your cloud. |
| `No module named venv` on your own computer | Install it, for example `sudo apt install python3-venv` on Ubuntu, then repeat step 2. |

Still stuck? [Open an issue](https://github.com/XiiOps/xiiops-scanner/issues) with the error message (remove your account IDs first), or email support@xiiops.com.

## 12. Let XiiOps run it for you

If you would rather not run it yourself, or you want the findings fixed, [XiiOps](https://xiiops.com/scan) runs the same scan for free and removes what it finds for a fixed price.

On AWS, you give XiiOps read-only access with the CloudFormation template in [`iam/xiiops-readonly-scan-role.yaml`](iam/xiiops-readonly-scan-role.yaml):

1. XiiOps sends you two values: its **12-digit AWS account ID** and an **External ID** made just for you.
2. In the AWS console, open **CloudFormation → Create stack → With new resources (standard) → Upload a template file**, and upload the template.
3. Fill in the parameters:
   - **XiiOpsAccountId:** the 12-digit account ID XiiOps sent you.
   - **ExternalId:** the External ID XiiOps sent you. It makes sure only XiiOps, with this code, can use the role.
   - **RoleName:** leave it as `XiiOpsReadOnlyScan`.
4. Tick the box that lets CloudFormation create IAM resources, then create the stack.
5. When it finishes, open the stack's **Outputs** tab and send the **RoleArn** value to XiiOps.

The role can only read, with exactly the permissions in [section 9](#9-permissions-it-needs). To remove all access at any time, **delete the stack**.

On Google Cloud, you give XiiOps the **Viewer** role on the projects to scan. On Azure, you add XiiOps as a guest with the **Reader** role, or you run the scan yourself and send the report.

**Scanning from the other side.** With your own AWS credentials, run:

```bash
xiiops-scan --role-arn <the RoleArn they sent> --external-id <their External ID> --company "Their company"
```

To make a new External ID for each account you scan:

```bash
python3 -c "import secrets; print('xiiops-' + secrets.token_urlsafe(18))"
```

## 13. How the numbers are worked out

A month is counted as 730 hours. Prices are public list prices; Reserved Instances, Savings Plans and committed-use discounts do not apply to extended-support charges.

- **EKS:** $0.60 per cluster-hour in extended support instead of $0.10, so $365 extra per cluster per month. AWS bills each started hour.
- **RDS and Aurora:** $0.10 per vCPU-hour in years 1 and 2 of extended support, and $0.20 in year 3. vCPUs come from the instance size, and a Multi-AZ standby counts too. Aurora Serverless v2 is priced at its minimum capacity, so that figure is a lower bound.
- **ElastiCache Redis OSS:** an extra 80% on the on-demand node price in years 1 and 2, and 160% in year 3.
- **OpenSearch Service:** since 7 Nov 2026 the fee on most older versions equals the on-demand instance price. Elasticsearch 5.6 pays $0.0065 per normalized instance hour. Data and dedicated master nodes are counted; UltraWarm nodes and storage are not.
- **"Now" and "after the fix" prices** for databases, caches and OpenSearch domains come from the AWS Price List API.
- **CloudWatch Logs:** $0.50 per GB ingested (Standard class), $0.25 per GB (Infrequent Access), $0.03 per GB-month stored. Ingestion uses the last 7 days, scaled to a month.
- **Custom metrics:** from $0.30 per metric per month, with the first 10 free.
- **Cloud SQL:** $0.07 per vCPU-hour in years 1 and 2 of extended support, and $0.14 in year 3 (Iowa list price), doubled for high availability.
- **GKE Extended channel:** $0.50 per cluster-hour extra once the version leaves standard support. GKE dates are Google's published estimates.
- **Azure databases:** your `--azure-rate` per vCore-hour. HA standbys count, each read replica counts for its own vCores, and stopped servers are not charged.
- **"Extra already paid"** assumes each resource ran without stopping since it was created or reached its extra-charge date.

AWS prices are for US East (N. Virginia); other regions can be slightly higher.

## 14. For contributors

**Tests:**

```bash
pip install -e ".[test]"
pytest -q
python3 examples/make_sample.py   # rebuilds the sample reports in examples/
```

The tests use [moto](https://github.com/getmoto/moto) to fake AWS, and fixed answers for `gcloud` and `az`, so they make no real cloud calls.

**Keeping dates current:** support dates and prices live in `xiiops_scan/lifecycle.py` (AWS), `xiiops_scan/gcp.py` and `xiiops_scan/azure.py`, each next to the page it came from. For EKS and RDS, the scanner reads dates live from AWS first and only falls back to the tables. Re-check the source pages once a month and update `LAST_VERIFIED` in the file you change. `iam/policy.json` and the CloudFormation template must always list the same permissions.

## Licence

Apache License 2.0. See [LICENSE](LICENSE).
