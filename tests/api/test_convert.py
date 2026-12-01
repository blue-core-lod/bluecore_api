import pytest
from lxml import etree
from marc_bibframe import DEFAULT_BASE_URI
from pymarc import Field, Record, Subfield
from pymarc.field import Indicators
from rdflib import RDF, RDFS, Graph, Literal, Namespace, URIRef

from bluecore_api.app.routes import convert


def _make_marc_bytes() -> bytes:
    """Return a minimal binary MARC21 record as bytes."""
    record = Record()
    record.add_field(
        Field(
            tag="245",
            indicators=Indicators("1", "0"),
            subfields=[Subfield("a", "Test title")],
        )
    )
    return record.as_marc()


MARC_BYTES = _make_marc_bytes()

# Minimal MARCXML with enough fields for a successful bibframe conversion.
MARCXML = b"""<?xml version="1.0" encoding="UTF-8"?>
<collection xmlns="http://www.loc.gov/MARC21/slim">
  <record>
    <leader>01142cam a2200301 a 4500</leader>
    <controlfield tag="001">   92005291 </controlfield>
    <controlfield tag="003">DLC</controlfield>
    <controlfield tag="008">920219s1993    caua          001 0 eng  </controlfield>
    <datafield tag="245" ind1="1" ind2="0">
      <subfield code="a">Getting started with Marc /</subfield>
      <subfield code="c">John Doe.</subfield>
    </datafield>
    <datafield tag="100" ind1="1" ind2=" ">
      <subfield code="a">Doe, John,</subfield>
      <subfield code="d">1950-</subfield>
    </datafield>
  </record>
</collection>"""


# A collection of two records, for the multi-record cases below.
MARCXML_TWO_RECORDS = b"""<?xml version="1.0" encoding="UTF-8"?>
<collection xmlns="http://www.loc.gov/MARC21/slim">
  <record>
    <leader>01142cam a2200301 a 4500</leader>
    <controlfield tag="001">111</controlfield>
    <controlfield tag="008">920219s1993    caua          001 0 eng  </controlfield>
    <datafield tag="245" ind1="1" ind2="0">
      <subfield code="a">Title A /</subfield>
    </datafield>
  </record>
  <record>
    <leader>01142cam a2200301 a 4500</leader>
    <controlfield tag="001">222</controlfield>
    <controlfield tag="008">920219s1994    caua          001 0 eng  </controlfield>
    <datafield tag="245" ind1="1" ind2="0">
      <subfield code="a">Title B /</subfield>
    </datafield>
  </record>
</collection>"""


def _make_multi_marc_bytes() -> bytes:
    """Two binary MARC21 records with distinct 001s."""
    records = []
    for control_number, title in (("111", "Title A"), ("222", "Title B")):
        record = Record()
        record.add_field(Field(tag="001", data=control_number))
        record.add_field(
            Field(
                tag="245",
                indicators=Indicators("1", "0"),
                subfields=[Subfield("a", title)],
            )
        )
        records.append(record.as_marc())
    return b"".join(records)


MULTI_MARC_BYTES = _make_multi_marc_bytes()


# ---------------------------------------------------------------------------
# POST /marc2xml — multipart file upload
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_marc2xml_multipart(client):
    resp = client.post(
        "/marc2xml",
        files={"file": ("test.mrc", MARC_BYTES, "application/marc")},
        headers={"X-User": "cataloger"},
    )
    assert resp.status_code == 200
    assert "application/xml" in resp.headers["content-type"]
    body = resp.text
    assert "<collection" in body
    assert "Test title" in body
    assert "<record>" in body


# ---------------------------------------------------------------------------
# POST /marc2xml — raw binary body
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_marc2xml_raw_body(client):
    resp = client.post(
        "/marc2xml",
        headers={"X-User": "cataloger", "Content-Type": "application/marc"},
        content=MARC_BYTES,
    )
    assert resp.status_code == 200
    assert "application/xml" in resp.headers["content-type"]
    body = resp.text
    assert "<collection" in body
    assert "Test title" in body


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_marc2xml_empty_body_returns_422(client):
    resp = client.post(
        "/marc2xml",
        headers={"X-User": "cataloger", "Content-Type": "application/marc"},
        content=b"",
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_marc2xml_unsupported_content_type_returns_415(client):
    resp = client.post(
        "/marc2xml",
        headers={"X-User": "cataloger", "Content-Type": "text/plain"},
        content=b"not marc",
    )
    assert resp.status_code == 415


@pytest.mark.asyncio
async def test_marc2xml_invalid_marc_returns_422(client):
    resp = client.post(
        "/marc2xml",
        headers={"X-User": "cataloger", "Content-Type": "application/marc"},
        content=b"this is not valid marc data at all!!",
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# POST /marc2bibframe — multipart file upload
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_marc2bibframe_multipart(client):
    resp = client.post(
        "/marc2bibframe",
        files={"file": ("test.xml", MARCXML, "application/xml")},
        headers={"X-User": "cataloger"},
    )
    assert resp.status_code == 200
    assert "ld+json" in resp.headers["content-type"]
    data = resp.json()
    assert isinstance(data, list)
    types = {t for node in data for t in (node.get("@type") or [])}
    assert any("Work" in t for t in types)


# ---------------------------------------------------------------------------
# POST /marc2bibframe — raw XML body (application/xml)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_marc2bibframe_raw_application_xml(client):
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=MARCXML,
    )
    assert resp.status_code == 200
    assert "ld+json" in resp.headers["content-type"]
    data = resp.json()
    assert isinstance(data, list)
    types = {t for node in data for t in (node.get("@type") or [])}
    assert any("Work" in t for t in types)


# ---------------------------------------------------------------------------
# POST /marc2bibframe — raw XML body (text/xml)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_marc2bibframe_raw_text_xml(client):
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "text/xml"},
        content=MARCXML,
    )
    assert resp.status_code == 200
    assert "ld+json" in resp.headers["content-type"]
    data = resp.json()
    assert isinstance(data, list)
    types = {t for node in data for t in (node.get("@type") or [])}
    assert any("Instance" in t for t in types)


# ---------------------------------------------------------------------------
# POST /marc2bibframe — error cases
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_marc2bibframe_empty_body_returns_422(client):
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=b"",
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_marc2bibframe_with_binary_marc_returns_200(client):
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/marc"},
        content=MARC_BYTES,
    )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_marc2bibframe_invalid_xml_returns_422(client):
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=b"this is not xml at all!!",
    )
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# POST /marc2bibframe — Blue Core policy
# ---------------------------------------------------------------------------

DLC = "http://id.loc.gov/vocabulary/organizations/dlc"
CBC = "http://id.loc.gov/vocabulary/organizations/cbc"
ASSIGNER = "http://id.loc.gov/ontologies/bibframe/assigner"


@pytest.mark.asyncio
async def test_marc2bibframe_rewrites_the_dlc_assigner_to_cbc(client):
    """Blue Core records are assigned by CBC, whatever the MARC says.

    The bluecore-workflows marc2bf DAG applies the same rewrite, so the two
    routes into Blue Core agree.
    """
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=MARCXML,
    )
    assert resp.status_code == 200

    assigners = {
        ref.get("@id") for node in resp.json() for ref in (node.get(ASSIGNER) or [])
    }
    assert CBC in assigners
    assert DLC not in assigners


# ---------------------------------------------------------------------------
# POST /marc2bibframe — Accept negotiation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "accept,expected_content_type,rdflib_format",
    [
        ("application/ld+json", "application/ld+json", "json-ld"),
        ("application/rdf+xml", "application/rdf+xml", "xml"),
        ("text/turtle", "text/turtle", "turtle"),
        ("application/n-triples", "application/n-triples", "nt"),
        ("application/cbd+xml", "application/cbd+xml", "xml"),
    ],
)
@pytest.mark.asyncio
async def test_marc2bibframe_serializes_what_accept_asks_for(
    client, accept, expected_content_type, rdflib_format
):
    resp = client.post(
        "/marc2bibframe",
        headers={
            "X-User": "cataloger",
            "Content-Type": "application/xml",
            "Accept": accept,
        },
        content=MARCXML,
    )
    assert resp.status_code == 200
    assert expected_content_type in resp.headers["content-type"]
    # The body really is that serialization, not just labelled as it.
    graph = Graph()
    graph.parse(data=resp.text, format=rdflib_format)
    assert len(graph) > 0


@pytest.mark.parametrize("accept", [None, "*/*", "application/*", "application/json"])
@pytest.mark.asyncio
async def test_marc2bibframe_defaults_to_jsonld(client, accept):
    """Clients that predate negotiation must keep getting JSON-LD.

    sinopia_editor's fetch sends no explicit Accept, which reaches us as */*;
    bluecore-client asks for application/ld+json.
    """
    headers = {"X-User": "cataloger", "Content-Type": "application/xml"}
    if accept is not None:
        headers["Accept"] = accept

    resp = client.post("/marc2bibframe", headers=headers, content=MARCXML)
    assert resp.status_code == 200
    assert "ld+json" in resp.headers["content-type"]
    assert isinstance(resp.json(), list)


BF = Namespace("http://id.loc.gov/ontologies/bibframe/")
# lxml names elements and attributes as "{namespace}name"
INSTANCE_TAG = f"{{{BF}}}Instance"
WORK_TAG = f"{{{BF}}}Work"
RDF_ABOUT = f"{{{RDF}}}about"


@pytest.mark.asyncio
async def test_marc2bibframe_cbd_xml_is_what_marva_opens(client):
    """Only the Instance and Work at the top, in that order, the rest nested."""
    resp = client.post(
        "/marc2bibframe",
        headers={
            "X-User": "cataloger",
            "Content-Type": "application/xml",
            "Accept": "application/cbd+xml",
        },
        content=MARCXML,
    )
    assert resp.status_code == 200
    root = etree.fromstring(resp.content)
    assert [child.tag for child in root] == [INSTANCE_TAG, WORK_TAG]
    instance, work = root
    assert str(instance.get(RDF_ABOUT)).endswith("#Instance")
    assert str(work.get(RDF_ABOUT)).endswith("#Work")
    # related resources are nested, not left at the top
    assert work.find(f"{{{BF}}}title/{{{BF}}}Title") is not None


def test_cbd_xml_names_the_work_bf_work_whatever_its_first_type():
    """The XML writer uses the first rdf:type, and MARC Works have several."""
    work = URIRef("http://example.org/1#Work")
    instance = URIRef("http://example.org/1#Instance")
    graph = Graph()
    graph.add((work, RDF.type, BF.Text))  # stored first
    graph.add((work, RDF.type, BF.Work))
    graph.add((instance, RDF.type, BF.Instance))
    graph.add((instance, BF.instanceOf, work))

    root = etree.fromstring(convert._cbd_xml(graph).encode())

    assert [child.tag for child in root] == [INSTANCE_TAG, WORK_TAG]
    assert (work, RDF.type, BF.Text) in graph  # other types kept


def test_cbd_xml_gives_lc_genres_a_marc_key():
    """Marva's MARC preview needs a marcKey, or it looks the genre up online."""
    instance = URIRef("http://example.org/1#Instance")
    fiction = URIRef("http://id.loc.gov/authorities/genreForms/gf2014026339")
    keyed = URIRef("http://id.loc.gov/authorities/genreForms/gf2014026049")
    graph = Graph()
    graph.add((instance, RDF.type, BF.Instance))
    for genre, label in ((fiction, "Fiction"), (keyed, "Biographies")):
        graph.add((instance, BF.genreForm, genre))
        graph.add((genre, RDF.type, BF.GenreForm))
        graph.add((genre, RDFS.label, Literal(label)))
    graph.add((keyed, convert.BFLC.marcKey, Literal("155  $aBiographies")))

    convert._cbd_xml(graph)

    assert graph.value(fiction, convert.BFLC.marcKey) == Literal("155  $aFiction")
    assert list(graph.objects(keyed, convert.BFLC.marcKey)) == [
        Literal("155  $aBiographies")
    ]  # an existing key is left alone


@pytest.mark.asyncio
async def test_marc2bibframe_unsupported_accept_returns_406(client):
    resp = client.post(
        "/marc2bibframe",
        headers={
            "X-User": "cataloger",
            "Content-Type": "application/xml",
            "Accept": "text/csv",
        },
        content=MARCXML,
    )
    assert resp.status_code == 406
    assert "text/turtle" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_marc2bibframe_wildcard_after_unsupported_type_still_works(client):
    """A browser-style Accept list is satisfied by its trailing wildcard."""
    resp = client.post(
        "/marc2bibframe",
        headers={
            "X-User": "cataloger",
            "Content-Type": "application/xml",
            "Accept": "text/csv, */*;q=0.8",
        },
        content=MARCXML,
    )
    assert resp.status_code == 200
    assert "ld+json" in resp.headers["content-type"]


@pytest.mark.asyncio
async def test_marc2bibframe_honors_accept_quality_order_not_weights(client):
    """Matching follows header order, as app/utils/serializer.serialize() does."""
    resp = client.post(
        "/marc2bibframe",
        headers={
            "X-User": "cataloger",
            "Content-Type": "application/xml",
            "Accept": "text/turtle;q=0.1, application/rdf+xml;q=0.9",
        },
        content=MARCXML,
    )
    assert resp.status_code == 200
    assert "text/turtle" in resp.headers["content-type"]


@pytest.mark.asyncio
async def test_marc2bibframe_applies_blue_core_policy_in_every_serialization(client):
    """The DLC->CBC rewrite is not a quirk of the JSON-LD path."""
    resp = client.post(
        "/marc2bibframe",
        headers={
            "X-User": "cataloger",
            "Content-Type": "application/xml",
            "Accept": "text/turtle",
        },
        content=MARCXML,
    )
    assert resp.status_code == 200

    graph = Graph()
    graph.parse(data=resp.text, format="turtle")
    assigners = {str(o) for o in graph.objects(predicate=URIRef(ASSIGNER))}
    assert CBC in assigners
    # Note the rewrite retargets the bf:assigner triple; the DLC agent node
    # itself is left in the graph, so assert on the property, not the text.
    assert DLC not in assigners


# ---------------------------------------------------------------------------
# POST /marc2bibframe — source_base_uri
# ---------------------------------------------------------------------------


def _minted_subjects(body: str, prefix: str) -> set[str]:
    graph = Graph()
    graph.parse(data=body, format="turtle")
    return {str(s) for s in graph.subjects() if str(s).startswith(prefix)}


def _post_for_turtle(client, params: str = "") -> str:
    resp = client.post(
        f"/marc2bibframe{params}",
        headers={
            "X-User": "cataloger",
            "Content-Type": "application/xml",
            "Accept": "text/turtle",
        },
        content=MARCXML,
    )
    assert resp.status_code == 200
    return resp.text


@pytest.mark.asyncio
async def test_marc2bibframe_default_source_base_uri_is_non_resolvable(client):
    """Unasked, the endpoint mints under marc-bibframe's placeholder base.

    Deliberately not an authority's namespace: the minted URIs name nothing, so
    they should not be mistakable for real Library of Congress identifiers.
    """
    minted = _minted_subjects(_post_for_turtle(client), "urn:x-marc-bibframe:")
    assert "urn:x-marc-bibframe:92005291#Work" in minted
    assert "urn:x-marc-bibframe:92005291#Instance" in minted
    assert not any("id.loc.gov/resources" in uri for uri in minted)


@pytest.mark.asyncio
async def test_marc2bibframe_honors_a_urn_source_base_uri(client):
    body = _post_for_turtle(client, "?source_base_uri=urn:folio:stanford:")
    assert "urn:folio:stanford:92005291#Work" in _minted_subjects(
        body, "urn:folio:stanford:"
    )


@pytest.mark.asyncio
async def test_marc2bibframe_adds_a_missing_colon_to_a_urn(client):
    """A urn: base gets ":" rather than "/", so urn:folio:stanford does not
    mint urn:folio:stanford/92005291#Work."""
    body = _post_for_turtle(client, "?source_base_uri=urn:folio:stanford")
    minted = _minted_subjects(body, "urn:folio:stanford")
    assert "urn:folio:stanford:92005291#Work" in minted
    assert not any(uri.startswith("urn:folio:stanford/") for uri in minted)


@pytest.mark.asyncio
async def test_marc2bibframe_honors_source_base_uri(client):
    body = _post_for_turtle(client, "?source_base_uri=https://example.edu/catalog/")
    assert "https://example.edu/catalog/92005291#Work" in _minted_subjects(
        body, "https://example.edu/catalog/"
    )
    assert "example.org/92005291" not in body


@pytest.mark.asyncio
async def test_marc2bibframe_adds_a_missing_trailing_delimiter(client):
    """The transform concatenates base and record id, so a bare base would
    otherwise mint https://example.edu/catalog92005291#Work."""
    with_slash = _post_for_turtle(
        client, "?source_base_uri=https://example.edu/catalog/"
    )
    without_slash = _post_for_turtle(
        client, "?source_base_uri=https://example.edu/catalog"
    )
    assert _minted_subjects(
        without_slash, "https://example.edu/catalog"
    ) == _minted_subjects(with_slash, "https://example.edu/catalog")
    assert "catalog92005291" not in without_slash


# ---------------------------------------------------------------------------
# One record per request
#
# These routes convert one record and refuse anything else with a 413 (see the
# module docstring in app/routes/convert.py). Load testing with real Library of
# Congress records found a thousand-record upload stalling every endpoint for
# 9.5 s, because the transform runs on the event loop and production has a
# single worker.
# ---------------------------------------------------------------------------

BF_WORK = URIRef("http://id.loc.gov/ontologies/bibframe/Work")
BF_INSTANCE = URIRef("http://id.loc.gov/ontologies/bibframe/Instance")
BF_MAIN_TITLE = URIRef("http://id.loc.gov/ontologies/bibframe/mainTitle")


@pytest.mark.parametrize("path", ["/marc2xml", "/marc2bibframe"])
@pytest.mark.asyncio
async def test_multiple_binary_records_rejected(client, path):
    resp = client.post(
        path,
        headers={"X-User": "cataloger", "Content-Type": "application/marc"},
        content=MULTI_MARC_BYTES,
    )
    assert resp.status_code == 413
    assert "2 records" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_multiple_binary_records_rejected_via_multipart(client):
    resp = client.post(
        "/marc2xml",
        files={"file": ("multi.mrc", MULTI_MARC_BYTES, "application/marc")},
        headers={"X-User": "cataloger"},
    )
    assert resp.status_code == 413


@pytest.mark.asyncio
async def test_marcxml_collection_of_several_rejected(client):
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=MARCXML_TWO_RECORDS,
    )
    assert resp.status_code == 413
    assert "2 records" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_namespace_prefixed_collection_is_counted(client):
    """A byte scan for b"<record" would miss these and let the batch through."""
    prefixed = (
        MARCXML_TWO_RECORDS.replace(b"<record", b"<marc:record")
        .replace(b"</record>", b"</marc:record>")
        .replace(
            b'<collection xmlns="http://www.loc.gov/MARC21/slim">',
            b'<marc:collection xmlns:marc="http://www.loc.gov/MARC21/slim">',
        )
        .replace(b"</collection>", b"</marc:collection>")
    )

    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=prefixed,
    )
    assert resp.status_code == 413
    assert "2 records" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_multiple_records_without_control_numbers_rejected(client):
    """The no-001 path still counts, though the records get synthesized ids."""
    records = []
    for title in ("Title A", "Title B"):
        record = Record()
        record.add_field(
            Field(
                tag="245",
                indicators=Indicators("1", "0"),
                subfields=[Subfield("a", title)],
            )
        )
        records.append(record.as_marc())

    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/marc"},
        content=b"".join(records),
    )
    assert resp.status_code == 413


@pytest.mark.asyncio
async def test_bare_record_without_a_collection_wrapper_converts(client):
    """A single <record> with no <collection> around it is still one record."""
    bare = (
        b'<record xmlns="http://www.loc.gov/MARC21/slim">'
        b"<leader>01142cam a2200301 a 4500</leader>"
        b'<controlfield tag="001">999</controlfield>'
        b'<datafield tag="245" ind1="1" ind2="0">'
        b'<subfield code="a">Bare record /</subfield>'
        b"</datafield></record>"
    )
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=bare,
    )
    assert resp.status_code == 200
    graph = Graph()
    graph.parse(data=resp.text, format="json-ld")
    assert (
        URIRef(f"{DEFAULT_BASE_URI}999#Work"),
        RDF.type,
        BF_WORK,
    ) in graph


# ---------------------------------------------------------------------------
# Byte limit
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/marc2xml", "/marc2bibframe"])
@pytest.mark.asyncio
async def test_oversized_body_rejected(client, monkeypatch, path):
    """Patched rather than sending a real megabyte, to keep the suite quick."""
    monkeypatch.setattr(convert, "MAX_CONVERT_BYTES", 10)
    resp = client.post(
        path,
        headers={"X-User": "cataloger", "Content-Type": "application/marc"},
        content=MARC_BYTES,
    )
    assert resp.status_code == 413
    assert "at most 10" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_oversized_body_rejected_before_it_is_read(client, monkeypatch):
    """TestClient sets Content-Length, so the pre-read check fires first.

    Distinguished from the post-read check by its wording: this one quotes the
    declared length rather than the number of bytes actually read.
    """
    monkeypatch.setattr(convert, "MAX_CONVERT_BYTES", 10)
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=MARCXML,
    )
    assert resp.status_code == 413
    assert f"Body is {len(MARCXML)} bytes" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Byte order mark
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_marcxml_with_a_utf8_bom_converts(client):
    """A BOM used to send valid MARCXML down the binary MARC path.

    Windows editors add one invisibly, and bytes.lstrip() does not remove it, so
    the "starts with '<'" sniff saw EF BB BF and guessed wrong. Found by load
    testing a real LC record saved as MARCXML on Windows.
    """
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=b"\xef\xbb\xbf" + MARCXML,
    )
    assert resp.status_code == 200

    # Asserted on content rather than by diffing against a BOM-less response:
    # the transform stamps bf:date with the current second, so two requests are
    # not comparable. A Work and a title prove it was read as MARCXML, which is
    # the whole point -- read as binary MARC it was a 422.
    graph = Graph().parse(data=resp.text, format="json-ld")
    assert (URIRef(f"{DEFAULT_BASE_URI}92005291#Work"), RDF.type, BF_WORK) in graph
    assert "Getting started with Marc" in "".join(
        str(o) for o in graph.objects(predicate=BF_MAIN_TITLE)
    )


@pytest.mark.asyncio
async def test_marcxml_with_a_bom_converts_via_multipart(client):
    resp = client.post(
        "/marc2bibframe",
        files={"file": ("bom.xml", b"\xef\xbb\xbf" + MARCXML, "application/xml")},
        headers={"X-User": "cataloger"},
    )
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# Input the converter does not expect
#
# All three were found by a colleague exercising the running API, and all three
# were introduced with the single-record guard and source_base_uri.
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_xml_comment_does_not_break_the_record_count(client):
    """ILS exports routinely carry a comment, and it used to be a 500.

    iter() yields comments and processing instructions as well as elements, and
    etree.QName() raises on those, so counting records tripped over the note.
    """
    with_comment = MARCXML.replace(
        b"<record>", b"<!-- exported by ILS on 2026-10-01 -->\n  <record>", 1
    )
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=with_comment,
    )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_processing_instruction_does_not_break_the_record_count(client):
    with_pi = MARCXML.replace(b"<record>", b"<?sort alpha?>\n  <record>", 1)
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=with_pi,
    )
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_collection_with_no_records_is_422_not_413(client):
    """An empty file is not a batch, so it must not be told to use one."""
    empty = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<collection xmlns="http://www.loc.gov/MARC21/slim"></collection>'
    )
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=empty,
    )
    assert resp.status_code == 422
    assert resp.json()["detail"].startswith("No MARC record found.")


@pytest.mark.parametrize(
    "base",
    [
        "",
        "not a uri",
        "ftp://example.edu/",
        "https://",
        "/catalog/",
        "example.edu",
        "urn:",
        "urn::",
    ],
)
@pytest.mark.asyncio
async def test_source_base_uri_must_be_an_http_uri(client, base):
    """Unchecked, these produced wrong data or a 500 rather than an error.

    An empty base minted a relative "/92005291#Work", and a value with a space
    got as far as serialization before rdflib refused it.
    """
    resp = client.post(
        f"/marc2bibframe?source_base_uri={base}",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=MARCXML,
    )
    assert resp.status_code == 422
    assert "source_base_uri must be an http(s) URI" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_source_base_uri_is_validated_before_the_body_is_converted(client):
    """A bad parameter should not cost a transform, so it is checked first."""
    resp = client.post(
        "/marc2bibframe?source_base_uri=not+a+uri",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=b"this is not xml at all",
    )
    assert resp.status_code == 422
    assert "source_base_uri" in resp.json()["detail"]


# ---------------------------------------------------------------------------
# Review round two: input that reached rdflib, or the wrong guard
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "base",
    [
        "http://example.edu/a b/",
        "http://example.edu/a|b/",
        'http://example.edu/a"b/',
        "http://example.edu/a{b}/",
        "http://example.edu/a^b/",
    ],
)
@pytest.mark.parametrize("accept", ["text/turtle", "application/ld+json"])
@pytest.mark.asyncio
async def test_base_uri_with_characters_rdflib_rejects(client, base, accept):
    """Checking scheme and host was not enough.

    rdflib refuses these at serialization: a 500 for turtle and N-Triples, and
    for JSON-LD a 200 carrying malformed URIs, which is worse.
    """
    resp = client.post(
        f"/marc2bibframe?source_base_uri={base}",
        headers={
            "X-User": "cataloger",
            "Content-Type": "application/xml",
            "Accept": accept,
        },
        content=MARCXML,
    )
    assert resp.status_code == 422
    assert "cannot appear in a URI" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_base_uri_with_a_fragment_is_rejected(client):
    """The transform appends its own #fragment, so a base carrying one minted
    http://example.edu/rec#92005291#Work: two fragments, and rdflib serialized
    it without complaint."""
    resp = client.post(
        "/marc2bibframe?source_base_uri=http://example.edu/rec%23",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=MARCXML,
    )
    assert resp.status_code == 422
    assert "fragment" in resp.json()["detail"]


def _record_with(subfield_value: str) -> bytes:
    record = Record()
    record.add_field(Field(tag="001", data="1"))
    record.add_field(
        Field(
            tag="245",
            indicators=Indicators("1", "0"),
            subfields=[Subfield("a", subfield_value)],
        )
    )
    return record.as_marc()


@pytest.mark.parametrize("path", ["/marc2xml", "/marc2bibframe"])
@pytest.mark.asyncio
async def test_control_character_in_subfield_is_422_not_500(client, path):
    """marc_to_marcxml copies subfield data through verbatim, so a control
    character makes the MARCXML unparseable. /marc2xml used to 500 on it."""
    resp = client.post(
        path,
        headers={"X-User": "cataloger", "Content-Type": "application/marc"},
        content=_record_with("Test\x0ctitle"),
    )
    assert resp.status_code == 422


@pytest.mark.parametrize("path", ["/marc2xml", "/marc2bibframe"])
@pytest.mark.asyncio
async def test_record_terminator_in_subfield_is_not_reported_as_a_batch(client, path):
    """0x1D can appear in subfield data, and counting those bytes read a single
    record as two, refusing it with "Received 2 records... use a batch workflow".

    pymarc reads it as the one record it is. The request is still refused, since
    0x1D is not a legal XML character so the MARCXML cannot be parsed, but now
    for the real reason.
    """
    resp = client.post(
        path,
        headers={"X-User": "cataloger", "Content-Type": "application/marc"},
        content=_record_with("Test\x1dtitle"),
    )
    assert resp.status_code == 422
    assert "XML" in resp.json()["detail"]
    assert "records" not in resp.json()["detail"]


@pytest.mark.asyncio
async def test_non_marc_xml_with_record_elements_is_rejected(client):
    """An OAI-PMH <record> matched on localname alone and returned an empty graph."""
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=(
            b'<record xmlns="http://www.openarchives.org/OAI/2.0/"><header/></record>'
        ),
    )
    assert resp.status_code == 422
    assert "No MARC record found" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_namespaceless_marcxml_is_rejected(client):
    """The transform only recognizes records in the MARCXML namespace, so this
    used to convert to an empty graph and return 200."""
    resp = client.post(
        "/marc2bibframe",
        headers={"X-User": "cataloger", "Content-Type": "application/xml"},
        content=b"<collection><record><leader>x</leader></record></collection>",
    )
    assert resp.status_code == 422


@pytest.mark.parametrize(
    "accept,expected",
    [
        ("TEXT/TURTLE", "text/turtle"),
        ("Application/LD+JSON", "application/ld+json"),
        ("text/*", "text/turtle"),
        ("application/*", "application/ld+json"),
        ("*", "application/ld+json"),
    ],
)
@pytest.mark.asyncio
async def test_accept_casing_and_subtype_wildcards(client, accept, expected):
    """RFC 9110 makes media types case-insensitive, and a subtype wildcard
    should take the first thing offered of that type."""
    resp = client.post(
        "/marc2bibframe",
        headers={
            "X-User": "cataloger",
            "Content-Type": "application/xml",
            "Accept": accept,
        },
        content=MARCXML,
    )
    assert resp.status_code == 200
    assert expected in resp.headers["content-type"]
