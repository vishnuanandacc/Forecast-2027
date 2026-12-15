# Data pull spec

Read `CLAUDE.md` first. This lists exactly what is pulled from Shopify, by whom, and the checks to run after. The files land in `data/raw/` for `notebooks/01_build_datasets.ipynb`.

All queries are ShopifyQL. They were tested on the retail store on 2026-12-15 (through Shopify's analytics, which runs the same ShopifyQL). Everything is pulled **by day**; the build notebook makes Sunday–Saturday weeks. Daily totals are in the store's timezone (America/New_York) already.

## How the pull works

One script, `src/pull_shopify.py`, pulls **both stores** through Shopify's Admin GraphQL API and writes CSVs to `data/raw/`. Nothing is exported by hand.

**Connection (one-time setup, per store):**
1. In each store (retail `antique-candle-co.myshopify.com`, and Antique Candle Co. Wholesale), create a Shopify app for this project with the **`read_reports`** permission, and install it on that store. Follow Shopify's current steps for creating an app for your own store. Shopify's docs also say `shopifyqlQuery` needs "Level 2" protected customer data access; turn that on in the app's settings if Shopify asks for it.
2. Copy each store's Admin API access token into `.env`:
   ```
   SHOPIFY_RETAIL_DOMAIN=antique-candle-co.myshopify.com
   SHOPIFY_RETAIL_TOKEN=...
   SHOPIFY_WHOLESALE_DOMAIN=<wholesale>.myshopify.com
   SHOPIFY_WHOLESALE_TOKEN=...
   ```
   `.env` is in `.gitignore` and is never committed or pasted into chat.
3. Test the connection: the script's first step reads `shop { name ianaTimezone }` from both stores and prints them. If either call fails, stop and fix the app or token. Don't continue with one store.

**What the script does:**
- Sends each query below as `shopifyqlQuery(query: "...")` and reads `tableData` (columns and rows). If `parseErrors` is not empty, it stops and prints them.
- Writes one CSV per query and chunk, with Shopify's column names unchanged.
- Checks the two stores' timezones match (retail is America/New_York). If they differ, it stops.
- On a rate-limit response (HTTP 429 or a throttled error), waits and retries the same query, up to 5 times. It never skips a chunk.
- Appends one row per file to `data/raw/pull_log.csv`.
- API version: the latest stable version that includes `shopifyqlQuery`, set in `config.yaml`.

## Retail store

**R0. Start of history** → `retail_history_check.csv`
```
FROM sales SHOW net_sales, orders
GROUP BY year
SINCE 2015-01-01 UNTIL <end>
ORDER BY year
```

**R1. Shopify's own yearly totals** (control totals for the final check) → `retail_totals_by_year.csv`
```
FROM sales SHOW gross_sales, discounts, returns, net_sales, orders
GROUP BY year, sales_channel
SINCE <start> UNTIL <end>
ORDER BY year, sales_channel
```

**R2. Daily sales by channel** → `retail_sales_daily_<year>.csv`
```
FROM sales SHOW gross_sales, discounts, returns, net_sales, orders,
  quantity_ordered, net_items_sold
GROUP BY day, sales_channel
SINCE <year>-01-01 UNTIL <year>-12-31
ORDER BY day
```

**R3. Daily sales by new vs. returning customer** → `retail_new_returning_daily_<year>.csv`
```
FROM sales SHOW net_sales, orders, new_customers
GROUP BY day, sales_channel, new_or_returning_customer
SINCE <year>-01-01 UNTIL <year>-12-31
ORDER BY day
```
`new_customers` adds up across days (a customer is new on one day only). Returning customers don't add up across days, so the notebook uses returning **orders**, not returning customers, for weekly data.

**R4. Cohorts** (one file, full history) → `retail_cohorts.csv`
```
FROM sales SHOW customers, orders, net_sales
GROUP BY customer_cohort_quarter, quarters_since_first_purchase
WHERE sales_channel != 'Amazon Channel - CED'
  AND sales_channel != 'Draft Orders'
SINCE <start> UNTIL <end>
ORDER BY customer_cohort_quarter, quarters_since_first_purchase
```
`quarters_since_first_purchase`: -1 = the first order itself (so `customers` at -1 is the cohort size), 0 = repeat orders in the same quarter, 1 = the next quarter, and so on. Rows with 0 customers and negative net sales are returns booked in that quarter; keep them.

**R5. Customers per year** → `retail_customers_by_year.csv`
```
FROM sales SHOW customers, new_customers, returning_customers, orders, net_sales
GROUP BY year
WHERE sales_channel != 'Amazon Channel - CED'
  AND sales_channel != 'Draft Orders'
SINCE <start> UNTIL <end>
ORDER BY year
```
`customers` = distinct customers who ordered that year.

**R6. Funnel start check** → `funnel_history_check.csv`
```
FROM sessions SHOW sessions
GROUP BY year
SINCE 2015-01-01 UNTIL <end>
ORDER BY year
```

**R7. Daily funnel by session source** → `funnel_daily_<year>.csv` (from the first year with sessions)
```
FROM sessions SHOW sessions, bounces, sessions_with_cart_additions,
  sessions_that_reached_checkout, sessions_that_completed_checkout
GROUP BY day, referrer_source, traffic_type
SINCE <year>-01-01 UNTIL <year>-12-31
ORDER BY day
```
The notebook sums across sources for the sitewide funnel. Session-source buckets (e.g. social + paid = paid social) are mapped in `config.yaml`.

## Wholesale store

**W0. Start of history** → `wholesale_history_check.csv`: same query as R0, run on the wholesale store.

**W1. Shopify's own yearly totals** → `wholesale_totals_by_year.csv`: same query as R1.

**W2. Daily sales by retailer** → `wholesale_sales_daily_<year>.csv`
```
FROM sales SHOW gross_sales, discounts, returns, net_sales, orders,
  quantity_ordered
GROUP BY day, customer_id, sales_channel, new_or_returning_customer
SINCE <year>-01-01 UNTIL <year>-12-31
ORDER BY day
```
`customer_id` identifies the retailer; the build notebook scrambles it on load. Don't add `company_name`.

## Subscriptions

Subscription **revenue** comes from R2 (Recharge Subscriptions and Appstle Subscription channels). Subscriber **counts** come from the apps:

| File | Source | Content |
|---|---|---|
| `recharge_subscribers_monthly.csv` | Recharge | By month: active subscriptions at month end, new, cancelled |
| `appstle_subscribers_monthly.csv` | Appstle | Same columns |

How these two are pulled (API or export) is decided when we get to them. Until real files exist, nothing that depends on them is built or tested.

## Checks after pulling (before the build notebook runs)

| # | Check | Passes if | If it fails |
|---|---|---|---|
| 1 | Daily vs. yearly totals | For each store, year and sales channel, the sum of daily `net_sales` equals R1/W1 to the cent | Re-pull that year. |
| 2 | Complete years | Every year from `<start>` to `<end>` has a file for R2, R3, R7 and W2, with no missing days in R2 | Pull the missing file. |
| 2b | Same timezone | Both stores report the same `ianaTimezone` | Stop and ask the user. |
| 3 | No personal data | No file has a column with name, email, address or phone in it, and no value containing `@` | Delete the file and re-pull without the field. |
| 4 | Log | `pull_log.csv` has one row per file | Add the missing rows. |