from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer

from nonprofits.etl.fetch.epostcard import EPOSTCARD_URL, fetch_epostcard
from nonprofits.etl.load.postcard import upsert_postcards
from nonprofits.etl.parse.postcard import parse_postcard_rows


app = typer.Typer(help="Fetch and ingest IRS 990-N e-Postcard data.")


@app.command("fetch")
def fetch_command(
    url: str = typer.Option(
        EPOSTCARD_URL,
        "--url",
        "-u",
        help="990-N bulk ZIP URL",
        show_default=True,
    ),
    force_download: bool = typer.Option(False, "--force-download", help="Re-download even if cached"),
    force_extract: bool = typer.Option(False, "--force-extract", help="Re-extract text file if present"),
) -> None:
    summary = fetch_epostcard(url=url, force=force_download, force_extract=force_extract)
    typer.echo(json.dumps(summary, indent=2))


def _read_lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return text.splitlines()


def _resolve_source(path: Path) -> Optional[Path]:
    if path.is_file():
        return path
    if path.is_dir():
        candidates = sorted(path.glob("*.txt")) + sorted(path.glob("*.csv"))
        if candidates:
            return candidates[-1]
    return None


@app.command("load")
def load_command(
    source: Path = typer.Option(Path("./data/raw_epostcard"), "--source", "-s", help="Path to extracted 990-N text file or directory"),
    url: str = typer.Option(EPOSTCARD_URL, "--source-url", help="Original download URL (for provenance)"),
    limit: int = typer.Option(0, "--limit", "-n", help="Maximum rows to ingest (0 = all)"),
    enforce_region: bool = typer.Option(True, "--enforce-region/--no-enforce-region", help="Apply region allowlists"),
) -> None:
    if not source.exists():
        typer.echo(json.dumps({"error": f"source path not found: {source}"}))
        raise typer.Exit(code=1)

    resolved = _resolve_source(source)
    if not resolved:
        typer.echo(json.dumps({"error": f"no 990-N text file found at {source}"}))
        raise typer.Exit(code=1)

    lines = _read_lines(resolved)
    records_iter = parse_postcard_rows(lines)

    records = []
    count = 0
    for record in records_iter:
        records.append(record)
        count += 1
        if limit and count >= limit:
            break

    stats = upsert_postcards(records, source_url=url, enforce_region=enforce_region)
    stats["rows_read"] = count
    stats["source_file"] = str(resolved)
    typer.echo(json.dumps(stats, indent=2))


if __name__ == "__main__":
    app()
