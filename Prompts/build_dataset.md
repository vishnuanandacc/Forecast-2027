# Prompt: build `notebooks/01_build_datasets.ipynb`

Read `CLAUDE.md` first. Its definitions and rules apply here and win if anything below conflicts with them.

## Task

Build a Jupyter notebook, `notebooks/01_build_datasets.ipynb`, that turns the raw pulls in `data/raw/` (listed in `prompts/00_data_pull_spec.md`) into clean weekly datasets in `data/processed/`, and checks them against Shopify's own totals.

The raw data is already Shopify's daily totals, so this notebook mostly maps channels, rolls days up to Sunday–Saturday weeks, and checks totals. Keep it short.

**In scope:** loading, channel mapping, exclusions, weekly rollups, cohort and customer tables, campaign weeks, checks, data dictionary.

**Out of scope:** EDA, charts, modeling. Do not add them.

**Real data only** (see `CLAUDE.md`): build and test every step on the real files in `data/raw/`. No placeholder, sample or made-up data or config values. If a file a step needs isn't there yet, don't build or test that step; say which file is missing.

## Setup

- Python 3.12, pandas, pyarrow, pyyaml. Pin versions in `requirements.txt`.
- Logic lives in `src/` (short functions with a one-line docstring); notebook cells call those functions. One markdown heading per step.
- Settings live in `config.yaml`: file paths, channel mapping, session-source mapping, exclusions, tolerances, campaign group colors.
- The notebook runs top to bottom with no manual steps and gives the same result every run.

## Inputs (data/raw/)

| File(s) | From pull spec | Used for |
|---|---|---|
| `retail_totals_by_year.csv`, `wholesale_totals_by_year.csv` | R1, W1 | Final check against Shopify |
| `retail_sales_daily_<year>.csv` | R2 | Weekly sales by channel |
| `retail_new_returning_daily_<year>.csv` | R3 | New vs. returning split |
| `retail_cohorts.csv` | R4 | Cohort table |
| `retail_customers_by_year.csv` | R5 | Customers per year |
| `funnel_daily_<year>.csv` | R7 | Funnel tables |
| `wholesale_sales_daily_<year>.csv` | W2 | Wholesale weekly and retailer tables |
| `recharge_subscribers_monthly.csv`, `appstle_subscribers_monthly.csv` | Subscriptions (how they're pulled is still to be decided) | Subscriber counts |
| `campaigns.csv` | Export of the Google Sheet "Campaign Timeline", Campaigns tab | Campaign weeks |
| `netsuite_totals.csv` | Team export | Company total check |
| `asp_weekly.csv` (optional) | Team export | ASP |

## Steps

### 1. Load
- Load every file. **Checkpoint 1:** required columns (listed per file in `config.yaml`) are present.
- Wholesale: replace `customer_id` with `retailer_key` (salted SHA-256, salt from env var `ACC_HASH_SALT`; stop with a clear error if it's missing). Drop `customer_id` right after.

### 2. Map channels and apply exclusions
- Map each Shopify `sales_channel` to a forecast channel using `config.yaml` (Website, Subscriptions, Warehouse (POS), Other retail, Amazon, Excluded). Wholesale store rows are all Wholesale.
- If a sales channel isn't in the mapping, stop and list it with its net sales.
- Drop rows mapped to Excluded (Draft Orders, $0 influencer/gifting apps). **Checkpoint 2:** print one table of what was removed: channel, rows, orders, net sales, by year.
- Amazon stays as its own channel; it is never part of Website.

### 3. Weeks
- `src/weeks.py`: `week_start(date)` = the Sunday on or before the date. Also `bfcm_week_start(year)` = the Sunday of the week containing Thanksgiving (4th Thursday of November).
- Every weekly table covers every week from the first to the last **complete** week, with zeros for weeks with no sales. Drop the current partial week.

### 4. `weekly_sales` (week × forecast channel)
From R2 and R3, summed from days to weeks:
- `net_sales`, `gross_sales`, `discounts`, `returns`, `orders`, `units` (= `net_items_sold`)
- `aov` = net_sales ÷ orders (0 if no orders)
- `units_per_order` = units ÷ orders
- `new_customer_orders`, `returning_orders`, `new_customer_net_sales`, `returning_net_sales`, `new_customers` (retail channels only)
- `is_bfcm_week` (True for the BFCM week)

Also write `weekly_sales_by_shopify_channel` (week × Shopify sales channel, same sales columns) so Online Store can be used on its own where the funnel needs it.

### 5. `weekly_funnel` and `weekly_funnel_by_source`
From R7:
- Map `referrer_source` × `traffic_type` to a session-source bucket using `config.yaml` (paid social, organic social, paid search, organic search, email, direct, other).
- `weekly_funnel_by_source` (week × bucket): `sessions`, `bounces`, `sessions_with_cart`, `sessions_reached_checkout`, `sessions_converted`, and the rates below.
- `weekly_funnel` (week, sitewide): the same columns, summed across buckets.
- Rates, always from the weekly counts (never averages of daily rates). `cart_to_checkout` can be above 1 because express checkout skips the cart: `bounce_rate` = bounces ÷ sessions; `add_to_cart_rate` = with cart ÷ sessions; `reached_checkout_rate` = reached checkout ÷ sessions; `cvr` = converted ÷ sessions; `cart_to_checkout` = reached checkout ÷ with cart; `checkout_to_order` = converted ÷ reached checkout.

### 6. `cohorts_quarterly` and `customers_yearly`
- `cohorts_quarterly` from R4, one row per cohort quarter × quarters since first purchase: `customers`, `orders`, `net_sales`, plus `cohort_size` (customers at -1) and `pct_customers_active` = customers ÷ cohort size (for 0 and above). Keep return-only rows.
- `customers_yearly` from R5 as is, plus `orders_per_customer` and `net_sales_per_customer`.

### 7. Wholesale tables
From W2:
- `weekly_wholesale` (week): `net_sales`, `gross_sales`, `discounts`, `returns`, `orders`, `units`, `aov`, `active_retailers` (distinct retailers ordering that week), `new_retailers`.
- `wholesale_retailers_yearly` (year): `active_retailers` (ordered at least once that year), `new_retailers`, `reorder_rate` (of retailers active last year, % active this year), `orders_per_retailer`, `avg_order_size`, `net_sales`.

### 8. `monthly_subscribers`
From the Recharge and Appstle files: month, app, active at month end, new, cancelled; plus a combined total per month.

### 9. `weekly_campaigns`
From `campaigns.csv`:
- Final treatment = override if set, else the auto treatment. Drop campaigns whose final treatment is Exclude.
- A blank end date = a one-day campaign.
- Expand each campaign to every Sunday–Saturday week it overlaps.
- One row per week × campaign group: `active` (0/1), `days_active` (0–7), `n_campaigns`, `treatment`, `campaign_names` (joined with "; ").

### 10. ASP
If `asp_weekly.csv` exists, align it to `week_start` and write `weekly_asp`. If not, skip and note it in the validation report.

## Outputs (data/processed/)

Parquet and CSV for each: `weekly_sales`, `weekly_sales_by_shopify_channel`, `weekly_funnel`, `weekly_funnel_by_source`, `cohorts_quarterly`, `customers_yearly`, `weekly_wholesale`, `wholesale_retailers_yearly`, `monthly_subscribers`, `weekly_campaigns`, `weekly_asp` (if available).

Also:
- `data/processed/data_dictionary.md`: for each dataset, what one row is, and each column with its definition and source. Generate it from a schema defined in `src/` so it can't drift from the code.
- `reports/validation_report.md`: the results of every check below, the exclusions table, and rows per dataset.

## Checks (checkpoint 4, before saving)

Each check stops the run if it fails, and prints what failed and by how much.

| # | Check | Passes if |
|---|---|---|
| 1 | Retail vs. Shopify | Net sales by year × Shopify sales channel from the daily files equals R1, within `shopify_tolerance` (default $1) |
| 2 | Wholesale vs. Shopify | Net sales by year from W2 equals W1, within `shopify_tolerance` |
| 3 | Company vs. NetSuite | Retail + wholesale net sales by year (excluding Amazon and Excluded channels) is within `netsuite_tolerance` (default 3%, because NetSuite books wholesale on ship date). The gap is reported every year, pass or fail. |
| 4 | Weekly = daily | Each weekly table's total by year equals the daily data it came from |
| 5 | Complete weeks | No missing weeks in any weekly table |
| 6 | Funnel steps in order | Every week and bucket: converted ≤ reached checkout ≤ sessions, and with cart ≤ sessions. Reached checkout **may** exceed with cart (express checkout skips the cart), so that is not checked; instead the report lists the weeks where it happens. Every rate that divides by sessions is between 0 and 1; `cart_to_checkout` can be above 1. |
| 7 | Funnel sums | `weekly_funnel_by_source` sessions summed across buckets equals `weekly_funnel` sessions, every week |
| 8 | Cohorts | Sum of `cohorts_quarterly.net_sales` equals R5 net sales summed over all years, within `shopify_tolerance` |
| 9 | Campaigns | Every kept campaign has a group from the Groups list and a start date; no end date before its start date |
| 10 | No personal data | No column in `data/processed/` is named like name/email/address/phone/customer_id, and no value contains `@` |

## End-of-notebook summary cell

Print: the date range covered, rows per dataset, net sales by year × forecast channel, and the exclusions table.

## Values that come from the real data

Set these in `config.yaml` from the real pulled files, never by guessing:
- Column names: exactly as Shopify returns them in the raw CSVs.
- Shopify sales channel names: exactly as they appear in `retail_totals_by_year.csv`. Every name found must be mapped (see `CLAUDE.md` → Channels); an unmapped name stops the build.
- `referrer_source` and `traffic_type` values: exactly as they appear in the funnel files.
- `end_date`: the last Saturday on or before the last day of data pulled.
- Store timezone: from the pull log (read from each store by the pull script).
- Campaign treatment values: exactly as in the Google Sheet (`Baseline event`, `Incremental campaign`, `Exclude`).

Tolerances and thresholds are decisions already made: `shopify_tolerance` = $1, `netsuite_tolerance` = 3%.

Amazon: until the Amazon order export is compared with Shopify, Amazon = the "Amazon Channel - CED" sales channel only.