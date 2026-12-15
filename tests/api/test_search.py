import json
import pathlib
import re
from datetime import datetime, timedelta
from html import unescape
from uuid import UUID

import pytest
from bluecore_models.models import Hub, Instance, Profile, Work
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from bluecore_api.app.routes.search import format_query, search_tsquery
from bluecore_api.schemas.bibframe import CURRENT_CONTEXT


def test_format_query():
    assert format_query("") == ""
    assert format_query("hello world") == "hello & world"
    assert format_query(" hello world") == "hello & world"
    assert format_query("hello  world") == "hello & world"
    assert format_query("hello | world") == "hello | world"
    assert format_query("hello|world") == "hello | world"
    assert format_query("hello |world test") == "hello | world & test"
    assert format_query("hello 1 world 2") == "hello & 1 & world & 2"
    assert format_query('"hello world" test') == "hello <-> world & test"
    assert format_query('" hello world " test') == "hello <-> world & test"
    assert (
        format_query('test "hello world" | "phrase search terms"')
        == "test & hello <-> world | phrase <-> search <-> terms"
    )
    assert (
        format_query("bluecore:bf2:Monograph:Work")
        == "bluecore & bf2 & Monograph & Work"
    )
    assert (
        format_query('"Ocean Becoming : Pacific pavements"')
        == "Ocean <-> Becoming <-> Pacific <-> pavements"
    )
    assert (
        format_query('"phrase with ampersand & test"')
        == "phrase <-> with <-> ampersand <-> test"
    )
    assert (
        format_query('"phrase with ampersand&test2"')
        == "phrase <-> with <-> ampersand\\&test2"
    )
    assert (
        format_query('"phrase with ampersand& test3"')
        == "phrase <-> with <-> ampersand\\& <-> test3"
    )
    assert (
        format_query('"phrase with ampersand &test4"')
        == "phrase <-> with <-> ampersand <-> \\&test4"
    )
    assert (
        format_query('"phrase with double ampersand && test"')
        == "phrase <-> with <-> double <-> ampersand <-> test"
    )
    assert (
        format_query('"phrase with | or operator test"')
        == "phrase <-> with <-> or <-> operator <-> test"
    )
    assert (
        format_query('"phrase with|or operator test2"')
        == "phrase <-> with\\|or <-> operator <-> test2"
    )
    assert (
        format_query('"phrase with| or operator test3"')
        == "phrase <-> with\\| <-> or <-> operator <-> test3"
    )
    assert (
        format_query('"phrase with |or operator test4"')
        == "phrase <-> with <-> \\|or <-> operator <-> test4"
    )
    assert format_query("hello worl*") == "hello & worl:*"
    assert format_query("*leading wildcard test") == "leading & wildcard & test"
    assert format_query('"hell* worl*"') == "hell:* <-> worl:*"
    assert format_query('"inval * wildcard *"') == "inval <-> wildcard"
    assert format_query('"inval*wildcard test2"') == "inval:* <-> wildcard <-> test2"
    assert format_query('"inval *wildcard test3"') == "inval <-> wildcard <-> test3"
    assert (
        format_query('"*phrase leading wildcard test"')
        == "phrase <-> leading <-> wildcard <-> test"
    )
    assert (
        format_query('"double wild card** test"')
        == "double <-> wild <-> card:* <-> test"
    )
    assert (
        format_query('"double wild card* * test2"')
        == "double <-> wild <-> card:* <-> test2"
    )
    assert (
        format_query('"double wild card* *test3"')
        == "double <-> wild <-> card:* <-> test3"
    )
    assert format_query("http://uri.org/test") == "http\\://uri.org/test"
    assert format_query("colon : test2") == "colon & test2"
    assert format_query("colon: test3") == "colon & test3"
    assert format_query("colon :test4") == "colon & test4"
    assert (
        format_query('"phrase colon escape : test"')
        == "phrase <-> colon <-> escape <-> test"
    )
    assert (
        format_query('"phrase colon escape:test2"')
        == "phrase <-> colon <-> escape\\:test2"
    )
    assert (
        format_query('"phrase colon escape: test3"')
        == "phrase <-> colon <-> escape\\: <-> test3"
    )
    assert (
        format_query('"phrase colon escape :test4"')
        == "phrase <-> colon <-> escape <-> \\:test4"
    )
    assert (
        format_query("trailing and operator test &")
        == "trailing & and & operator & test"
    )
    assert (
        format_query("trailing or operator test|") == "trailing & or & operator & test"
    )


test_work_uuid = "370ccc0a-3280-4036-9ca1-d9b5d5daf7df"
test_work_bluecore_uri = f"https://api.sinopia.io/resources/{test_work_uuid}"


def add_data(db_session: Session):
    with pathlib.Path("tests/blue-core-work.jsonld").open() as fo:
        work_data = json.load(fo)

    db_session.add(
        Work(
            id=1,
            uuid=test_work_uuid,
            uri=test_work_bluecore_uri,
            data=work_data,
        ),
    )


test_hub_uuid = "62a26d82-4e65-c696-afed-b12d215a35b1"
test_hub_uri = f"https://bcld.info/hubs/{test_hub_uuid}"
# A title sharing a distinctive word with the Work fixture so one search finds both.
test_hub_title = "Chaesaeng enŏji kumae sirijŭ"


def add_hub(db_session: Session):
    db_session.add(
        Hub(
            id=2,
            uuid=test_hub_uuid,
            uri=test_hub_uri,
            data={
                "@id": test_hub_uri,
                "@type": ["Work", "Hub"],
                "title": {"@type": "Title", "mainTitle": test_hub_title},
            },
        ),
    )
    db_session.commit()


def add_profiles(db_session: Session):
    with pathlib.Path("tests/blue-core-other-resources.json").open() as fo:
        eng = json.load(fo)
    with pathlib.Path("tests/blue-core-other-resources2.json").open() as fo:
        kor = json.load(fo)
    db_session.add(
        Profile(
            uri="https://api.sinopia.io/profiles/test-profile",
            data=eng,
        ),
    )
    db_session.add(
        Profile(
            uri="https://api.sinopia.io/profiles/test-profile2",
            data=kor,
        ),
    )
    db_session.commit()


def add_scoped_search_data(db_session: Session):
    """Add title values plus a non-title value that scoped tests can tell apart."""
    db_session.add(
        Work(
            id=70,
            uuid="00000000-0000-0000-0000-000000000070",
            uri="https://bcld.info/works/00000000-0000-0000-0000-000000000070",
            data={
                "@id": "https://bcld.info/works/00000000-0000-0000-0000-000000000070",
                "@type": "Work",
                "title": [
                    {
                        "@type": "Title",
                        "mainTitle": "primaryscope",
                        "subtitle": "subtitlescope",
                    },
                    {"@type": "VariantTitle", "mainTitle": "variantscope"},
                    {"@type": "ParallelTitle", "mainTitle": "parallelscope"},
                ],
                "note": {"label": "notescope"},
            },
        )
    )
    db_session.commit()


def add_each_searchable_resource_type(db_session: Session):
    """Add a Work, Instance, and Hub that share one title search term."""
    models = (Work, Instance, Hub)
    names = ("works", "instances", "hubs")
    resources = []
    for id_, (model, name) in enumerate(zip(models, names, strict=True), start=71):
        uri = f"https://bcld.info/{name}/00000000-0000-0000-0000-0000000000{id_}"
        resources.append(
            model(
                id=id_,
                uuid=f"00000000-0000-0000-0000-0000000000{id_}",
                uri=uri,
                data={
                    "@id": uri,
                    "@type": model.__name__,
                    "title": {"@type": "Title", "mainTitle": "alltypestitle"},
                },
            )
        )
    db_session.add_all(resources)
    db_session.commit()


def test_search(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get("/search/", params={"q": "kumae chedo mit"})
    result = response.json()
    assert len(result["results"]) == 1
    assert result["results"][0]["uri"].startswith(test_work_bluecore_uri)
    assert result["total"] == 1
    assert (
        result["links"]["first"]
        == "https://bcld.info/api/search/?limit=20&offset=0&q=kumae+chedo+mit&type=all"
    )


@pytest.mark.parametrize(
    "query",
    [
        "primaryscope",
        "variantscope",
        "parallelscope",
        "subtitlescope",
    ],
)
def test_title_scope_searches_supported_title_values(
    client: TestClient, db_session: Session, query: str
):
    add_scoped_search_data(db_session)

    response = client.get("/search/", params={"q": query, "scope": "title"})
    result = response.json()

    assert response.status_code == 200
    assert result["total"] == 1
    assert result["results"][0]["type"] == "works"
    assert result["links"]["first"].endswith(f"&q={query}&type=all&scope=title")


def test_title_scope_searches_expanded_jsonld(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get(
        "/search/", params={"q": "Renewable energy policy", "scope": "title"}
    )
    result = response.json()

    assert response.status_code == 200
    assert result["total"] == 1
    assert result["results"][0]["uri"] == test_work_bluecore_uri


def test_title_scope_excludes_non_title_values(client: TestClient, db_session: Session):
    add_scoped_search_data(db_session)

    scoped = client.get("/search/", params={"q": "notescope", "scope": "title"}).json()
    unscoped = client.get("/search/", params={"q": "notescope"}).json()

    assert scoped["total"] == 0
    assert unscoped["total"] == 1


def test_title_scope_includes_all_resource_types(
    client: TestClient, db_session: Session
):
    add_each_searchable_resource_type(db_session)

    result = client.get(
        "/search/", params={"q": "alltypestitle", "scope": "title"}
    ).json()

    assert result["total"] == 3
    assert {resource["type"] for resource in result["results"]} == {
        "works",
        "instances",
        "hubs",
    }


def test_search_html_can_scope_to_titles(client: TestClient, db_session: Session):
    add_scoped_search_data(db_session)

    response = client.get("/search", params={"q": "variantscope", "scope": "title"})

    assert response.status_code == 200
    assert "Search Results (1)" in response.text
    assert '<select name="scope" aria-label="Search scope">' in response.text
    assert '<option value="title" selected>' in response.text


def test_search_rejects_unknown_scope(client: TestClient):
    response = client.get("/search/", params={"q": "anything", "scope": "isbn"})

    assert response.status_code == 422


def test_search_html(client: TestClient, db_session: Session):
    add_data(db_session)
    db_session.commit()

    # The public, human-facing search (GET /search, distinct from JSON /search/).
    response = client.get("/search", params={"q": "kumae chedo mit"})
    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/html")
    assert re.search(
        r'<script src="[^"]*/static/js/search\.js\?v=\d+" defer>', response.text
    )
    # The legacy canonical URI still opens the record in this deployment.
    assert "Search Results (1)" in response.text
    href = _record_links(response.text)[0]
    assert href.startswith(f"/api/works/{test_work_uuid}.html?")
    record = client.get(href)
    assert record.status_code == 200
    assert record.headers["content-type"].startswith("text/html")


def test_or_search(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get("/search/", params={"q": "kumae chedo mi | mit"})
    result = response.json()
    assert len(result["results"]) == 1
    assert result["results"][0]["uri"].startswith(test_work_bluecore_uri)
    assert result["total"] == 1
    assert result["links"]["first"] == (
        "https://bcld.info/api/search/?limit=20&offset=0&q=kumae+chedo+mi+%7C+mit&type=all"
    )


def test_phrase_search(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get("/search/", params={"q": '"kumae chedo mit"'})
    result = response.json()
    assert len(result["results"]) == 1
    assert result["results"][0]["uri"].startswith(test_work_bluecore_uri)
    assert result["total"] == 1


def test_wildcard_search(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get("/search/", params={"q": "kumae chedo mi*"})
    result = response.json()
    assert len(result["results"]) == 1
    assert result["results"][0]["uri"].startswith(test_work_bluecore_uri)
    assert result["total"] == 1
    assert result["links"]["first"] == (
        "https://bcld.info/api/search/?limit=20&offset=0&q=kumae+chedo+mi%2A&type=all"
    )


def test_search_incomplete_word(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get("/search/", params={"q": "kumae chedo mi"})
    result = response.json()
    assert len(result["results"]) == 0
    assert result["total"] == 0


def test_search_works(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get("/search/", params={"q": "kumae chedo mit", "type": "works"})
    result = response.json()
    assert len(result["results"]) == 1
    assert result["results"][0]["uri"].startswith(test_work_bluecore_uri)
    assert result["total"] == 1
    assert (
        result["links"]["first"]
        == "https://bcld.info/api/search/?limit=20&offset=0&q=kumae+chedo+mit&type=works"
    )


def test_search_instances(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get(
        "/search/", params={"q": "kumae chedo mit", "type": "instances"}
    )
    result = response.json()
    assert (
        len(result["results"]) == 0
    )  # We didn't add any instances, so should return 0
    assert result["total"] == 0


def test_search_hubs(client: TestClient, db_session: Session):
    add_data(db_session)
    add_hub(db_session)

    response = client.get("/search/", params={"q": "sirijŭ", "type": "hubs"})
    result = response.json()

    assert result["total"] == 1
    assert result["results"][0]["uri"] == test_hub_uri
    assert result["results"][0]["type"] == "hubs"
    assert (
        result["links"]["first"]
        == "https://bcld.info/api/search/?limit=20&offset=0&q=sirij%C5%AD&type=hubs"
    )


def test_search_all_includes_hubs(client: TestClient, db_session: Session):
    """A Hub used to be invisible to the default search; "all" now covers it."""
    add_data(db_session)
    add_hub(db_session)

    response = client.get("/search/", params={"q": "kumae"})
    result = response.json()

    assert result["total"] == 2
    assert {r["uri"] for r in result["results"]} == {
        test_work_bluecore_uri,
        test_hub_uri,
    }


def _record_links(page: str) -> list[str]:
    return [
        unescape(href)
        for href in re.findall(r'<a class="bc-result-title" href="([^"]+)"', page)
    ]


def test_search_html_sorts_across_types_before_paginating(
    client: TestClient, db_session: Session
):
    start = datetime(2020, 1, 1)
    paths = []
    for index in range(12):
        record_type = Work if index % 2 == 0 else Hub
        uuid = UUID(int=index + 100)
        path = f"/{'works' if record_type is Work else 'hubs'}/{uuid}"
        uri = f"https://bcld.info{path}"
        paths.append(f"/api{path}.html")
        db_session.add(
            record_type(
                uuid=uuid,
                uri=uri,
                created_at=start + timedelta(days=index),
                data={
                    "@context": CURRENT_CONTEXT,
                    "@id": uri,
                    "title": [{"@type": "Title", "mainTitle": f"pageorder {index}"}],
                },
            )
        )
    db_session.commit()

    response = client.get(
        "/search",
        params={
            "q": "pageorder",
            "sort": "newest",
            "limit": 10,
            "scope": "title",
            "expand": "all",
        },
    )
    assert response.status_code == 200
    page = response.text
    assert "Search Results (12)" in page
    assert page.count('<details class="bc-result" open>') == 10
    first_page_links = _record_links(page)
    assert [href.split("?")[0] for href in first_page_links] == paths[:1:-1]
    first_record = client.get(first_page_links[0])
    assert first_record.status_code == 200
    assert (
        '<span class="bc-record-step bc-record-step-prev" role="link" aria-disabled="true">'
        in first_record.text
    )
    assert re.search(r"<strong>1</strong> of\s+<strong>12</strong>", first_record.text)
    next_links = re.findall(r'<a href="([^"]+)" rel="next">', page)
    assert len(next_links) == 2
    assert next_links[0] == next_links[1]
    next_page = client.get(unescape(next_links[0])).text
    assert 'start="11"' in next_page
    assert [href.split("?")[0] for href in _record_links(next_page)] == paths[1::-1]

    record = client.get(first_page_links[-1])
    assert record.status_code == 200
    assert re.search(r"<strong>10</strong> of\s+<strong>12</strong>", record.text)
    assert record.text.count('class="bc-record-pager"') == 1
    assert 'value="pageorder"' in record.text
    assert '<option value="title" selected>' in record.text
    next_records = re.findall(
        r'<a class="bc-record-step bc-record-step-next" href="([^"]+)" rel="next">',
        record.text,
    )
    assert len(next_records) == 1
    next_record = client.get(unescape(next_records[0]))
    assert next_record.status_code == 200
    assert re.search(r"<strong>11</strong> of\s+<strong>12</strong>", next_record.text)
    previous_records = re.findall(
        r'<a class="bc-record-step bc-record-step-prev" href="([^"]+)" rel="prev">',
        next_record.text,
    )
    assert [unescape(link) for link in previous_records] == [first_page_links[-1]]

    return_link = re.search(
        r'<a class="bc-record-back" href="([^"]+)">\s*<span aria-hidden="true">&larr;</span> Search results',
        next_record.text,
    )
    assert return_link
    returned = client.get(unescape(return_link[1]))
    assert returned.status_code == 200
    assert 'start="11"' in returned.text
    assert '<details class="bc-result" open>' in returned.text

    oldest = client.get(
        "/search", params={"q": "pageorder", "sort": "oldest", "limit": 10}
    )
    assert [href.split("?")[0] for href in _record_links(oldest.text)] == paths[:10]


def test_search_html_filters_hubs(client: TestClient, db_session: Session):
    add_data(db_session)
    add_hub(db_session)

    response = client.get("/search", params={"q": "kumae", "type": "hubs"})

    assert response.status_code == 200
    page = response.text
    assert "Search Results (1)" in page
    assert '<details class="bc-result">' in page
    title_link = f'<a class="bc-result-title" href="/api/hubs/{test_hub_uuid}.html?'
    assert page.index(title_link) < page.index('<details class="bc-result">')
    assert f'<summary aria-label="Preview for {test_hub_title}">' in page
    assert "View record" not in page
    assert f"/api/works/{test_work_uuid}.html?" not in page

    expand_link = re.search(
        r'<a href="([^"]+)" data-expand-results>Expand all</a>', page
    )
    assert expand_link
    expanded = client.get(unescape(expand_link[1])).text
    assert '<details class="bc-result" open>' in expanded
    assert "Search Results (1)" in expanded

    collapse_link = re.search(
        r'<a href="([^"]+)" data-collapse-results>Collapse all</a>', expanded
    )
    assert collapse_link
    collapsed = client.get(unescape(collapse_link[1])).text
    assert '<details class="bc-result">' in collapsed


def test_search_keyword_and_phrase(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get(
        "/search/", params={"q": 'Chaesaeng "kumae chedo mit"', "type": "all"}
    )
    result = response.json()
    assert len(result["results"]) == 1
    assert result["results"][0]["uri"].startswith(test_work_bluecore_uri)
    assert result["total"] == 1


def test_search_diacritics(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get("/search/", params={"q": "Chaesaeng enŏji", "type": "all"})
    result = response.json()
    assert len(result["results"]) == 1
    assert result["results"][0]["uri"].startswith(test_work_bluecore_uri)
    assert result["total"] == 1


def test_uri(client: TestClient, db_session: Session):
    add_data(db_session)

    response = client.get(
        "/search/", params={"q": test_work_bluecore_uri, "type": "all"}
    )
    result = response.json()
    assert len(result["results"]) == 1
    assert result["results"][0]["uri"].startswith(test_work_bluecore_uri)
    assert result["total"] == 1


def test_bad_query_trailing_operator(client: TestClient, db_session: Session):
    add_data(db_session)

    # trailing | operator is ignored
    response = client.get("/search/", params={"q": "kumae chedo mit |"})
    result = response.json()
    assert len(result["results"]) == 1
    assert result["total"] == 1


def test_colon_in_phrase(client: TestClient, db_session: Session):
    add_data(db_session)

    # The parser holds no token for a lone ':', so the phrase is kumae <-> chedo
    # <-> mit. Escaping it instead left a gap no document could fill (#300).
    response = client.get("/search/", params={"q": '"kumae : chedo mit"'})
    result = response.json()
    assert len(result["results"]) == 1
    assert result["total"] == 1


# Queries that reached to_tsquery as malformed syntax and returned a 500 (#300).
OPERATOR_QUERIES = [
    "fish & chips",
    "a ! b",
    "a!b",
    "a )b",
    "a(b)",
    "((",
    "a <-> b",
    "a <2> b",
    "a & !b",
    "& foo",
    "| foo",
    "foo || bar",
    "x::y",
    "a\\",
    "'a",
    '"rock <-> roll"',
    '"a ! b"',
    "’Tis",
    "«Le Monde»",
    "Symphony 8½",
]


@pytest.mark.parametrize("query", OPERATOR_QUERIES)
def test_to_tsquery_accepts_operator_characters(db_session: Session, query: str):
    """The query builder must never emit a string to_tsquery rejects.

    This runs the real pipeline, unaccent included: unaccent rewrites some
    characters into tsquery syntax after format_query has run, ’ into '.
    """
    search_query = search_tsquery(query)
    if search_query is not None:  # "((" holds no terms at all
        db_session.scalar(select(search_query))


@pytest.mark.parametrize("path", ["/search/", "/search", "/search/profile"])
@pytest.mark.parametrize("query", OPERATOR_QUERIES)
def test_operator_characters_are_not_an_error(
    client: TestClient, db_session: Session, path: str, query: str
):
    assert client.get(path, params={"q": query}).status_code == 200


def _titled_work(db_session: Session, id_: int, title: str) -> str:
    uri = f"https://bcld.info/works/00000000-0000-0000-0000-000000000{id_}"
    db_session.add(
        Work(
            id=id_,
            uuid=uri.rsplit("/", 1)[-1],
            uri=uri,
            data={"@id": uri, "@type": "Work", "title": {"mainTitle": title}},
        )
    )
    db_session.commit()
    return uri


@pytest.mark.parametrize(
    "query", ["fish & chips", "Fish&chips", '"fish & chips"', "fish & chips*"]
)
def test_ampersand_finds_the_title(client: TestClient, db_session: Session, query: str):
    uri = _titled_work(db_session, 301, "Fish & chips")
    _titled_work(db_session, 302, "Fish and other sea creatures")

    response = client.get("/search/", params={"q": query})
    assert [r["uri"] for r in response.json()["results"]] == [uri]


def test_quoted_ampersand_finds_the_phrase(client: TestClient, db_session: Session):
    """The index holds rock:1 roll:2 for "Rock & roll". Escaping the & made the
    phrase three tokens long, so it matched nothing (#300)."""
    uri = _titled_work(db_session, 303, "Rock & roll")

    response = client.get("/search/", params={"q": '"rock & roll"'})
    assert [r["uri"] for r in response.json()["results"]] == [uri]


def test_ampersand_in_the_html_search(client: TestClient, db_session: Session):
    _titled_work(db_session, 304, "Marks & Spencer")

    response = client.get("/search", params={"q": "Marks & Spencer"})
    assert response.status_code == 200
    assert "Marks &amp; Spencer" in response.text


def test_ampersand_in_a_profile_search(client: TestClient, db_session: Session):
    add_profiles(db_session)

    response = client.get(
        "/search/profile",
        params={"q": "& id.loc.gov/ontologies/bibframe/language &"},
    )
    assert response.json()["total"] == 2


def test_search_profile_no_match(client: TestClient, db_session: Session):
    response = client.get("/search/profile", params={})
    result = response.json()
    assert len(result["results"]) == 0  # No profiles added, should return 0
    assert result["total"] == 0


def test_search_profile(client: TestClient, db_session: Session):
    add_profiles(db_session)

    response = client.get(
        "/search/profile", params={"q": "id.loc.gov/ontologies/bibframe/language"}
    )
    result = response.json()
    assert len(result["results"]) == 2
    assert result["results"][0]["uri"] == "https://api.sinopia.io/profiles/test-profile"
    assert result["total"] == 2
    assert (
        result["links"]["first"]
        == "https://bcld.info/api/search/profile/?limit=20&offset=0&q=id.loc.gov%2Fontologies%2Fbibframe%2Flanguage"
    )


def test_search_profile_limit(client: TestClient, db_session: Session):
    add_profiles(db_session)

    response = client.get(
        "/search/profile",
        params={"q": "id.loc.gov/ontologies/bibframe/language", "limit": 1},
    )
    result = response.json()
    assert len(result["results"]) == 1
    assert result["results"][0]["uri"] == "https://api.sinopia.io/profiles/test-profile"
    assert result["total"] == 2


SINOPIA = "http://sinopia.io/vocabulary/"


NESTED_URI = "https://api.sinopia.io/profiles/nested"
TOP_LEVEL_URI = "https://api.sinopia.io/profiles/top-level"


def _profile(resource_id: str, nests: str | None = None) -> list[dict]:
    """Expanded JSON-LD for a Sinopia profile, optionally nesting another.

    Matches how Sinopia serializes these, and the two predicates differ in
    form: the profile's own id is a literal, while a reference to a nested
    profile is an IRI reference holding that profile's URI.
    """
    doc: list[dict] = [
        {
            "@id": f"https://bcld.info/profiles/{resource_id}",
            "@type": [f"{SINOPIA}ResourceTemplate"],
            f"{SINOPIA}hasResourceId": [{"@value": resource_id, "@language": "en"}],
        }
    ]
    if nests:
        doc.append(
            {
                "@id": "_:attributes",
                "@type": [f"{SINOPIA}ResourcePropertyTemplate"],
                f"{SINOPIA}hasResourceTemplateId": [{"@id": nests}],
            }
        )
    return doc


def add_nested_profiles(db_session: Session):
    """A top-level profile plus the profile it nests.

    The nesting has to be expressed in the data: bluecore-models lifts the
    reference into profile_relations on write, and Profile.is_nested derives
    from that table on read, so neither can be set by hand.

    The reference is the nested profile's URI, not its hasResourceId. Only a
    URI resolves to a row, so an id string here would record no relation and
    the exclude test would silently pass two results instead of one.
    """
    db_session.add(Profile(uri=NESTED_URI, data=_profile("test:Nested")))
    db_session.commit()
    db_session.add(
        Profile(
            uri=TOP_LEVEL_URI,
            data=_profile("test:TopLevel", nests=NESTED_URI),
        ),
    )
    db_session.commit()


def test_search_profile_includes_nested_by_default(
    client: TestClient, db_session: Session
):
    """The default must not change: the editor resolves nested templates by id
    through this endpoint, so filtering them out unasked would break loading a
    nested resource."""
    add_nested_profiles(db_session)

    response = client.get("/search/profile", params={})
    result = response.json()
    assert result["total"] == 2
    uris = {hit["uri"] for hit in result["results"]}
    assert NESTED_URI in uris


def test_search_profile_can_exclude_nested(client: TestClient, db_session: Session):
    add_nested_profiles(db_session)

    response = client.get("/search/profile", params={"nested": "exclude"})
    result = response.json()
    assert result["total"] == 1
    assert result["results"][0]["uri"] == TOP_LEVEL_URI


def test_search_profile_rejects_unknown_nested_value(
    client: TestClient, db_session: Session
):
    response = client.get("/search/profile", params={"nested": "sometimes"})
    assert response.status_code == 422


def test_search_profile_exclude_nested_survives_pagination(
    client: TestClient, db_session: Session
):
    """Paging links must keep the filter, or page two quietly reintroduces the
    nested templates page one dropped."""
    add_nested_profiles(db_session)

    response = client.get("/search/profile", params={"nested": "exclude", "limit": 1})
    links = response.json()["links"]
    assert "nested=exclude" in links["first"]


if __name__ == "__main__":
    pytest.main()
