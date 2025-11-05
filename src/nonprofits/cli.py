from __future__ import annotations

import typer
from typing import Optional
from pathlib import Path

from nonprofits import __version__
from nonprofits.db import make_engine, init_db
from nonprofits.etl.old.sync import (
    record_etl_run_start,
    record_etl_run_finish,
    plan_sync,
    discover_and_update_manifest,
    process_bundles,
)
from nonprofits.etl.old.backfill_details import backfill_details_from_xml
from nonprofits.etl.old.backfill_people import backfill_990n_people
from nonprofits.etl.pipeline import ingest_990 as pipeline_ingest_990
from nonprofits.etl.pipeline import ingest_990n as pipeline_ingest_990n

app = typer.Typer(help="Nonprofits 990 ETL CLI for Joplin, MO region.")

app.add_typer(pipeline_ingest_990.app, name="ingest-990")
app.add_typer(pipeline_ingest_990n.app, name="ingest-990n")


@app.command("version")
def version() -> None:
    """Print the package version."""
    typer.echo(__version__)


@app.callback()
def main(
    verbose: Optional[bool] = typer.Option(
        False, "--verbose", "-v", help="Enable verbose logging."
    )
) -> None:
    _ = verbose


@app.command("init-db")
def init_db_cmd() -> None:
    """Bootstrap the database by creating tables."""
    engine = make_engine()
    init_db(engine)
    typer.echo("DB initialized (tables created).")


@app.command("sync-990")
def sync_990(
    year: int = typer.Option(..., "--year", "-y", help="IRS year page to use, e.g. 2024"),
    months: str = typer.Option(..., "--months", "-m", help="Comma-separated month numbers, e.g. 7,8,9"),
    dry_run: bool = typer.Option(True, "--dry-run/--no-dry-run", help="Only discover and plan; do not download/parse."),
    debug_discovery: bool = typer.Option(False, "--debug-discovery", help="Print discovery diagnostics."),
) -> None:
    """
    Discover and (optionally) ingest IRS Form 990 monthly bundles for a year.
    We parse the official IRS year page, collect ALL ZIP parts per month, and
    then download/scan those ZIPs when --no-dry-run is used.
    """
    run_id = record_etl_run_start()
    try:
        month_list = [int(x.strip()) for x in months.split(",") if x.strip()]
        manifests, parts_by_month = discover_and_update_manifest(year, month_list, debug=debug_discovery)

        total_parts = sum(len(v) for v in parts_by_month.values())
        typer.echo(f"Discovered/planned {len(manifests)} month(s) for {year}, total ZIP parts: {total_parts}")
        for m in sorted(parts_by_month.keys()):
            labels = ", ".join(p.label for p in parts_by_month[m]) or "NONE"
            typer.echo(f"  - {year:04d}-{m:02d}: {labels}")

        if dry_run:
            record_etl_run_finish(run_id, status="success", note="planned (dry-run)")
            return

        files_dl, xml_scanned, region_kept, upserts, problems = process_bundles(year, parts_by_month)
        note = f"ingest: files={files_dl}, xml={xml_scanned}, kept={region_kept}, upserts={upserts}"
        if problems:
            typer.echo("Issues encountered:")
            for p in problems:
                typer.echo(f"  ! {p}")
            note += f"; issues={len(problems)}"
        record_etl_run_finish(run_id, status="success", note=note)
    except Exception as ex:
        record_etl_run_finish(run_id, status="failed", note=str(ex))
        raise


@app.command("backfill-details")
def backfill_details_cmd(
    source: Path = typer.Argument(Path("./data/returns"), help="Directory containing saved IRS XML files."),
    batch_size: int = typer.Option(50, "--batch-size", "-b", help="Number of filings to apply per DB batch."),
    enforce_region: bool = typer.Option(True, "--enforce-region/--no-enforce-region", help="Respect region filters when parsing saved XML."),
) -> None:
    """
    Parse saved XML under `source` and populate mission, financial, and officer data.
    """
    processed, kept, updated = backfill_details_from_xml(source, batch_size=batch_size, enforce_region=enforce_region)
    typer.echo(f"Scanned {processed} XML file(s); region-kept {kept}; updated {updated} filings.")


@app.command("backfill-990n-people")
def backfill_990n_people_cmd(
    batch_size: int = typer.Option(200, "--batch-size", "-b", help="Flush every N filings (0 = no flush).")
) -> None:
    """Link 990-N principal officers into the shared person table."""
    processed, linked = backfill_990n_people(batch_size=batch_size)
    typer.echo(f"Processed {processed} filings; linked {linked} officer(s).")


if __name__ == "__main__":
    app()
