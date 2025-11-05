# Joplin Nonprofits ETL Refactor

This branch (`refactor/etl-modular`) is a ground-up rebuild of the data
pipeline. The goal is a composable set of small scripts that can be tested,
maintained, and extended without the legacy cross-coupling.

The previous scripts have been moved under `src/nonprofits/etl/old/`. They are
left untouched as references while the new pipeline comes online.

## Data Sources

| Source | Status | Notes |
| ------ | ------ | ----- |
| TEOS XML (`https://apps.irs.gov/pub/epostcard/990/xml/{year}/...`) | ✅ | Sparse and occasionally stale, still emits monthly XML bundles. Treat 404s as expected and ingest whatever is present. |
| 990-N e-Postcard bulk (`https://apps.irs.gov/pub/epostcard/data-download-epostcard.zip`) | ✅ | Reliable, contains principal officer and contact info. |
| IRS BMF (Missouri subset) | ✅ | Minimal but useful for EIN enumeration and legacy names. |
| Missouri IRS index (RAAS CSV) | ⚠️ | Current URLs return 404; re-enable when a working feed appears. |

## Target Layout

```
src/nonprofits/etl/
├── old/                    # Legacy scripts (read-only)
├── fetch/
│   ├── teos_xml.py         # Discover + download + extract TEOS XML bundles
│   ├── epostcard.py        # Download 990-N bulk file
│   └── bmf.py              # Fetch/update BMF snapshot
├── parse/
│   ├── headers.py          # ReturnHeader parsing (990 series)
│   ├── details.py          # Organization/financial/officer extraction
│   └── postcard.py         # 990-N row parsing
├── load/
│   ├── filings.py          # Upsert 990 filings, with officer/person linkage
│   ├── postcard.py         # Upsert 990-N filings + person linkage
│   └── enrichment.py       # Optional BMF/MO index loaders
└── pipeline/
    ├── ingest_990.py       # CLI orchestration: fetch + load for 990 XML
    ├── ingest_990n.py      # CLI orchestration for 990-N
    └── backfill.py         # Reprocess cached XML when parsers change (TODO)
```

Each module should **do one thing well**:

* **Fetchers** never touch the database; they only download and cache files.
* **Parsers** accept in-memory XML/CSV/JSON and return simple dataclasses.
* **Loaders** translate dataclasses into database writes with clear upsert rules.
* **Pipelines** orchestrate fetch → parse → load and provide CLI surface area.

## Database Plan

* `irs_990_filing` (new name for the cleaned `irs_990_return`) — canonical 990/990EZ/990PF/T row keyed by `(ein, tax_period, return_type)` with filer address, mission, financials, provenance.
* `irs_990n_filing` — keep existing schema, but load via the new modules.
* `person` + `person_role` — unify `irs_990_return_person` & `irs_990n_person`.
* `organization_bmf` — retain essential BMF columns.
* Optional `irs_990_index_mo` — revived only if we find a working feed.
* Views:
  * `organization_profile` — latest filing per EIN with mission/financial info.
  * `person_affiliations` (renamed from `person_organization_roles`) — board/officer rollups for UI display.

### Reset Workflow

1. Backup `data/returns/` (XML cache).
2. Drop legacy tables/columns (`irs_990_return` legacy fields, officer junctions).
3. Run fetchers to repopulate cache (skipping files already present).
4. Run parsers/loaders to fill the new tables.
5. Regenerate views and perform sanity checks (`COUNT(*) WHERE org_name IS NULL`).

## Immediate Tasks

1. Create the directory skeleton under `src/nonprofits/etl/`.
2. Port the TEOS downloader from `old/load_990_xml.py`, stripping DB calls. ✅ `fetch/teos_xml.py`, `pipeline/ingest_990 fetch`
3. Stand up a new parser+loader pair for 990 filings using the existing helpers. ✅ `parse/headers.py`, `parse/details.py`, `parse/filing.py`, `load/filings.py`
4. Do the same for 990-N. ✅ `fetch/epostcard.py`, `parse/postcard.py`, `load/postcard.py`, `pipeline/ingest_990n.py`
5. Write migrations for the schema cleanup (`irs_990_filing`, `person_role`). ✅ `alembic/versions/1d8b7d8bf5a5_create_modular_filing_tables.py`
6. Document CLI commands and smoke tests as they become available. ☐

### End-to-end ingest (current flow)

```
# Discover + download + extract XML bundles
poetry run nonprofits ingest-990 fetch --year 2025

# Parse cached XML and load into the new irs_990_filing/person_role tables
poetry run nonprofits ingest-990 load --source data/raw_xml/teos
# (when bootstrapping from historical cache, you can point --source at data/returns)

# 990-N e-Postcard bulk ingest
poetry run nonprofits ingest-990n fetch
poetry run nonprofits ingest-990n load --source data/raw_epostcard
```

Region filtering defaults to the ZIP/city allowlists defined in `Settings`; pass
`--no-enforce-region` to ingest everything in the cache.

After loading, sanity-check counts with:

```
sqlite3 data/nonprofits.db "SELECT COUNT(*) FROM irs_990_filing;"
sqlite3 data/nonprofits.db "SELECT COUNT(*) FROM irs_990n_filing;"
sqlite3 data/nonprofits.db "SELECT COUNT(*) FROM person_role;"
sqlite3 data/nonprofits.db "SELECT COUNT(*) FROM organization_profile;"
```

Keep commits focused and small (one module at a time). Update this README as the
new pieces land so future contributors understand the current state of the
refactor.
