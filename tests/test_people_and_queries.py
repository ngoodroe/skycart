"""Offline tests for the people helpers, saved queries, and setup().

Same idea as test_client.py: we swap out the network calls for fakes that
hand back responses we wrote by hand.
"""

import stat

import pytest

import skycart
from skycart import queries, setup_wizard
from test_client import FakeSkyAPI, make_response


def make_file_response(content: bytes):
    """A fake response for the results-file download."""
    response = make_response(200)
    response._content = content
    return response


@pytest.fixture
def fake_api(monkeypatch):
    """Call fake_api([...responses...]) to make the SKY API answer with those."""
    def install(responses):
        fake = FakeSkyAPI(responses)
        monkeypatch.setattr(skycart.client.requests, "request", fake)
        return fake
    return install


# --- search, relationships, head of household ----------------------------


def test_search_only_includes_non_constituents_when_asked(fake_api):
    fake = fake_api([make_response(200, {"value": []}), make_response(200, {"value": []})])

    skycart.search_constituents("Mary Branno")
    skycart.search_constituents("Mary Branno", include_non_constituents=True)

    assert fake.calls[0]["params"] == {"search_text": "Mary Branno"}
    assert fake.calls[1]["params"] == {"search_text": "Mary Branno", "include_non_constituents": "true"}


def test_head_of_household_is_the_spouse_when_not_marked(fake_api):
    fake_api([make_response(200, {"value": [
        {"is_spouse": False, "relation_id": "5", "name": "Their Employer"},
        {"is_spouse": True, "is_constituent_head_of_household": False,
         "relation_id": "281", "name": "Sam Holloway"},
    ]})])

    assert skycart.get_head_of_household("280") == (False, "281", "Sam Holloway")


def test_head_of_household_is_themselves_when_marked_or_no_spouse(fake_api):
    fake_api([
        make_response(200, {"value": [{"is_spouse": True, "is_constituent_head_of_household": True}]}),
        make_response(200, {"value": []}),
    ])

    assert skycart.get_head_of_household("280") == (True, "280", None)
    assert skycart.get_head_of_household("280") == (True, "280", None)


def test_lookup_person_searches_deeper_only_when_turned_on(fake_api, capsys):
    fake = fake_api([make_response(200, {"value": []}), make_response(200, {"value": []})])

    skycart.lookup_person("Nobody")
    assert len(fake.calls) == 2  # normal search, then the deeper one

    fake = fake_api([make_response(200, {"value": []})])
    skycart.lookup_person("Nobody", include_non_constituents=False)
    assert len(fake.calls) == 1  # no deeper search
    assert "No results found!" in capsys.readouterr().out


def test_lookup_person_points_out_alumni(fake_api, capsys):
    fake_api([make_response(200, {"value": [
        {"name": "Paul J. Hogg 1997", "lookup_id": "123"},
        {"name": "Paul Hogg", "lookup_id": "456"},
    ]})])

    skycart.lookup_person("Paul Hogg")

    out = capsys.readouterr().out
    assert "Paul J. Hogg 1997: 123 - Alumni class of 1997" in out
    assert "Paul Hogg: 456\n" in out


# --- saved queries --------------------------------------------------------


def test_list_queries_follows_offset_paging_and_skips_unrunnable(fake_api):
    fake = fake_api([
        make_response(200, {"count": 3, "queries": [{"id": 2, "name": "b"}, {"id": 1, "name": "A"}]}),
        make_response(200, {"count": 3, "queries": [{"id": 3, "name": "c", "can_execute": False}]}),
    ])

    result = skycart.list_queries()

    assert [q["id"] for q in result] == [1, 2]  # sorted by name, #3 not runnable
    assert fake.calls[1]["params"]["offset"] == 2


def test_query_starts_waits_downloads_and_parses(fake_api, monkeypatch):
    monkeypatch.setattr(queries.time, "sleep", lambda seconds: None)
    fake = fake_api([
        make_response(200, {"id": "job-1", "status": "Pending"}),   # start
        make_response(200, {"id": "job-1", "status": "Running"}),   # check 1
        make_response(200, {"id": "job-1", "status": "Completed",   # check 2
                            "sas_uri": "https://blob.example/results.csv?sig=abc"}),
    ])
    downloads = []

    def fake_download(url, **kwargs):
        downloads.append({"url": url, **kwargs})
        # Starts with a BOM, like many CSV exports do.
        return make_file_response("﻿Name,Amount\nJane,\"$25,000.00\"\n".encode())

    monkeypatch.setattr(queries.requests, "get", fake_download)

    rows = skycart.query(80140)

    assert rows == [{"Name": "Jane", "Amount": "$25,000.00"}]
    assert fake.calls[0]["json"]["id"] == 80140
    # The file download must NOT carry our Blackbaud login.
    assert "headers" not in downloads[0]
    assert downloads[0]["url"] == "https://blob.example/results.csv?sig=abc"


def test_failed_query_job_raises(fake_api):
    fake_api([make_response(200, {"id": "job-1", "status": "Failed"})])

    with pytest.raises(RuntimeError, match="Failed"):
        skycart.wait_for_query_job("job-1")


def test_save_query_writes_the_file(monkeypatch, tmp_path):
    monkeypatch.setattr(queries, "run_query_csv", lambda query_id: b"Name\nJane\n")

    path = skycart.save_query(80140, tmp_path / "exports" / "out.csv")

    assert path.read_bytes() == b"Name\nJane\n"


def test_pick_query_filters_then_picks(monkeypatch):
    monkeypatch.setattr(queries, "list_queries", lambda my_queries_only: [
        {"id": 1, "name": "Athletic Gifts"}, {"id": 2, "name": "Trip List"},
    ])
    answers = iter(["trip", "1"])  # filter to "Trip List", then pick #1 of that
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))

    assert skycart.pick_query()["id"] == 2


# --- setup() --------------------------------------------------------------


def test_setup_writes_a_private_env_file(monkeypatch, tmp_path):
    answers = iter(["my-client-id", ""])  # client ID, then Enter for the default redirect
    secrets_typed = iter(["my-secret", "my-key"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    monkeypatch.setattr(setup_wizard, "getpass", lambda prompt: next(secrets_typed))
    for name in ["BB_CLIENT_ID", "BB_CLIENT_SECRET", "BB_SUBSCRIPTION_KEY", "BB_REDIRECT_URI"]:
        monkeypatch.delenv(name, raising=False)  # so setup's os.environ changes get undone

    path = skycart.setup(tmp_path / ".env")

    text = path.read_text()
    assert "BB_CLIENT_ID=my-client-id" in text
    assert "BB_CLIENT_SECRET=my-secret" in text
    assert "BB_REDIRECT_URI=http://localhost:8765/callback" in text
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert skycart.config.client_id() == "my-client-id"  # usable right away
