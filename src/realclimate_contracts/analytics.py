"""Queries of the analytics dashboard, answered by the database service.

The dashboard never reads the database. It sends one of the commands below to
``DB_REQUESTS`` (with ``reply_to`` set to ``DB_RESPONSES``) and receives an
aggregated, size-limited answer, so even a long history fits comfortably into a
Kafka message. Every command carries the payload model named next to it and is
answered with the model named after the arrow.

Sales are an estimate: the shop publishes stock, not orders, so units sold are
the drops in stock between two snapshots (a rise counts as a delivery and is
not a sale) and revenue is those units at the price of the moment.
"""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints, model_validator

from realclimate_contracts.db import Amount, ArticleCode, DbContract, Price

# ``analytics.filters``: no payload -> ``FilterOptions``.
ANALYTICS_FILTERS = "analytics.filters"
# ``analytics.products``: ``ProductsQuery`` -> ``ProductsPage``.
ANALYTICS_PRODUCTS = "analytics.products"
# ``analytics.sales_series``: ``AnalyticsFilter`` -> ``SalesSeries``.
ANALYTICS_SALES_SERIES = "analytics.sales_series"
# ``analytics.price_series``: ``AnalyticsFilter`` -> ``PriceSeries``.
ANALYTICS_PRICE_SERIES = "analytics.price_series"
# ``analytics.price_vs_sales``: ``ScatterQuery`` -> ``PriceSalesScatter``.
ANALYTICS_PRICE_VS_SALES = "analytics.price_vs_sales"
# ``analytics.seasonality``: ``SeasonalityQuery`` -> ``Seasonality``.
ANALYTICS_SEASONALITY = "analytics.seasonality"

Granularity = Literal["day", "week", "month"]
SeasonKind = Literal["month", "weekday"]
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]
Quantity = Annotated[Decimal, Field(ge=0)]
Money = Annotated[Decimal, Field(ge=0)]

MAX_PRODUCTS_PER_PAGE = 100
MAX_SCATTER_POINTS = 500
MAX_SELECTED_VALUES = 200


class AnalyticsFilter(DbContract):
    """The slice of the history a chart is drawn from.

    Every field narrows the slice; an empty one does not restrict anything.

    Args:
        date_from: First day to include.
        date_to: Last day to include.
        articles: Only these products.
        brands: Only products of these brands.
        categories: Only products of these catalogue folders.
        price_min: Only states priced at or above this value.
        price_max: Only states priced at or below this value.
        in_stock_only: Only states in which the product was in stock.
        include_hidden: Also include states in which the product was hidden.
        granularity: Size of the periods that points are grouped into.
    """

    date_from: date | None = None
    date_to: date | None = None
    articles: list[ArticleCode] = Field(
        default_factory=list, max_length=MAX_SELECTED_VALUES
    )
    brands: list[Label] = Field(default_factory=list, max_length=MAX_SELECTED_VALUES)
    categories: list[Label] = Field(
        default_factory=list, max_length=MAX_SELECTED_VALUES
    )
    price_min: Price | None = None
    price_max: Price | None = None
    in_stock_only: bool = False
    include_hidden: bool = False
    granularity: Granularity = "day"

    @model_validator(mode="after")
    def _ranges_are_ordered(self) -> "AnalyticsFilter":
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("date_from must not be after date_to")
        if (
            self.price_min is not None
            and self.price_max is not None
            and self.price_min > self.price_max
        ):
            raise ValueError("price_min must not be above price_max")
        return self


class FilterOptions(DbContract):
    """What the dashboard may offer in its filters.

    Args:
        brands: Every known brand, alphabetically.
        categories: Every known catalogue folder, alphabetically.
        products_count: Number of products with a history.
        first_observed: Time of the earliest recorded state, if any.
        last_observed: Time of the latest recorded state, if any.
        price_min: Lowest price ever recorded, if any.
        price_max: Highest price ever recorded, if any.
    """

    brands: list[str] = Field(default_factory=list)
    categories: list[str] = Field(default_factory=list)
    products_count: int = Field(default=0, ge=0)
    first_observed: AwareDatetime | None = None
    last_observed: AwareDatetime | None = None
    price_min: Money | None = None
    price_max: Money | None = None


class ProductsQuery(DbContract):
    """One page of the product list.

    Args:
        search: Text that the article or the name must contain.
        brand: Only this brand; empty means any.
        category: Only this catalogue folder; empty means any.
        page: One-based page number.
        page_size: Products per page.
    """

    search: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""
    brand: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    category: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=200)
    ] = ""
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=MAX_PRODUCTS_PER_PAGE)


class ProductSummary(DbContract):
    """A product and its latest known state.

    Args:
        article: Article code.
        name: Product name.
        brand: Brand name.
        category: Catalogue folder.
        price: Latest price, if any.
        amount: Latest stock quantity, if any.
        hidden: Whether the product is hidden from the storefront.
        last_seen_at: When the product was last present in a snapshot.
    """

    article: ArticleCode
    name: str = ""
    brand: str = ""
    category: str = ""
    price: Price | None = None
    amount: Amount | None = None
    hidden: bool = False
    last_seen_at: AwareDatetime


class ProductsPage(DbContract):
    """Answer to ``analytics.products``.

    Args:
        items: The products of the requested page.
        total: Number of products that match the query on all pages.
        page: The page that was returned.
        page_size: The page size that was applied.
    """

    items: list[ProductSummary] = Field(max_length=MAX_PRODUCTS_PER_PAGE)
    total: int = Field(ge=0)
    page: int = Field(ge=1)
    page_size: int = Field(ge=1, le=MAX_PRODUCTS_PER_PAGE)


class SalesPoint(DbContract):
    """Estimated sales of one period.

    Args:
        period: First day of the day, week or month.
        units_sold: Estimated units sold in the period.
        revenue: Estimated revenue of those units.
        events: Number of recorded changes that the figures come from.
    """

    period: date
    units_sold: Quantity
    revenue: Money
    events: int = Field(ge=0)


class SalesSeries(DbContract):
    """Answer to ``analytics.sales_series``.

    Args:
        points: One point per period that had sales, in time order.
        total_units: Units sold over the whole slice.
        total_revenue: Revenue over the whole slice.
    """

    points: list[SalesPoint] = Field(default_factory=list)
    total_units: Quantity = Decimal(0)
    total_revenue: Money = Decimal(0)


class PricePoint(DbContract):
    """The price of one period.

    Args:
        period: First day of the day, week or month.
        avg_price: Average of the prices recorded in the period.
        min_price: Lowest recorded price.
        max_price: Highest recorded price.
        changes: Number of recorded states the figures come from.
    """

    period: date
    avg_price: Money
    min_price: Money
    max_price: Money
    changes: int = Field(ge=0)


class PriceSeries(DbContract):
    """Answer to ``analytics.price_series``.

    Args:
        points: One point per period that has a price, in time order.
    """

    points: list[PricePoint] = Field(default_factory=list)


class ScatterQuery(DbContract):
    """Query for the price against sales chart.

    Args:
        filter: The slice of the history to use.
        limit: Largest number of products to return; the best sellers win.
    """

    filter: AnalyticsFilter = Field(default_factory=AnalyticsFilter)
    limit: int = Field(default=300, ge=1, le=MAX_SCATTER_POINTS)


class ScatterPoint(DbContract):
    """One product on the price against sales chart.

    Args:
        article: Article code.
        name: Product name.
        avg_price: Average price of the product in the slice.
        units_sold: Estimated units sold in the slice.
    """

    article: ArticleCode
    name: str = ""
    avg_price: Money
    units_sold: Quantity


class PriceSalesScatter(DbContract):
    """Answer to ``analytics.price_vs_sales``.

    Args:
        points: The products, best sellers first.
        correlation: Pearson correlation between price and units sold over the
            points, or ``None`` when it cannot be computed (fewer than three
            points, or no variation in one of the two series).
    """

    points: list[ScatterPoint] = Field(
        default_factory=list, max_length=MAX_SCATTER_POINTS
    )
    correlation: float | None = Field(default=None, ge=-1, le=1)


class SeasonalityQuery(DbContract):
    """Query for the seasonality chart.

    Args:
        filter: The slice of the history to use.
        kind: Whether to group by calendar month or by day of the week.
    """

    filter: AnalyticsFilter = Field(default_factory=AnalyticsFilter)
    kind: SeasonKind = "month"


class SeasonBucket(DbContract):
    """Sales of one month of the year or one day of the week.

    Args:
        key: Month number (1 to 12) or weekday (0 for Monday to 6 for Sunday).
        units_sold: Estimated units sold in all periods of this kind.
        avg_price: Average recorded price in those periods, if any.
        events: Number of recorded changes that the figures come from.
    """

    key: int = Field(ge=0, le=12)
    units_sold: Quantity
    avg_price: Money | None = None
    events: int = Field(ge=0)


class Seasonality(DbContract):
    """Answer to ``analytics.seasonality``.

    Args:
        kind: The grouping that was applied.
        buckets: One bucket per month or weekday that has data, in key order.
    """

    kind: SeasonKind
    buckets: list[SeasonBucket] = Field(default_factory=list)
