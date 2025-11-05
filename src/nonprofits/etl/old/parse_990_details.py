from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable, Optional

from lxml import etree

from .parse_990_header import ParsedHeader


@dataclass
class OfficerDetail:
    name: str
    title: Optional[str]
    role: Optional[str]
    hours_per_week: Optional[float]
    hours_related: Optional[float]
    compensation_org: Optional[float]
    compensation_related: Optional[float]
    other_compensation: Optional[float]
    is_current: Optional[bool]
    is_key_employee: Optional[bool]
    is_highest_compensated: Optional[bool]
    is_officer: Optional[bool]


@dataclass
class ParsedReturnDetails:
    header: ParsedHeader
    mission_statement: Optional[str]
    primary_exempt_purpose: Optional[str]
    ntee_code: Optional[str]
    activity_codes: list[str]
    foundation_status: Optional[str]
    subsection_code: Optional[str]
    organization_type: Optional[str]
    group_exemption_number: Optional[str]
    accounting_method: Optional[str]
    fiscal_year_end: Optional[str]
    phone: Optional[str]
    website: Optional[str]
    contributions_grants: Optional[float]
    program_service_revenue: Optional[float]
    membership_dues: Optional[float]
    investment_income: Optional[float]
    other_revenue: Optional[float]
    total_revenue: Optional[float]
    total_expenses: Optional[float]
    net_assets_boy: Optional[float]
    net_assets_eoy: Optional[float]
    total_assets_boy: Optional[float]
    total_assets_eoy: Optional[float]
    total_liabilities_boy: Optional[float]
    total_liabilities_eoy: Optional[float]
    num_employees: Optional[int]
    num_volunteers: Optional[int]
    program_services: list[dict[str, Optional[str | float]]]
    officers: list[OfficerDetail]


def _clean_text(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    cleaned = re.sub(r"\s+", " ", value.strip())
    return cleaned or None


def _to_float(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        return float(Decimal(value.replace(",", "").strip()))
    except (InvalidOperation, ValueError, AttributeError):
        return None


def _to_int(value: Optional[str]) -> Optional[int]:
    f = _to_float(value)
    if f is None:
        return None
    try:
        return int(round(f))
    except (ValueError, TypeError):
        return None


def _first_text(root: etree._Element, candidates: Iterable[str]) -> Optional[str]:
    for name in candidates:
        for node in root.findall(f".//{{*}}{name}"):
            txt = _clean_text(node.text)
            if txt:
                return txt
    return None


def _collect_texts(root: etree._Element, tag: str) -> list[str]:
    values: list[str] = []
    for node in root.findall(f".//{{*}}{tag}"):
        txt = _clean_text(node.text)
        if txt:
            values.append(txt)
    return values


def _collect_program_services(root: etree._Element) -> list[dict[str, Optional[str | float]]]:
    results: list[dict[str, Optional[str | float]]] = []
    for node in root.findall(".//{*}ProgramServiceAccomplishment"):
        description = _clean_text(_first_text(node, [
            "ProgramServiceAccomplishmentDesc",
            "Description",
            "ProgramServiceActivityDesc",
            "ProgramServiceAccomplishmentTxt",
        ]))
        if not description:
            continue
        program: dict[str, Optional[str | float]] = {
            "description": description,
            "code": _clean_text(_first_text(node, ["ProgramServiceActivityCodeTxt"])),
            "expense": _to_float(_first_text(node, ["ProgramServiceExpensesAmt", "ProgramServiceExpenseAmt"])),
            "grants": _to_float(_first_text(node, ["GrantsAndAllocationsAmt"])),
            "revenue": _to_float(_first_text(node, ["RevenueGeneratedAmt"])),
        }
        results.append(program)
    return results


def _bool_from_text(value: Optional[str]) -> Optional[bool]:
    if value is None:
        return None
    lowered = value.strip().lower()
    if lowered in {"1", "true", "yes", "y"}:
        return True
    if lowered in {"0", "false", "no", "n"}:
        return False
    return None


def _collect_officers(root: etree._Element) -> list[OfficerDetail]:
    officers: list[OfficerDetail] = []
    tag_candidates = [
        "OfficerDirectorTrusteeKeyEmployee",
        "OfficerDirectorTrusteeKeyEmployeeGrp",
        "OfficerDirectorTrusteeGrp",
        "OfficerDirTrstKeyEmplGrp",
        "Form990PartVIISectionAGrp",
        "Form990PartVIISectionAOffcrGrp",
        "Form990PartVIISectionAOffcrTrusteeGrp",
        "Form990PartVIISectionAOffcrDirGrp",
        "Form990PartVIISectionAKeyEmplGrp",
    ]
    seen_ids: set[int] = set()
    officer_nodes: list[etree._Element] = []
    for tag in tag_candidates:
        for node in root.findall(f".//{{*}}{tag}"):
            if id(node) in seen_ids:
                continue
            seen_ids.add(id(node))
            officer_nodes.append(node)

    for node in officer_nodes:
        name = _clean_text(_first_text(node, [
            "PersonNm",
            "IndividualTrusteeOrDirectorNm",
            "BusinessNameLine1Txt",
            "NameOfPerson",
        ]))
        if not name:
            continue
        title = _clean_text(_first_text(node, ["TitleTxt"]))
        officers.append(OfficerDetail(
            name=name,
            title=title,
            role=_clean_text(_first_text(node, ["OfficerTitleTxt", "PositionOfPersonTxt"])),
            hours_per_week=_to_float(_first_text(node, [
                "AverageHoursPerWeekRt",
                "AverageHrsPerWkDevotedToPosRt",
            ])),
            hours_related=_to_float(_first_text(node, [
                "AverageHoursPerWeekRltdOrgRt",
                "AverageHrsPerWkRltdOrgRt",
            ])),
            compensation_org=_to_float(_first_text(node, [
                "ReportableCompFromOrgAmt",
                "CompensationFromOrganizationAmt",
            ])),
            compensation_related=_to_float(_first_text(node, [
                "ReportableCompFromRltdOrgAmt",
                "CompensationFromRelatedOrganizationsAmt",
            ])),
            other_compensation=_to_float(_first_text(node, ["OtherCompensationAmt"])),
            is_current=_bool_from_text(_first_text(node, [
                "OfficerInd",
                "CurrentOfficerInd",
            ])),
            is_key_employee=_bool_from_text(_first_text(node, [
                "KeyEmployeeInd",
                "KeyEmployeeFlg",
            ])),
            is_highest_compensated=_bool_from_text(_first_text(node, [
                "HighestCompensatedEmployeeInd",
            ])),
            is_officer=_bool_from_text(_first_text(node, [
                "OfficerInd",
            ])),
        ))
    return officers


def parse_return_details(xml_bytes: bytes, header: ParsedHeader) -> Optional[ParsedReturnDetails]:
    """
    Extract organization, financial, and officer detail from a 990-series XML.
    """
    try:
        root = etree.fromstring(xml_bytes)
    except Exception:
        return None

    details = ParsedReturnDetails(
        header=header,
        mission_statement=_clean_text(_first_text(root, [
            "MissionDesc",
            "MissionStatementTxt",
            "MissionStatement",
            "MissionStatementDesc",
        ])),
        primary_exempt_purpose=_clean_text(_first_text(root, [
            "PrimaryExemptPurposeTxt",
        ])),
        ntee_code=_clean_text(_first_text(root, [
            "NTEECodeTxt",
            "NationalTaxonomyOfExemptEntitiesCd",
        ])),
        activity_codes=_collect_texts(root, "ActivityCd"),
        foundation_status=_clean_text(_first_text(root, [
            "FoundationStatusTxt",
            "TypeOfOrganizationDesc",
        ])),
        subsection_code=_clean_text(_first_text(root, [
            "Organization501cTypeTxt",
            "TypeOfOrganizationCd",
        ])),
        organization_type=_clean_text(_first_text(root, [
            "TypeOfOrganization",
            "TypeOfOrganizationTxt",
        ])),
        group_exemption_number=_clean_text(_first_text(root, [
            "GroupExemptionNum",
        ])),
        accounting_method=_clean_text(_first_text(root, [
            "AccountingMethodCd",
            "AccountingMethodDesc",
        ])),
        fiscal_year_end=_clean_text(_first_text(root, [
            "TaxPeriodEndDt",
            "TaxPeriodEndDate",
        ])),
        phone=_clean_text(_first_text(root, [
            "PhoneNum",
            "TelephoneNum",
        ])),
        website=_clean_text(_first_text(root, [
            "WebsiteAddressTxt",
        ])),
        contributions_grants=_to_float(_first_text(root, [
            "ContributionsGiftsGrantsAmt",
            "ContributionsGiftsGrantsRevenueAmt",
            "ContributionsAndGrantsAmt",
        ])),
        program_service_revenue=_to_float(_first_text(root, [
            "ProgramServiceRevenueAmt",
        ])),
        membership_dues=_to_float(_first_text(root, [
            "MembershipDuesAssessmentsAmt",
        ])),
        investment_income=_to_float(_first_text(root, [
            "InvestmentIncomeAmt",
            "InvestmentIncomeOrDividendsAmt",
        ])),
        other_revenue=_to_float(_first_text(root, [
            "OtherRevenueAmt",
            "OtherRevenueCurrentYearAmt",
        ])),
        total_revenue=_to_float(_first_text(root, [
            "TotalRevenueCurrentYear",
            "TotalRevenueCurrentYearAmt",
            "TotalRevenueAmt",
            "TotRevEndOfYearAmt",
        ])),
        total_expenses=_to_float(_first_text(root, [
            "TotalExpensesCurrentYear",
            "TotalExpensesCurrentYearAmt",
            "TotalExpensesAmt",
            "TotExpnssEndOfYearAmt",
        ])),
        net_assets_boy=_to_float(_first_text(root, [
            "NetAssetsOrFundBalancesBOYAmt",
            "NetAssetsFundBalancesBOYAmt",
        ])),
        net_assets_eoy=_to_float(_first_text(root, [
            "NetAssetsOrFundBalancesEOYAmt",
            "NetAssetsFundBalancesEOYAmt",
        ])),
        total_assets_boy=_to_float(_first_text(root, [
            "TotalAssetsBOYAmt",
        ])),
        total_assets_eoy=_to_float(_first_text(root, [
            "TotalAssetsEOYAmt",
        ])),
        total_liabilities_boy=_to_float(_first_text(root, [
            "TotalLiabilitiesBOYAmt",
        ])),
        total_liabilities_eoy=_to_float(_first_text(root, [
            "TotalLiabilitiesEOYAmt",
        ])),
        num_employees=_to_int(_first_text(root, [
            "TotalNumberEmployees",
            "NumberOfEmployees",
        ])),
        num_volunteers=_to_int(_first_text(root, [
            "TotalNumberVolunteers",
            "NumberOfVolunteers",
        ])),
        program_services=_collect_program_services(root),
        officers=_collect_officers(root),
    )

    return details
