"""Commands and payloads exchanged with the database service over Kafka.

Services never touch the database themselves. A service sends a command
envelope to ``DB_REQUESTS`` with ``reply_to`` set to ``DB_RESPONSES`` and a
correlation ID; the database service answers on ``DB_RESPONSES`` with a result
envelope carrying the same correlation ID, or with ``error`` set on failure.
The reply envelope's command is generic; its payload is described by the model
named in each command's documentation below.
"""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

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

ArticleCode = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Sha256Digest = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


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
