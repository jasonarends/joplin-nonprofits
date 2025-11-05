from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator, Optional, Tuple

import typer

from nonprofits.etl.fetch.teos_xml import fetch_year
from nonprofits.etl.parse.filing import parse_filing, ParsedFiling
from nonprofits.etl.load.filings import upsert_filings
from nonprofits.etl.load.filters import region_allows


app = typer.Typer(help="Fetch TEOS XML bundles (990-series) and cache their XML files.")


@app.command("fetch")
def fetch_command(
    year: int = typer.Option(..., "--year", "-y", help="IRS directory year (e.g. 2025)"),
    max_months: int = typer.Option(12, "--max-months", help="Limit months (1..max_months)"),
    suffixes: str = typer.Option("ABC", "--suffixes", help="Bundle suffixes to probe (e.g. AB)"),
    force_download: bool = typer.Option(False, "--force-download", help="Re-download even if ZIP exists locally"),
    overwrite_extract: bool = typer.Option(False, "--overwrite-extract", help="Re-extract XML even if output exists"),
) -> None:
    summaries = fetch_year(
        year=year,
        max_months=max_months,
        suffixes=suffixes,
        force_download=force_download,
        overwrite_extract=overwrite_extract,
    )
    typer.echo(json.dumps(summaries, indent=2))


def _iter_xml_files(source: Path, bundle: Optional[str] = None) -> Iterator[Tuple[str, Path]]:
    if bundle:
        base = source / bundle
        paths = sorted(p for p in base.rglob("*.xml"))
    else:
        paths = sorted(p for p in source.rglob("*.xml"))
    for xml_path in paths:
        rel_parent = xml_path.parent.relative_to(source)
        label = str(rel_parent).replace("/", "_")
        yield (label or source.name, xml_path)


@app.command("load")
def load_command(
    source: Path = typer.Option(Path("./data/raw_xml/teos"), "--source", "-s", help="Directory of extracted XML bundles"),
    bundle: Optional[str] = typer.Option(None, "--bundle", "-b", help="Only process this bundle label"),
    limit: int = typer.Option(0, "--limit", "-n", help="Maximum number of XML files to process (0 = all)"),
    batch_size: int = typer.Option(50, "--batch-size", help="Records per DB transaction batch"),
    enforce_region: bool = typer.Option(True, "--enforce-region/--no-enforce-region", help="Apply region allowlists"),
) -> None:
    if not source.exists():
        typer.echo(json.dumps({"error": f"source directory not found: {source}"}))
        raise typer.Exit(code=1)

    processed = 0
    kept = 0
    stats_total = {"inserted": 0, "updated": 0, "roles": 0}
    batch: list[ParsedFiling] = []

    for bundle_label, xml_path in _iter_xml_files(source, bundle=bundle):
        if limit and processed >= limit:
            break
        processed += 1
        parsed = parse_filing(xml_path, bundle_label=bundle_label)
        if not parsed:
            continue
        if enforce_region and not region_allows(parsed.header):
            continue
        kept += 1
        batch.append(parsed)
        if len(batch) >= batch_size:
            batch_stats = upsert_filings(batch)
            for key, value in batch_stats.items():
                stats_total[key] = stats_total.get(key, 0) + value
            batch.clear()

    if batch:
        batch_stats = upsert_filings(batch)
        for key, value in batch_stats.items():
            stats_total[key] = stats_total.get(key, 0) + value

    summary = {
        "processed_xml": processed,
        "kept_after_region": kept,
        **stats_total,
    }
    typer.echo(json.dumps(summary, indent=2))


if __name__ == "__main__":
    app()
