"""Tests for the database-service command contracts."""

import hashlib
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from realclimate_contracts import Envelope
from realclimate_contracts.db import (
    ABSENT_ARTICLES_REPLACE,
    CATALOG_INGEST,
    MAX_PRODUCTS_PER_CHUNK,
    REFERENCE_SNAPSHOT_SET,
    AbsentArticlesImportLegacy,
    AbsentArticlesReplace,
    AbsentArticlesState,
    CatalogChunk,
    CatalogProduct,
    ReferenceSnapshotSet,
    ReferenceSnapshotState,
)
from realclimate_contracts.topics import DB_RESPONSES

DIGEST = hashlib.sha256(b"reference").hexdigest()
NOW = datetime(2026, 12, 3, 9, 30, tzinfo=timezone.utc)


def make_chunk(**overrides):
    values = {
        "run_id": "run-1",
        "observed_at": NOW,
        "chunk_index": 0,
        "chunk_count": 1,
        "products": [CatalogProduct(article="NC-1", price=Decimal("10.50"))],
    }
    values.update(overrides)
    return CatalogChunk(**values)


def test_articles_are_stripped_deduplicated_and_sorted():
    payload = AbsentArticlesReplace(articles=[" NC-2 ", "NC-1", "NC-2"])

    assert payload.articles == ["NC-1", "NC-2"]


def test_articles_default_to_an_empty_list():
    assert AbsentArticlesReplace().articles == []
    assert AbsentArticlesImportLegacy().articles == []


@pytest.mark.parametrize("bad", ["", "   "])
def test_blank_article_codes_are_rejected(bad):
    with pytest.raises(ValidationError):
        AbsentArticlesReplace(articles=[bad])


def test_unknown_fields_are_rejected():
    with pytest.raises(ValidationError):
        AbsentArticlesReplace(articles=[], unexpected=True)


def test_payloads_are_immutable():
    payload = AbsentArticlesReplace(articles=["NC-1"])

    with pytest.raises(ValidationError):
        payload.articles = []


def test_state_requires_the_legacy_import_flag():
    with pytest.raises(ValidationError):
        AbsentArticlesState(articles=["NC-1"])

    state = AbsentArticlesState(articles=["NC-1"], legacy_import_done=True)
    assert state.legacy_import_done is True


def test_payload_survives_an_envelope_round_trip():
    request = Envelope.create(
        ABSENT_ARTICLES_REPLACE,
        AbsentArticlesReplace(articles=["NC-2", "NC-1"]).model_dump(mode="json"),
        correlation_id="corr-1",
        reply_to=DB_RESPONSES,
    )

    received = Envelope.decode(request.encode())
    parsed = AbsentArticlesReplace.model_validate(received.payload)

    assert parsed.articles == ["NC-1", "NC-2"]
    assert received.reply_to == DB_RESPONSES


def test_a_real_sha256_digest_is_accepted():
    assert ReferenceSnapshotSet(sha256=DIGEST).sha256 == DIGEST
    assert ReferenceSnapshotState(sha256=DIGEST).sha256 == DIGEST


def test_the_snapshot_state_may_have_no_digest_yet():
    assert ReferenceSnapshotState().sha256 is None
    assert ReferenceSnapshotState.model_validate({"sha256": None}).sha256 is None


@pytest.mark.parametrize(
    "bad", ["", "abc", DIGEST.upper(), DIGEST + "0", DIGEST[:-1] + "g"]
)
def test_malformed_digests_are_rejected(bad):
    with pytest.raises(ValidationError):
        ReferenceSnapshotSet(sha256=bad)
    with pytest.raises(ValidationError):
        ReferenceSnapshotState(sha256=bad)


def test_setting_a_snapshot_requires_a_digest():
    with pytest.raises(ValidationError):
        ReferenceSnapshotSet()


def test_snapshot_payloads_reject_unknown_fields():
    with pytest.raises(ValidationError):
        ReferenceSnapshotSet(sha256=DIGEST, unexpected=1)


def test_snapshot_payload_survives_an_envelope_round_trip():
    request = Envelope.create(
        REFERENCE_SNAPSHOT_SET,
        ReferenceSnapshotSet(sha256=DIGEST).model_dump(mode="json"),
        correlation_id="corr-2",
        reply_to=DB_RESPONSES,
    )

    received = Envelope.decode(request.encode())

    assert ReferenceSnapshotSet.model_validate(received.payload).sha256 == DIGEST


def test_a_product_needs_only_an_article():
    product = CatalogProduct(article=" NC-7 ")

    assert product.article == "NC-7"
    assert (product.name, product.brand, product.category) == ("", "", "")
    assert product.price is None
    assert product.amount is None
    assert product.hidden is False


@pytest.mark.parametrize("field", ["price", "amount"])
def test_negative_prices_and_amounts_are_rejected(field):
    with pytest.raises(ValidationError):
        CatalogProduct(article="NC-1", **{field: Decimal("-1")})


def test_prices_have_at_most_two_decimals_and_amounts_three():
    with pytest.raises(ValidationError):
        CatalogProduct(article="NC-1", price=Decimal("1.005"))
    with pytest.raises(ValidationError):
        CatalogProduct(article="NC-1", amount=Decimal("1.0005"))

    product = CatalogProduct(
        article="NC-1", price=Decimal("1.5"), amount=Decimal("2.125")
    )
    assert product.price == Decimal("1.5")
    assert product.amount == Decimal("2.125")


def test_a_chunk_requires_a_timezone_aware_timestamp():
    with pytest.raises(ValidationError):
        make_chunk(observed_at=datetime(2026, 12, 3, 9, 30))


def test_a_chunk_requires_a_run_id():
    with pytest.raises(ValidationError):
        make_chunk(run_id="")


@pytest.mark.parametrize(
    ("index", "count"), [(1, 1), (2, 2), (-1, 3), (0, 0)]
)
def test_the_chunk_position_must_be_inside_the_snapshot(index, count):
    with pytest.raises(ValidationError):
        make_chunk(chunk_index=index, chunk_count=count)


def test_a_chunk_is_limited_in_size():
    products = [
        CatalogProduct(article=f"NC-{number}")
        for number in range(MAX_PRODUCTS_PER_CHUNK + 1)
    ]

    with pytest.raises(ValidationError):
        make_chunk(products=products)


def test_a_chunk_may_be_empty():
    assert make_chunk(products=[]).products == []


def test_a_chunk_survives_an_envelope_round_trip_with_exact_decimals():
    chunk = make_chunk(
        products=[
            CatalogProduct(
                article="NC-1",
                name="Кондиционер",
                brand="Electrolux",
                category="Каталог,Сплит",
                price=Decimal("1299.90"),
                amount=Decimal("4.000"),
                hidden=True,
            )
        ]
    )
    request = Envelope.create(
        CATALOG_INGEST,
        chunk.model_dump(mode="json"),
        correlation_id="corr-3",
        reply_to=DB_RESPONSES,
    )

    received = Envelope.decode(request.encode())
    parsed = CatalogChunk.model_validate(received.payload)

    assert parsed == chunk
    assert parsed.products[0].price == Decimal("1299.90")
    assert parsed.observed_at == NOW
