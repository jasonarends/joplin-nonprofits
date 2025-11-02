from __future__ import annotations

import typer
from typing import Optional

from nonprofits import __version__
from nonprofits.db import make_engine, init_db
from nonprofits.etl.sync import record_etl_run_start, record_etl_run_finish, plan_sync


app = typer.Typer(help="Nonprofits 990 ETL CLI for Joplin, MO region.")


@app.command("version")
def version() -> None:
    """
    Print the package version.
    """
    typer.echo(__version__)


@app.callback()
def main(
    verbose: Optional[bool] = typer.Option(
        False, "--verbose", "-v", help="Enable verbose logging."
    )
) -> None:
    """
    Root command (callback) for global options.
    """
    # We’ll wire logging later; keep placeholder for now.
    _ = verbose

@app.command("init-db")
def init_db_cmd() -> None:
    """
    Bootstrap the SQLite (or configured) database by creating tables.

    Note: We will migrate to Alembic-managed schema, but this enables
    a quick first run and local testing.
    """
    engine = make_engine()
    init_db(engine)
    typer.echo("DB initialized (tables created).")

@app.command("sync-990")
def sync_990(
    year: int = typer.Option(..., "--year", "-y", help="Calendar year of TEOS monthly bundles."),
    months: str = typer.Option(..., "--months", "-m", help="Comma-separated month numbers, e.g. 7,8,9"),
    dry_run: bool = typer.Option(True, "--dry-run/--no-dry-run", help="Only plan and log; do not download/parse yet."),
) -> None:
    """
    Plan a 990 sync for the given year/months.
    Currently: records ETL run + ensures bundle manifest rows exist.

    Example:
      nonprofits sync-990 -y 2025 -m 7,8 --dry-run
    """
    run_id = record_etl_run_start()
    try:
        month_list = [int(x.strip()) for x in months.split(",") if x.strip()]
        manifests = plan_sync(year, month_list)

        typer.echo(f"Planned {len(manifests)} bundle(s) for {year}:")
        for mf in manifests:
            typer.echo(f"  - {mf['label']} (processed={mf['processed']}, url={mf['source_url'] or 'N/A'})")

        if dry_run:
            record_etl_run_finish(run_id, status="success", note="planned (dry-run)")
        else:
            # placeholder for next step: download, parse, upsert filings
            # (we will implement in the next increment)
            record_etl_run_finish(run_id, status="success", note="planned (no-op)")
    except Exception as ex:
        record_etl_run_finish(run_id, status="failed", note=str(ex))
        raise

if __name__ == "__main__":
    app()
