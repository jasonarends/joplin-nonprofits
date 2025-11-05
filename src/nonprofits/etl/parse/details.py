from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Iterable, List, Optional

from lxml import etree

from nonprofits.etl.parse.headers import Header990


@dataclass
class Officer:
    name: str
    title: Optional[str]
    role: Optional[str]
    is_officer: Optional[bool]
    is_director: Optional[bool]
    is_key_employee: Optional[bool]
    is_highest_compensated: Optional[bool]
    is_current: Optional[bool]
    hours_per_week: Optional[float]
    hours_related: Optional[float]
    compensation_org: Optional[float]
    compensation_related: Optional[float]
    other_compensation: Optional[float]


@dataclass
class ProgramService:
    description: str
    code: Optional[str]
    expense: Optional[float]
    revenue: Optional[float]
    grants: Optional[float]


@dataclass
class FilingDetails:
    header: Header990
    mission_statement: Optional[str]
    primary_exempt_purpose: Optional[str]
    ntee_code: Optional[str]
    activity_codes: List[str]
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

    program_services: List[ProgramService]
    officers: List[Officer]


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


def _collect_texts(root: etree._Element, tag: str) -> List[str]:
    values: List[str] = []
    for node in root.findall(f".//{{*}}{tag}"):
        txt = _clean_text(node.text)
        if txt:
            values.append(txt)
    return values


def _collect_program_services(root: etree._Element) -> List[ProgramService]:
    results: List[ProgramService] = []
    for node in root.findall(".//{*}ProgramServiceAccomplishment"):
        description = _clean_text(_first_text(node, [
            "ProgramServiceAccomplishmentDesc",
            "Description",
            "ProgramServiceActivityDesc",
            "ProgramServiceAccomplishmentTxt",
        ]))
        if not description:
            continue
        program = ProgramService(
            description=description,
            code=_clean_text(_first_text(node, ["ProgramServiceActivityCodeTxt"])),
            expense=_to_float(_first_text(node, ["ProgramServiceExpensesAmt", "ProgramServiceExpenseAmt"])),
            revenue=_to_float(_first_text(node, ["RevenueGeneratedAmt"])),
            grants=_to_float(_first_text(node, ["GrantsAndAllocationsAmt"])),
        )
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


def _collect_officers(root: etree._Element) -> List[Officer]:
    officers: List[Officer] = []
    tag_candidates = [
        "OfficerDirectorTrusteeKeyEmployeeGrp",
        "OfficerDirectorTrusteeKeyEmployee",
        "OfficerDirectorTrusteeGrp",
        "OfficerDirTrstKeyEmplGrp",
        "Form990PartVIISectionAGrp",
        "Form990PartVIISectionAOffcrGrp",
        "Form990PartVIISectionAOffcrTrusteeGrp",
        "Form990PartVIISectionAOffcrDirGrp",
        "Form990PartVIISectionAKeyEmplGrp",
    ]
    seen_nodes: set[int] = set()
    nodes: List[etree._Element] = []
    for tag in tag_candidates:
        for node in root.findall(f".//{{*}}{tag}"):
            if id(node) in seen_nodes:
                continue
            seen_nodes.add(id(node))
            nodes.append(node)

    for node in nodes:
        name = _clean_text(_first_text(node, [
            "PersonNm",
            "IndividualTrusteeOrDirectorNm",
            "BusinessNameLine1Txt",
            "NameOfPerson",
        ]))
        if not name:
            continue
        officer = Officer(
            name=name,
            title=_clean_text(_first_text(node, ["TitleTxt", "PersonTitleTxt"])),
            role=_clean_text(_first_text(node, ["OfficerTitleTxt", "PositionOfPersonTxt"])),
            is_officer=_bool_from_text(_first_text(node, ["OfficerInd"])),
            is_director=_bool_from_text(_first_text(node, ["IndividualTrusteeOrDirectorInd", "DirectorInd"])),
            is_key_employee=_bool_from_text(_first_text(node, ["KeyEmployeeInd", "KeyEmployeeFlg"])),
            is_highest_compensated=_bool_from_text(_first_text(node, ["HighestCompensatedEmployeeInd"])),
            is_current=_bool_from_text(_first_text(node, ["CurrentOfficerInd", "CurrentKeyEmployeeInd"])),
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
                "CompensationAmt",
            ])),
            compensation_related=_to_float(_first_text(node, [
                "ReportableCompFromRltdOrgAmt",
                "CompensationFromRelatedOrganizationsAmt",
            ])),
            other_compensation=_to_float(_first_text(node, ["OtherCompensationAmt"])),
        )
        officers.append(officer)
    return officers


def parse_details(xml_bytes: bytes, header: Header990) -> Optional[FilingDetails]:
    try:
        root = etree.fromstring(xml_bytes)
    except Exception:
        return None

    mission_statement = _clean_text(_first_text(root, [
        "MissionDesc",
        "MissionStatementTxt",
        "MissionStatement",
        "MissionStatementDesc",
    ]))
    primary_exempt_purpose = _clean_text(_first_text(root, ["PrimaryExemptPurposeTxt"]))
    ntee_code = _clean_text(_first_text(root, [
        "NTEECodeTxt",
        "NationalTaxonomyOfExemptEntitiesCd",
    ]))
    activity_codes = _collect_texts(root, "ActivityCd")
    foundation_status = _clean_text(_first_text(root, [
        "FoundationStatusTxt",
        "TypeOfOrganizationDesc",
    ]))
    subsection_code = _clean_text(_first_text(root, [
        "Organization501cTypeTxt",
        "TypeOfOrganizationCd",
    ]))
    organization_type = _clean_text(_first_text(root, [
        "TypeOfOrganization",
        "TypeOfOrganizationTxt",
    ]))
    group_exemption_number = _clean_text(_first_text(root, ["GroupExemptionNum"]))
    accounting_method = _clean_text(_first_text(root, ["AccountingMethodCd", "AccountingMethodDesc"]))
    fiscal_year_end = _clean_text(_first_text(root, ["TaxPeriodEndDt", "TaxPeriodEndDate"]))
    phone = header.phone or _clean_text(_first_text(root, ["TelephoneNum", "PhoneNum"]))
    website = header.website or _clean_text(_first_text(root, ["WebsiteAddressTxt"]))

    contributions_grants = _to_float(_first_text(root, [
        "ContributionsGiftsGrantsAmt",
        "ContributionsGiftsGrantsRevenueAmt",
        "ContributionsAndGrantsAmt",
    ]))
    program_service_revenue = _to_float(_first_text(root, ["ProgramServiceRevenueAmt"]))
    membership_dues = _to_float(_first_text(root, ["MembershipDuesAssessmentsAmt"]))
    investment_income = _to_float(_first_text(root, [
        "InvestmentIncomeAmt",
        "InvestmentIncomeOrDividendsAmt",
    ]))
    other_revenue = _to_float(_first_text(root, [
        "OtherRevenueAmt",
        "OtherRevenueCurrentYearAmt",
    ]))
    total_revenue = _to_float(_first_text(root, [
        "TotalRevenueCurrentYear",
        "TotalRevenueCurrentYearAmt",
        "TotalRevenueAmt",
        "TotRevEndOfYearAmt",
    ]))
    total_expenses = _to_float(_first_text(root, [
        "TotalExpensesCurrentYear",
        "TotalExpensesCurrentYearAmt",
        "TotalExpensesAmt",
        "TotExpnssEndOfYearAmt",
    ]))
    net_assets_boy = _to_float(_first_text(root, [
        "NetAssetsOrFundBalancesBOYAmt",
        "NetAssetsFundBalancesBOYAmt",
    ]))
    net_assets_eoy = _to_float(_first_text(root, [
        "NetAssetsOrFundBalancesEOYAmt",
        "NetAssetsFundBalancesEOYAmt",
    ]))
    total_assets_boy = _to_float(_first_text(root, ["TotalAssetsBOYAmt"]))
    total_assets_eoy = _to_float(_first_text(root, ["TotalAssetsEOYAmt"]))
    total_liabilities_boy = _to_float(_first_text(root, ["TotalLiabilitiesBOYAmt"]))
    total_liabilities_eoy = _to_float(_first_text(root, ["TotalLiabilitiesEOYAmt"]))
    num_employees = _to_int(_first_text(root, ["TotalNumberEmployees", "NumberOfEmployees"]))
    num_volunteers = _to_int(_first_text(root, ["TotalNumberVolunteers", "NumberOfVolunteers"]))

    return FilingDetails(
        header=header,
        mission_statement=mission_statement,
        primary_exempt_purpose=primary_exempt_purpose,
        ntee_code=ntee_code,
        activity_codes=activity_codes,
        foundation_status=foundation_status,
        subsection_code=subsection_code,
        organization_type=organization_type,
        group_exemption_number=group_exemption_number,
        accounting_method=accounting_method,
        fiscal_year_end=fiscal_year_end,
        phone=phone,
        website=website,
        contributions_grants=contributions_grants,
        program_service_revenue=program_service_revenue,
        membership_dues=membership_dues,
        investment_income=investment_income,
        other_revenue=other_revenue,
        total_revenue=total_revenue,
        total_expenses=total_expenses,
        net_assets_boy=net_assets_boy,
        net_assets_eoy=net_assets_eoy,
        total_assets_boy=total_assets_boy,
        total_assets_eoy=total_assets_eoy,
        total_liabilities_boy=total_liabilities_boy,
        total_liabilities_eoy=total_liabilities_eoy,
        num_employees=num_employees,
        num_volunteers=num_volunteers,
        program_services=_collect_program_services(root),
        officers=_collect_officers(root),
    )
