"""Tests for the database-service command contracts."""

import hashlib

import pytest
from pydantic import ValidationError

from realclimate_contracts import Envelope
from realclimate_contracts.db import (
    ABSENT_ARTICLES_REPLACE,
    REFERENCE_SNAPSHOT_SET,
    AbsentArticlesImportLegacy,
    AbsentArticlesReplace,
    AbsentArticlesState,
    ReferenceSnapshotSet,
    ReferenceSnapshotState,
)
from realclimate_contracts.topics import DB_RESPONSES

DIGEST = hashlib.sha256(b"reference").hexdigest()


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
