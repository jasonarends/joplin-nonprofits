from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple, Optional, Iterable
from urllib.parse import urljoin, urlparse
import re

import httpx
from lxml import html

# Canonical IRS roots
TEOS_ROOT = "https://www.irs.gov/charities-non-profits/"
TEOS_INDEX_URL = urljoin(TEOS_ROOT, "form-990-series-downloads")

APPS_ROOT = "https://apps.irs.gov/pub/epostcard/990/"
APPS_XML_ROOT = "https://apps.irs.gov/pub/epostcard/990/xml/"

# month name map (uppercased)
_MONTHS: Dict[str, int] = {
    "JANUARY": 1, "FEBRUARY": 2, "MARCH": 3, "APRIL": 4, "MAY": 5, "JUNE": 6,
    "JULY": 7, "AUGUST": 8, "SEPTEMBER": 9, "OCTOBER": 10, "NOVEMBER": 11, "DECEMBER": 12,
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "JUN": 6, "JUL": 7, "AUG": 8, "SEP": 9, "SEPT": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}


@dataclass(frozen=True)
class BundlePart:
    """
    One downloadable ZIP that belongs to (year, month).
    label: "YYYY-MM-pNN" (local filename stem).
    url: absolute URL to the ZIP.
    """
    year: int
    month: int
    label: str
    url: str


_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def _client() -> httpx.Client:
    return httpx.Client(
        timeout=45,
        headers={
            "User-Agent": _UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.7",
            "Connection": "keep-alive",
        },
        follow_redirects=True,
    )


def _fetch(url: str) -> str:
    with _client() as c:
        r = c.get(url)
        r.raise_for_status()
        return r.text


def _discover_available_years_from_index() -> Dict[int, str]:
    """
    Parse the TEOS index page and return {year: absolute_url}.
    """
    text = _fetch(TEOS_INDEX_URL)
    doc = html.fromstring(text)
    out: Dict[int, str] = {}

    for a in doc.xpath("//a[contains(@href,'form-990-series-downloads-')]"):
        href = a.get("href") or ""
        abs_url = href if href.startswith("http") else urljoin(TEOS_INDEX_URL, href)
        m = re.search(r"form-990-series-downloads-(20[0-9]{2})", href) or re.search(
            r"\b(20[0-9]{2})\b", " ".join(a.text_content().split())
        )
        if not m:
            continue
        y = int(m.group(1))
        out[y] = abs_url
    return out


def _resolve_year_url(year: int) -> str:
    """
    Find the IRS year-page URL, trying the predictable pattern first,
    then falling back to the index page.
    """
    candidate = urljoin(TEOS_ROOT, f"form-990-series-downloads-{year}")
    with _client() as c:
        r = c.get(candidate)
        if r.status_code == 200:
            return candidate
        if r.status_code != 404:
            r.raise_for_status()
    years = _discover_available_years_from_index()
    if year in years:
        return years[year]
    available = ", ".join(str(y) for y in sorted(years.keys(), reverse=True)) or "(none found)"
    raise RuntimeError(f"IRS year page for {year} not found. Available years: {available}")


def _month_num_from_text(s: str) -> Optional[int]:
    if not s:
        return None
    u = " ".join(s.split()).upper()

    for name, num in _MONTHS.items():
        if re.search(rf"\b{name}\b", u):
            return num

    m = re.search(r"(?:^|[^0-9])(1[0-2]|0?[1-9])(?:[^0-9]|$)", u)
    if m:
        try:
            mm = int(m.group(1))
            if 1 <= mm <= 12:
                return mm
        except Exception:
            pass

    m2 = re.search(r"\b20[0-9]{2}[-_/](1[0-2]|0[1-9])\b", u)
    if m2:
        return int(m2.group(1))

    return None


def _collect_zip_links_from_page(base_url: str) -> List[str]:
    """
    Parse any HTML directory or listing page and collect absolute .zip links.
    """
    try:
        text = _fetch(base_url)
    except httpx.HTTPStatusError:
        return []
    doc = html.fromstring(text)
    urls: List[str] = []
    for a in doc.xpath("//a[contains(@href, '.zip')]"):
        href = a.get("href") or ""
        abs_url = href if href.startswith("http") else urljoin(base_url, href)
        urls.append(abs_url)
    return urls


def _month_dir_candidates(year: int, month: int) -> List[str]:
    """
    Possible directory/listing pages that often exist on apps.irs.gov.
    We try several, as IRS has multiple layouts.
    """
    mm = f"{month:02d}"
    return [
        # PDF + XML often live together here
        urljoin(APPS_ROOT, f"{year}/{mm}/"),
        # sometimes XML is segregated under /xml/
        urljoin(APPS_XML_ROOT, f"{year}/{mm}/"),
        # fallback: year-level XML directory (some hosts index all months)
        urljoin(APPS_XML_ROOT, f"{year}/"),
        # fallback: year-level generic directory
        urljoin(APPS_ROOT, f"{year}/"),
    ]


def _prefer_xml_first(urls: Iterable[str]) -> List[str]:
    """
    Sort links so that filenames hinting XML come first, PDFs later.
    """
    def key(u: str) -> tuple[int, str]:
        name = u.rsplit("/", 1)[-1].lower()
        is_xml = int("xml" in name)
        # We want XML first => sort by (0, name) for xml; (1, name) for others
        return (0 if is_xml else 1, name)
    return sorted(set(urls), key=key)


def discover_month_parts_by_directories(year: int, months: Iterable[int], debug: bool = False) -> Dict[int, List[BundlePart]]:
    """
    Attempt to discover all zip parts by scraping month directory/listing pages
    on apps.irs.gov. Prefer 'xml' zips, but include pdfs if xmls are absent.
    """
    out: Dict[int, List[BundlePart]] = {}

    for m in sorted(set(months)):
        candidates = _month_dir_candidates(year, m)
        found: List[str] = []
        for base in candidates:
            links = _collect_zip_links_from_page(base)
            # keep only links that *look* like this month/year
            mm = f"/{m:02d}/"
            if base.endswith(f"/{m:02d}/"):
                # strict filter when month subdir is present in base
                links = [u for u in links if f"/{year}/" in u]
            else:
                # infer from filename or path segments (looser)
                links = [u for u in links if (f"/{year}/" in u or str(year) in u)]
            found.extend(links)
            if debug:
                print(f"[teos_discovery] month {m:02d} candidate base {base} -> {len(links)} zips")
        # de-dup and prefer xml
        found = _prefer_xml_first(found)
        labeled: List[BundlePart] = []
        for idx, u in enumerate(found, start=1):
            label = f"{year:04d}-{m:02d}-p{idx:02d}"
            labeled.append(BundlePart(year=year, month=m, label=label, url=u))
        if labeled:
            out[m] = labeled

        if debug and not labeled:
            print(f"[teos_discovery] month {m:02d}: no zips discovered via directory listings")

    return out


# --------- (optional) fallback to year page mapping ---------

def _collect_month_headings(doc: html.HtmlElement) -> List[Tuple[int, html.HtmlElement]]:
    heads: List[Tuple[int, html.HtmlElement]] = []
    for tag in ("h2", "h3", "h4"):
        for h in doc.xpath(f"//{tag}"):
            mm = _month_num_from_text(h.text_content())
            if mm:
                heads.append((mm, h))
    return heads


def _nearest_preceding_heading_month(a_node: html.HtmlElement, month_heads: List[Tuple[int, html.HtmlElement]]) -> Optional[int]:
    for mm, h in reversed(month_heads):
        if h in a_node.xpath("preceding::*"):
            return mm
    return None


def discover_month_parts_via_yearpage(year: int, months: Iterable[int], debug: bool = False) -> Dict[int, List[BundlePart]]:
    """
    Fallback: parse the IRS 'Form 990 series downloads – YEAR' page,
    map every zip link to its nearest preceding month heading (or infer from URL).
    """
    year_url = _resolve_year_url(year)
    html_text = _fetch(year_url)
    doc = html.fromstring(html_text)

    all_zip_links = doc.xpath("//a[contains(@href, '.zip')]")
    heads = _collect_month_headings(doc)

    grouped: Dict[int, List[str]] = {}
    for a in all_zip_links:
        href: str = a.get("href") or ""
        abs_url = href if href.startswith("http") else urljoin(year_url, href)
        link_text = " ".join(a.text_content().split())

        mm = _nearest_preceding_heading_month(a, heads)
        if not mm:
            mm = _month_num_from_text(link_text) or _month_num_from_text(abs_url)

        if not mm:
            continue
        grouped.setdefault(mm, []).append(abs_url)

    out: Dict[int, List[BundlePart]] = {}
    req = set(months)
    for m in sorted(grouped.keys()):
        if m not in req:
            continue
        urls = _prefer_xml_first(grouped[m])
        labeled: List[BundlePart] = []
        for idx, u in enumerate(urls, start=1):
            label = f"{year:04d}-{m:02d}-p{idx:02d}"
            labeled.append(BundlePart(year=year, month=m, label=label, url=u))
        if labeled:
            out[m] = labeled

    if debug:
        print(f"[teos_discovery] year-page fallback months present: {sorted(out.keys())}")
    return out


# --------- public entry point ---------

def discover_month_parts(year: int, months: Iterable[int], debug: bool = False) -> Dict[int, List[BundlePart]]:
    """
    Primary discovery:
      1) Try month directory listings on apps.irs.gov (preferred).
      2) If a month has no results, fall back to the IRS year page mapping.
    """
    months_set = sorted(set(months))
    via_dirs = discover_month_parts_by_directories(year, months_set, debug=debug)
    missing = [m for m in months_set if m not in via_dirs]
    if not missing:
        return via_dirs

    via_year = discover_month_parts_via_yearpage(year, missing, debug=debug)
    combined = dict(via_dirs)
    combined.update(via_year)
    return combined
