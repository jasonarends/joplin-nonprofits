from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
from zipfile import ZipFile

from lxml import etree


@dataclass
class ParsedHeader:
    ein: str
    tax_period: str
    return_type: str
    org_legal_name: Optional[str]
    address_line1: Optional[str]
    city: Optional[str]
    state: Optional[str]
    zip_code: Optional[str]


def iter_xml_members(zip_path: str):
    with ZipFile(zip_path) as zf:
        for name in zf.namelist():
            if not name.lower().endswith(".xml"):
                continue
            with zf.open(name) as fh:
                yield name, fh.read()


def parse_header(xml_bytes: bytes) -> Optional[ParsedHeader]:
    """
    Fast, tolerant parse of the ReturnHeader. IRS XML varies by form/version; we
    use multiple XPath candidates and stop early. We will centralize a map later.
    """
    try:
        root = etree.fromstring(xml_bytes)  # no DTD/network fetch
    except Exception:
        return None

    ns = root.nsmap.copy()
    if None in ns:
        ns["irs"] = ns.pop(None)

    def xp(paths):
        for p in paths:
            node = root.xpath(p, namespaces=ns)
            if node:
                v = node[0].text if hasattr(node[0], "text") else (str(node[0]) if node else None)
                if v:
                    return v.strip()
        return None

    ein = xp([
        "//irs:ReturnHeader/irs:Filer/irs:EIN",
        "//ReturnHeader/Filer/EIN",
    ])
    tax_period = xp([
        "//irs:ReturnHeader/irs:TaxPeriodEndDt",
        "//ReturnHeader/TaxPeriodEndDt",
        "//irs:ReturnHeader/irs:TaxYr",  # fallback
        "//ReturnHeader/TaxYr",
    ])
    rtype = xp([
        "//irs:ReturnHeader/irs:ReturnType",
        "//irs:ReturnHeader/irs:ReturnTypeCd",
        "//ReturnHeader/ReturnType",
        "//ReturnHeader/ReturnTypeCd",
    ])
    name = xp([
        "//irs:ReturnHeader/irs:Filer/irs:BusinessName/irs:BusinessNameLine1Txt",
        "//ReturnHeader/Filer/BusinessName/BusinessNameLine1Txt",
    ])
    addr1 = xp([
        "//irs:ReturnHeader/irs:Filer/irs:USAddress/irs:AddressLine1Txt",
        "//ReturnHeader/Filer/USAddress/AddressLine1Txt",
    ])
    city = xp([
        "//irs:ReturnHeader/irs:Filer/irs:USAddress/irs:CityNm",
        "//ReturnHeader/Filer/USAddress/CityNm",
    ])
    state = xp([
        "//irs:ReturnHeader/irs:Filer/irs:USAddress/irs:StateAbbreviationCd",
        "//ReturnHeader/Filer/USAddress/StateAbbreviationCd",
    ])
    zipcode = xp([
        "//irs:ReturnHeader/irs:Filer/irs:USAddress/irs:ZIPCd",
        "//ReturnHeader/Filer/USAddress/ZIPCd",
    ])

    if not ein or not tax_period or not rtype:
        return None

    # Normalize: 10-digit EINs sometimes present with dash
    ein = ein.replace("-", "").strip()
    rtype = rtype.strip().upper()

    # Tax period: allow YYYYMMDD; we keep YYYYMM for now
    tp = "".join(ch for ch in tax_period if ch.isdigit())
    if len(tp) == 8:
        tp = tp[:6]
    elif len(tp) == 6:
        pass
    else:
        # leave as-is; will be stored verbatim
        tp = tax_period.strip()

    return ParsedHeader(
        ein=ein,
        tax_period=tp,
        return_type=rtype,
        org_legal_name=name,
        address_line1=addr1,
        city=city,
        state=state,
        zip_code=zipcode,
    )
