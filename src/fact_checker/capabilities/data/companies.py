"""Synthetic metadata for the supported companies."""

from fact_checker.capabilities.companies_catalog import Company

COMPANIES: tuple[Company, ...] = (
    Company(
        company_id="lepestok",
        name="Лепесток",
        industry="Цветочная розница",
        description="Цветочные магазины и доставка букетов в Москве.",
    ),
    Company(
        company_id="furniture",
        name="Арбор",
        industry="Производство мебели",
        description="Мебельная фабрика в Твери, корпусная мебель и изготовление под заказ.",
    ),
    Company(
        company_id="restaurant",
        name="Бистро «Соль»",
        industry="Общественное питание",
        description="Кафе-ресторан в Казани, блюда на месте, навынос и доставка.",
    ),
)

