"""Unit tests for stable company IDs and the Planner-facing catalog."""

import pytest
from pydantic import ValidationError

from fact_checker.capabilities.financial_data.models import Period

from fact_checker.capabilities.bootstrap import create_app
from fact_checker.capabilities.companies_catalog import (
    Company,
    CompanyCatalog,
)


def test_catalog_list_and_lookup():
    catalog = create_app().companies
    assert [company.company_id for company in catalog.list_companies()] == [
        "lepestok", "furniture", "restaurant"
    ]
    assert catalog.get("lepestok").name == "Лепесток"
    assert catalog.get("furniture").name == "Арбор"
    assert catalog.get("restaurant").name == "Бистро «Соль»"
    assert catalog.get("furniture").industry == "Производство мебели"


def test_catalog_prompt_lists_stable_ids_and_industries():
    prompt = create_app().companies.format_for_planner()
    assert "company_id: furniture" in prompt
    assert "name: Арбор" in prompt
    assert "industry: Производство мебели" in prompt
    assert "company_id: restaurant" in prompt
    assert "Бистро «Соль»" in prompt


def test_catalog_rejects_invalid_ids_and_duplicates():
    with pytest.raises(KeyError):
        create_app().companies.get("modul")
    with pytest.raises(ValidationError):
        Company(company_id="terrasa", name="X", industry="Y", description="Z")
    company = create_app().companies.get("lepestok")
    with pytest.raises(ValueError, match="Duplicate company_id"):
        CompanyCatalog([company, company])


def test_centralized_data_has_same_three_company_ids():
    from fact_checker.capabilities.data.companies import COMPANIES
    from fact_checker.capabilities.data.company_knowledge import COMPANY_FACTS_BY_COMPANY
    from fact_checker.capabilities.data.financial_data import FINANCIAL_DATA_BY_COMPANY

    ids = {company.company_id for company in COMPANIES}
    assert ids == set(COMPANY_FACTS_BY_COMPANY) == set(FINANCIAL_DATA_BY_COMPANY)
    assert ids == {"lepestok", "furniture", "restaurant"}
    for company_id in ids:
        assert set(COMPANY_FACTS_BY_COMPANY[company_id]) == {
            "overview", "leadership", "products"
        }
        for metric in ("revenue", "expenses"):
            assert set(FINANCIAL_DATA_BY_COMPANY[company_id][metric].months) == set(
                range(1, 13)
            )


def test_bootstrap_creates_catalog_and_shared_capabilities():
    app = create_app()
    assert app.companies.get("furniture").name == "Арбор"
    assert app.company_knowledge.get_info(
        "leadership", company_id="restaurant"
    ).company_id == "restaurant"
    assert app.financial_data.get_data(
        "revenue", Period(3), company_id="furniture"
    ).company_id == "furniture"
