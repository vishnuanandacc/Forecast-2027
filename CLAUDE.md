# Forecast 2027: Antique Candle Co (ACC)

Rules for working in this repo: how it's organized, how code is written, and how data is handled. Read this before changing anything. If a rule here changes, update this file in the same change.

This repo builds the data behind ACC's 2027 revenue forecast.

## Scope changes

When a request goes beyond what this file or the current notebook's prompt covers (a new data source, a new dataset or column, a new definition, a new kind of analysis, or a change to an existing rule):

1. **Stop before doing the work.**
2. **Tell the user** what the request adds or changes, in one or two sentences.
3. **Ask the user** whether to update this file (and the notebook's prompt, if it applies) to include it.
4. Do the work only after the user says yes, and make the update to this file in the same change.

If the user says no, do only what's already in scope.

## Real data only

- **Code is built, run and tested only on real data** pulled from the real sources. No placeholder, sample, synthetic, mocked or made-up data, ever, including "just to test the code".
- **Every value in `config.yaml` is real:** either read from the data (column names, channel names, timezones, dates) or a decision the user has made (thresholds, mappings). Never write `PLACEHOLDER` or a guessed value. If a value isn't known, stop and ask.
- **If real data can't be reached, stop and fix the connection** (API access, credentials in `.env`) or ask the user for an export. Never work around a missing source.

## Repo structure

```
forecast-2027/
  CLAUDE.md
  README.md                    # how to set up and run, in a few lines
  config.yaml                  # all settings: dates, mappings, tags, tolerances
  requirements.txt             # pinned package versions
  .gitignore                   # must include data/raw/, .env, checkpoints
  prompts/                     # specs for each notebook
  notebooks/                   # numbered in run order: 01_, 02_, ...
  src/                         # shared Python functions used by notebooks
  data/
    raw/                       # extracts as pulled; never committed
    processed/                 # final datasets (Parquet + CSV); no personal data
  reports/                     # validation reports and other outputs
```

- Put things where they belong: settings in `config.yaml`, reusable logic in `src/`, one-off steps in the notebook.
- Notebooks are numbered in the order they run. Each one reads only what the notebook before it wrote.
- Notebooks after `01_build_datasets` read only from `data/processed/`, never from `data/raw/`.
- File and folder names: lowercase, words separated by underscores, no spaces.

## Git

- Never commit `data/raw/`, `.env`, credentials, tokens or files with personal data.
- Small commits, one change each. Messages say what changed and why, in plain words: "Add Amazon order tagging", not "updates".
- Before committing a notebook: restart the kernel and run all cells, so it's proven to work top to bottom.
- Don't commit large outputs (images, big tables) inside notebooks; write them to `reports/` instead.

## Coding rules

The code should be easy for anyone on the team to read and change. Simple beats clever every time.

- **Write plain, step-by-step code.** One idea per line. No chained one-liners that do five things.
- **Use clear names.** `net_sales_by_week`, not `df2` or `x`. Name dataframes after what one row is: `daily_sales`, `weekly_sales`.
- **Keep functions short** (roughly 30 lines or fewer) and give each one a one-line docstring saying what it does.
- **Comment the what and the why.** Say what a step does and why it's done that way: `# Move returns to the week they were refunded, because Shopify books returns on the refund date`. A comment like `# filter rows` says too little.
- **No hardcoded numbers or names in code.** Dates, tags, channel mappings and tolerances come from `config.yaml`.
- **Don't build abstractions before they're needed.** Copying three lines twice is fine; a framework is not.
- **Prefer pandas basics:** `merge`, `groupby`, `assign`, `query`. Avoid `apply` with long lambdas, and avoid loops over rows.
- **No unit tests per function.** Checks happen only at the four checkpoints in "Cleaning and validation" below.
- **Fail loudly.** If an input is missing a column or a check fails, stop with a message that says what's wrong and where.
- **Same input, same output.** No randomness without a fixed seed; no results that depend on the day the code runs.
- Python 3.12. Packages: pandas, pyarrow, pyyaml, requests, python-dotenv; DuckDB only if a join is too slow in pandas. Add a package only when it's clearly needed, and pin it in `requirements.txt`.

## Notebook rules

- Start each notebook with a short markdown cell: what it does, what it reads, what it writes.
- One markdown heading per step, then the code for that step.
- Keep cells short. If a cell needs scrolling, move the logic into a function in `src/`.
- End with a summary cell: rows per output, date range, and totals.
- Notebooks only do what their prompt in `prompts/` says. No extra analysis "while we're here".

## Data rules

### How data is pulled
- **Both Shopify stores** (retail and wholesale) are pulled by one script, `src/pull_shopify.py`, through Shopify's Admin GraphQL API (`shopifyqlQuery`). It runs the queries in `prompts/00_data_pull_spec.md` and writes the results to `data/raw/`.
- Each store has its own Shopify app with the `read_reports` permission. The store domains and access tokens live in `.env` (`SHOPIFY_RETAIL_DOMAIN`, `SHOPIFY_RETAIL_TOKEN`, `SHOPIFY_WHOLESALE_DOMAIN`, `SHOPIFY_WHOLESALE_TOKEN`). `.env` is never committed.
- Every pull is logged in `data/raw/pull_log.csv`: file, store, query, date range, rows, net sales total, pulled at.

### Privacy
- Retail data is pulled as totals only, so it contains no customer rows.
- Wholesale data is by retailer. The retailer's Shopify customer ID is turned into a scrambled key (salted SHA-256) in the first loading step; company names and the raw ID are dropped right after and never written to `data/processed/`.
- The salt lives in an environment variable (`ACC_HASH_SALT`), never in code, notebooks, config or this file.
- No query ever includes customer names, emails, addresses or phone numbers.
- `data/raw/` stays local and is never shared. Only `data/processed/` is shared.

### Definitions
| Item | Rule |
|---|---|
| Revenue | **Always Shopify Net Sales** (gross product sales − discounts − returns; excludes shipping, tax, gift card sales). |
| Returns timing | Shopify's basis: returns count on the day they're processed. Pulling Shopify's daily totals gives this automatically. |
| Dates | **Order date for both retail and wholesale** (the date Shopify records the sale). Store timezone: **America/New_York** (retail, read from Shopify). The pull script reads each store's timezone from the API and stops if the two stores differ. Shopify's daily totals already use the store timezone, so no conversion. |
| Weeks | Sunday to Saturday, labeled by the Sunday. Built from daily data; never use ShopifyQL's own `week`. |
| New / returning | Shopify's own definition, computed on the store's full history: new = the customer's first-ever order; returning = any later order. Subscription renewals are returning. |
| Cohort | Shopify's `customer_cohort_quarter` (quarter of first order) and `quarters_since_first_purchase`. |
| Funnel | Shopify Analytics (not GA4), retail store only. Sessions → added to cart → reached checkout → converted, plus bounces. Express checkout (e.g. Shop Pay from a product page) skips the cart, so sessions reaching checkout can exceed sessions adding to cart; that's real, not an error. Weekly rates are calculated from weekly counts, never by averaging daily rates. |
| Session source vs. attribution | Session source = where a visit came from (`referrer_source` × `traffic_type`; used in the funnel). Order attribution = which channel gets credit for a first order (not used until audited). Don't mix them. |

### Channels
Each Shopify sales channel is mapped to one forecast channel in `config.yaml`:

| Forecast channel | Shopify sales channels |
|---|---|
| Website | Online Store, Shop, Facebook & Instagram, Kitenzo and Antique Candle Co.: Choose (bundle apps; their orders are online orders) |
| Subscriptions | Recharge Subscriptions, Appstle Subscription (both are retail) |
| Warehouse (POS) | Point of Sale |
| Other retail | Small channels: LTK, Etsy Integration, TikTok, Send To Many, Shopify Mobile, Buy Button. Kept in totals and reported on their own line. |
| Amazon | Amazon Channel - CED (orders tagged "amazon"). Always kept separate from Website. |
| Excluded | Draft Orders; $0 influencer/gifting apps (ShopMy, Upfluence). Listed in the exclusions table with rows and dollars. |
| Wholesale | Wholesale Shopify store. All wholesale orders come through Faire; the store has no traffic of its own, so there is no wholesale funnel. |

- A Shopify channel that isn't in `config.yaml` stops the build until it's mapped. Never fold it in silently.
- Whether more Amazon orders sit untagged in Online Store is checked against the Amazon order export. Until then, Amazon = the Amazon Channel - CED channel.
- NetSuite doesn't split wholesale from retail, and books wholesale on ship date: use it only to check yearly company totals, with a tolerance that allows for timing.

### Sources
| Data | Source |
|---|---|
| Retail sales, customers, cohorts, funnel | Shopify Admin API, retail store (`src/pull_shopify.py`) |
| Wholesale sales by retailer | Shopify Admin API, wholesale store (`src/pull_shopify.py`) |
| Subscriptions | Recharge and Appstle |
| Amazon order list | Amazon order export (provided by the team) |
| ASP | Separate internal tool (export) |
| Campaign calendar | Google Sheet "Campaign Timeline", Campaigns tab |
| Totals check | Shopify's own yearly totals; NetSuite for company totals |

### Campaign calendar
- One row per campaign in the Google Sheet. Soft and hard launch are one row, starting at the soft launch.
- Every campaign has a group (from the Groups tab) and a treatment. Final treatment = the override if set, otherwise the group's default.
- A blank end date means a one-day campaign.

### Cleaning and validation

There are exactly four kinds of check. Don't add checks anywhere else, and don't skip these.

| # | When | What to check | Passes if | If it fails |
|---|---|---|---|---|
| 1 | Right after loading each raw file | The columns the notebook needs are all there | Every column listed in `config.yaml` for that file exists | Stop. Print the file name and the missing columns. |
| 2 | Right after removing excluded channels (Draft Orders, $0 apps, etc.) | What was removed | Nothing to pass: print one table with reason, rows removed and net sales removed | Not a failure. The table is there so any gap with Shopify can be explained. |
| 3 | Right after a merge that should keep one row per day or per week | Row count before vs. after the merge | The count is the same | Stop. Print both counts and the name of the merge. |
| 4 | At the end, before saving | Totals against the source systems | Net sales by year and channel are within `shopify_tolerance` of Shopify's own report; company totals by year are within `netsuite_tolerance` of NetSuite | Stop. Print the year, channel, our total, their total and the gap. |

Notebook-specific checks (for example, funnel steps in order, or no personal data in outputs) are listed in that notebook's prompt and run at checkpoint 4.

What a check looks like in code. Keep it this simple:

```python
# Checkpoint 3: adding campaign flags must not duplicate weeks.
rows_before = len(weekly_sales)
weekly_sales = weekly_sales.merge(campaign_weeks, on="week_start", how="left")
assert len(weekly_sales) == rows_before, (
    f"Merge with campaign_weeks changed row count: {rows_before} -> {len(weekly_sales)}"
)
```

Other rules:
- Channel mappings, exclusions and tolerances live in `config.yaml`.
- A failed check stops the run. Don't loosen a tolerance or turn a check into a warning to get past it; find out why it failed.
- Every processed dataset is described in `data/processed/data_dictionary.md`: what one row is, each column with its definition, and where it came from.