"""Tests for the analytics dashboard query contracts."""

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from realclimate_contracts import Envelope
from realclimate_contracts.analytics import (
    ANALYTICS_SALES_SERIES,
    MAX_PRODUCTS_PER_PAGE,
    MAX_SCATTER_POINTS,
    AnalyticsFilter,
    FilterOptions,
    PricePoint,
    PriceSalesScatter,
    PriceSeries,
    ProductsPage,
    ProductsQuery,
    ProductSummary,
    SalesPoint,
    SalesSeries,
    ScatterPoint,
    ScatterQuery,
    Seasonality,
    SeasonalityQuery,
    SeasonBucket,
)
from realclimate_contracts.topics import DB_RESPONSES

NOW = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)


def test_an_empty_filter_restricts_nothing():
    selection = AnalyticsFilter()

    assert selection.date_from is None
    assert selection.date_to is None
    assert (selection.articles, selection.brands, selection.categories) == ([], [], [])
    assert selection.in_stock_only is False
    assert selection.include_hidden is False
    assert selection.granularity == "day"


def test_a_filter_accepts_every_option():
    selection = AnalyticsFilter(
        date_from=date(2026, 1, 1),
        date_to=date(2026, 12, 31),
        articles=[" NC-1 "],
        brands=["Electrolux"],
        categories=["Сплиты"],
        price_min=Decimal("10.00"),
        price_max=Decimal("99.99"),
        in_stock_only=True,
        include_hidden=True,
        granularity="month",
    )

    assert selection.articles == ["NC-1"]
    assert selection.granularity == "month"


def test_the_date_range_must_be_ordered():
    with pytest.raises(ValidationError, match="date_from"):
        AnalyticsFilter(date_from=date(2026, 2, 1), date_to=date(2026, 1, 1))

    one_day = AnalyticsFilter(date_from=date(2026, 2, 1), date_to=date(2026, 2, 1))
    assert one_day.date_from == one_day.date_to


def test_the_price_range_must_be_ordered():
    with pytest.raises(ValidationError, match="price_min"):
        AnalyticsFilter(price_min=Decimal("5"), price_max=Decimal("4"))


@pytest.mark.parametrize("granularity", ["hour", "year", ""])
def test_unknown_granularities_are_rejected(granularity):
    with pytest.raises(ValidationError):
        AnalyticsFilter(granularity=granularity)


def test_blank_selections_and_oversized_lists_are_rejected():
    with pytest.raises(ValidationError):
        AnalyticsFilter(brands=["  "])
    with pytest.raises(ValidationError):
        AnalyticsFilter(articles=[f"NC-{number}" for number in range(201)])


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        AnalyticsFilter(unexpected=True)


def test_the_product_query_has_sensible_defaults_and_limits():
    query = ProductsQuery()
    bad_queries = [
        {"page": 0},
        {"page_size": 0},
        {"page_size": MAX_PRODUCTS_PER_PAGE + 1},
    ]

    assert (query.page, query.page_size, query.search) == (1, 50, "")
    for bad in bad_queries:
        with pytest.raises(ValidationError):
            ProductsQuery(**bad)


def test_a_page_of_products_is_limited_in_size():
    summary = ProductSummary(article="NC-1", last_seen_at=NOW)

    page = ProductsPage(items=[summary], total=1, page=1, page_size=50)
    assert page.items[0].article == "NC-1"
    with pytest.raises(ValidationError):
        ProductsPage(
            items=[summary] * (MAX_PRODUCTS_PER_PAGE + 1),
            total=500,
            page=1,
            page_size=MAX_PRODUCTS_PER_PAGE,
        )


def test_a_product_summary_needs_a_timezone_aware_last_seen_time():
    with pytest.raises(ValidationError):
        ProductSummary(article="NC-1", last_seen_at=datetime(2026, 12, 8, 9, 0))


def test_the_filter_options_may_be_empty():
    options = FilterOptions()

    assert options.brands == []
    assert options.products_count == 0
    assert options.first_observed is None


def test_figures_cannot_be_negative():
    value = Decimal("-1")

    with pytest.raises(ValidationError):
        SalesPoint(period=date(2026, 1, 1), units_sold=value, revenue=0, events=0)
    with pytest.raises(ValidationError):
        SalesPoint(period=date(2026, 1, 1), units_sold=0, revenue=value, events=0)
    with pytest.raises(ValidationError):
        PricePoint(
            period=date(2026, 1, 1),
            avg_price=value,
            min_price=0,
            max_price=0,
            changes=0,
        )


def test_an_empty_sales_series_totals_zero():
    series = SalesSeries()

    assert series.points == []
    assert series.total_units == 0
    assert series.total_revenue == 0


def test_the_scatter_query_is_limited():
    assert ScatterQuery().limit == 300
    with pytest.raises(ValidationError):
        ScatterQuery(limit=MAX_SCATTER_POINTS + 1)
    with pytest.raises(ValidationError):
        ScatterQuery(limit=0)


def test_the_correlation_stays_between_minus_one_and_one():
    assert PriceSalesScatter(correlation=None).correlation is None
    assert PriceSalesScatter(correlation=-1).correlation == -1
    with pytest.raises(ValidationError):
        PriceSalesScatter(correlation=1.01)


def test_the_seasonality_query_groups_by_month_by_default():
    assert SeasonalityQuery().kind == "month"
    assert SeasonalityQuery(kind="weekday").kind == "weekday"
    with pytest.raises(ValidationError):
        SeasonalityQuery(kind="year")


def test_a_season_bucket_key_is_a_month_or_a_weekday():
    assert SeasonBucket(key=12, units_sold=1, events=1).key == 12
    assert SeasonBucket(key=0, units_sold=1, events=1).key == 0
    with pytest.raises(ValidationError):
        SeasonBucket(key=13, units_sold=1, events=1)


def test_a_query_and_its_answer_survive_an_envelope_round_trip():
    selection = AnalyticsFilter(
        date_from=date(2026, 1, 1),
        price_min=Decimal("10.50"),
        brands=["Electrolux"],
    )
    request = Envelope.create(
        ANALYTICS_SALES_SERIES,
        selection.model_dump(mode="json"),
        correlation_id="corr-1",
        reply_to=DB_RESPONSES,
    )
    answer = SalesSeries(
        points=[
            SalesPoint(
                period=date(2026, 1, 1),
                units_sold=Decimal("3.000"),
                revenue=Decimal("299.70"),
                events=2,
            )
        ],
        total_units=Decimal("3.000"),
        total_revenue=Decimal("299.70"),
    )
    reply = Envelope.create("response", answer.model_dump(mode="json"))

    received = Envelope.decode(request.encode())
    returned = Envelope.decode(reply.encode())

    assert AnalyticsFilter.model_validate(received.payload) == selection
    assert SalesSeries.model_validate(returned.payload) == answer


def test_the_other_answers_survive_a_json_round_trip():
    for model in (
        PriceSeries(
            points=[
                PricePoint(
                    period=date(2026, 1, 1),
                    avg_price=Decimal("10.50"),
                    min_price=Decimal("10.00"),
                    max_price=Decimal("11.00"),
                    changes=3,
                )
            ]
        ),
        PriceSalesScatter(
            points=[
                ScatterPoint(
                    article="NC-1",
                    name="Split",
                    avg_price=Decimal("100.00"),
                    units_sold=Decimal("4"),
                )
            ],
            correlation=0.5,
        ),
        Seasonality(
            kind="weekday",
            buckets=[
                SeasonBucket(
                    key=2, units_sold=Decimal("7"), avg_price=Decimal("9"), events=5
                )
            ],
        ),
    ):
        assert type(model).model_validate(model.model_dump(mode="json")) == model
