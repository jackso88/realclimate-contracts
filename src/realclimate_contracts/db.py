"""Commands and payloads exchanged with the database service over Kafka.

Services never touch the database themselves. A service sends a command
envelope to ``DB_REQUESTS`` with ``reply_to`` set to ``DB_RESPONSES`` and a
correlation ID; the database service answers on ``DB_RESPONSES`` with a result
envelope carrying the same correlation ID, or with ``error`` set on failure.
The reply envelope's command is generic; its payload is described by the model
named in each command's documentation below.
"""

from decimal import Decimal
from typing import Annotated

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

# Articles hidden because the supplier catalogue no longer lists them.
# ``get`` has an empty payload and is answered with ``AbsentArticlesState``;
# ``replace`` carries ``AbsentArticlesReplace``; ``import_legacy`` carries
# ``AbsentArticlesImportLegacy``. The last two are answered with an empty payload.
ABSENT_ARTICLES_GET = "absent_articles.get"
ABSENT_ARTICLES_REPLACE = "absent_articles.replace"
ABSENT_ARTICLES_IMPORT_LEGACY = "absent_articles.import_legacy"

# Fingerprint of the last reference spreadsheet that went through the whole
# pipeline. ``get`` has an empty payload and is answered with
# ``ReferenceSnapshotState``; ``set`` carries ``ReferenceSnapshotSet`` and is
# answered with an empty payload.
REFERENCE_SNAPSHOT_GET = "reference_snapshot.get"
REFERENCE_SNAPSHOT_SET = "reference_snapshot.set"

# One part of a catalogue snapshot for the analytics history. It carries
# ``CatalogChunk`` and is answered with an empty payload.
CATALOG_INGEST = "catalog.ingest"

ArticleCode = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Sha256Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]
Price = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]
Amount = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=3)]

# Keeps one chunk comfortably below Kafka's default 1 MB message size limit.
MAX_PRODUCTS_PER_CHUNK = 1000


class DbContract(BaseModel):
    """Base class for database-service payloads: immutable and strict."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ArticleSet(DbContract):
    """A set of article codes, normalized to a sorted list without duplicates.

    Args:
        articles: Article codes; whitespace is stripped and duplicates removed.
    """

    articles: list[ArticleCode] = Field(default_factory=list)

    @field_validator("articles")
    @classmethod
    def _sorted_unique(cls, value: list[str]) -> list[str]:
        return sorted(set(value))


class AbsentArticlesReplace(ArticleSet):
    """Payload of ``absent_articles.replace``: the complete tracked set."""


class AbsentArticlesImportLegacy(ArticleSet):
    """Payload of ``absent_articles.import_legacy``: state read from old Kafka."""


class AbsentArticlesState(ArticleSet):
    """Payload of the answer to ``absent_articles.get``.

    Args:
        legacy_import_done: Whether the old Kafka state has already been imported.
    """

    legacy_import_done: bool


class ReferenceSnapshotSet(DbContract):
    """Payload of ``reference_snapshot.set``.

    Args:
        sha256: Lowercase hexadecimal SHA-256 of the reference CSV that the
            whole pipeline has just processed successfully.
    """

    sha256: Sha256Digest


class ReferenceSnapshotState(DbContract):
    """Payload of the answer to ``reference_snapshot.get``.

    Args:
        sha256: Digest of the last fully processed reference CSV, or ``None``
            when no digest has been stored yet.
    """

    sha256: Sha256Digest | None = None


class CatalogProduct(DbContract):
    """The state of one product in a catalogue snapshot.

    Args:
        article: Article code, the product's identity.
        name: Product name as shown in the shop.
        brand: Brand (vendor) name; empty when unknown.
        category: Catalogue folder the product belongs to; empty when unknown.
        price: Retail price, or ``None`` when the shop shows none.
        amount: Stock quantity, or ``None`` when the shop shows none.
        hidden: Whether the product is hidden from the storefront.
    """

    article: ArticleCode
    name: str = ""
    brand: str = ""
    category: str = ""
    price: Price | None = None
    amount: Amount | None = None
    hidden: bool = False


class CatalogChunk(DbContract):
    """Payload of ``catalog.ingest``: one part of a catalogue snapshot.

    A snapshot is split into chunks so that no message gets close to the Kafka
    size limit. Every chunk is processed on its own and idempotently: sending
    the same chunk twice records nothing new.

    Args:
        run_id: Identifier of the pipeline run that produced the snapshot.
        observed_at: When the snapshot was produced.
        chunk_index: Zero-based position of this chunk in the snapshot.
        chunk_count: Total number of chunks in the snapshot.
        products: The products of this chunk.
    """

    run_id: str = Field(min_length=1)
    observed_at: AwareDatetime
    chunk_index: int = Field(ge=0)
    chunk_count: int = Field(ge=1)
    products: list[CatalogProduct] = Field(max_length=MAX_PRODUCTS_PER_CHUNK)

    @model_validator(mode="after")
    def _index_within_count(self) -> "CatalogChunk":
        if self.chunk_index >= self.chunk_count:
            raise ValueError("chunk_index must be smaller than chunk_count")
        return self
