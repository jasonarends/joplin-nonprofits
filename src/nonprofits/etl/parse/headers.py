from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lxml import etree


@dataclass
class Header990:
    ein: str
    tax_period: str
    tax_period_end: Optional[str]
    return_type: str
    filer_name: Optional[str]
    filer_name_line2: Optional[str]
    address_line1: Optional[str]
    address_line2: Optional[str]
    city: Optional[str]
    state: Optional[str]
    postal_code: Optional[str]
    phone: Optional[str]
    website: Optional[str]
    return_timestamp: Optional[str]
    submission_id: Optional[str]
    object_id: Optional[str]


def _normalize_tax_period(tax_period_end: Optional[str]) -> Optional[str]:
    if not tax_period_end:
        return None
    s = "".join(ch for ch in tax_period_end if ch.isdigit())
    if len(s) >= 6:
        return f"{s[:4]}{s[4:6]}"
    return None


def _strip(text: Optional[str]) -> Optional[str]:
    return text.strip() if text and text.strip() else None


def parse_header(xml_bytes: bytes) -> Optional[Header990]:
    try:
        root = etree.fromstring(xml_bytes)
    except Exception:
        return None

    ns = root.nsmap.copy()
    if None in ns:
        ns["irs"] = ns.pop(None)

    def xp(path: str) -> Optional[str]:
        nodes = root.xpath(path, namespaces=ns)
        if not nodes:
            return None
        node = nodes[0]
        if isinstance(node, etree._Element):
            return _strip(node.text)
        return _strip(str(node))

    ein = xp("//irs:ReturnHeader/irs:Filer/irs:EIN") or xp("//ReturnHeader/Filer/EIN")
    if not ein:
        return None
    ein = ein.replace("-", "").strip()

    tax_period_end = xp("//irs:ReturnHeader/irs:TaxPeriodEndDt") or xp("//ReturnHeader/TaxPeriodEndDt")
    tax_period = _normalize_tax_period(tax_period_end)
    if not tax_period:
        # fallback to TaxYr
        tax_year = xp("//irs:ReturnHeader/irs:TaxYr") or xp("//ReturnHeader/TaxYr")
        if tax_year and tax_year.isdigit():
            tax_period = f"{tax_year}12"
        else:
            return None

    return_type = xp("//irs:ReturnHeader/irs:ReturnTypeCd") or xp("//irs:ReturnHeader/irs:ReturnType") \
        or xp("//ReturnHeader/ReturnTypeCd") or xp("//ReturnHeader/ReturnType")
    if not return_type:
        return None
    return_type = return_type.strip().upper()

    filer_name = xp("//irs:ReturnHeader/irs:Filer/irs:BusinessName/irs:BusinessNameLine1Txt") \
        or xp("//ReturnHeader/Filer/BusinessName/BusinessNameLine1Txt")
    filer_name_line2 = xp("//irs:ReturnHeader/irs:Filer/irs:BusinessName/irs:BusinessNameLine2Txt") \
        or xp("//ReturnHeader/Filer/BusinessName/BusinessNameLine2Txt")

    address_line1 = xp("//irs:ReturnHeader/irs:Filer/irs:USAddress/irs:AddressLine1Txt") \
        or xp("//ReturnHeader/Filer/USAddress/AddressLine1Txt")
    address_line2 = xp("//irs:ReturnHeader/irs:Filer/irs:USAddress/irs:AddressLine2Txt") \
        or xp("//ReturnHeader/Filer/USAddress/AddressLine2Txt")
    city = xp("//irs:ReturnHeader/irs:Filer/irs:USAddress/irs:CityNm") \
        or xp("//ReturnHeader/Filer/USAddress/CityNm")
    state = xp("//irs:ReturnHeader/irs:Filer/irs:USAddress/irs:StateAbbreviationCd") \
        or xp("//ReturnHeader/Filer/USAddress/StateAbbreviationCd")
    postal_code = xp("//irs:ReturnHeader/irs:Filer/irs:USAddress/irs:ZIPCd") \
        or xp("//ReturnHeader/Filer/USAddress/ZIPCd")

    if postal_code:
        postal_code = postal_code.strip()

    phone = xp("//irs:ReturnHeader/irs:Filer/irs:PhoneNum") or xp("//ReturnHeader/Filer/PhoneNum")
    website = xp("//irs:ReturnHeader/irs:Filer/irs:WebsiteAddressTxt") or xp("//ReturnHeader/Filer/WebsiteAddressTxt")
    return_timestamp = xp("//irs:ReturnHeader/irs:ReturnTs") or xp("//ReturnHeader/ReturnTs")
    submission_id = xp("//irs:ReturnHeader/irs:SubmissionId") or xp("//ReturnHeader/SubmissionId")
    object_id = xp("//irs:ReturnHeader/irs:ObjectId") or xp("//ReturnHeader/ObjectId")

    return Header990(
        ein=ein,
        tax_period=tax_period,
        tax_period_end=tax_period_end,
        return_type=return_type,
        filer_name=filer_name,
        filer_name_line2=filer_name_line2,
        address_line1=address_line1,
        address_line2=address_line2,
        city=city,
        state=state,
        postal_code=postal_code,
        phone=phone,
        website=website,
        return_timestamp=return_timestamp,
        submission_id=submission_id,
        object_id=object_id,
    )
