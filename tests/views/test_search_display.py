"""Tests for the metadata shown in a search result preview."""

from bluecore_models.models import Hub, Instance, Work

from bluecore_api.app.views.search_display import result_preview
from bluecore_api.schemas.bibframe import CURRENT_CONTEXT


def test_result_preview_uses_only_populated_search_fields():
    contributor = "http://id.loc.gov/authorities/names/n1"
    language = "http://id.loc.gov/vocabulary/languages/eng"
    work = Work(
        uri="http://localhost/works/w",
        data={
            "@context": CURRENT_CONTEXT,
            "@id": "http://localhost/works/w",
            "@type": ["Work", "StillImage"],
            "title": [
                {"@type": "VariantTitle", "mainTitle": "Wizard & glass"},
                {"@type": "Title", "mainTitle": "Wizard and glass"},
            ],
            "contribution": [{"agent": [{"@id": contributor}]}],
            "subject": [{"rdfs:label": "Photography"}, {"rdfs:label": "History"}],
            "genreForm": [{"rdfs:label": "Photograph"}],
            "language": [{"@id": language}],
            "note": [{"rdfs:label": "Not part of the preview"}],
        },
    )
    result = result_preview(work, {contributor: "Example, Alex", language: "English"})

    assert result["title"] == "Wizard and glass"
    assert {
        field["label"]: [value["text"] for value in field["values"]]
        for field in result["fields"]
    } == {
        "Title": ["Wizard and glass"],
        "Other titles": ["Wizard & glass"],
        "Type": ["Work", "Still Image"],
        "Contribution": ["Example, Alex"],
        "Subject": ["Photography", "History"],
        "Genre": ["Photograph"],
        "Language": ["English"],
    }


def test_result_preview_falls_back_to_access_point():
    hub = Hub(
        uri="http://localhost/hubs/h",
        data={
            "@context": CURRENT_CONTEXT,
            "@id": "http://localhost/hubs/h",
            "bflc:aap": "King, Stephen. Dark tower",
            "language": [],
            "contribution": [{}],
        },
    )
    result = result_preview(hub, {})

    assert result["title"] == "King, Stephen. Dark tower"
    assert result["fields"] == []


def test_result_preview_uses_uri_tail_when_no_title_is_available():
    instance = Instance(
        uri="http://localhost/instances/i",
        data={"@context": CURRENT_CONTEXT, "@id": "http://localhost/instances/i"},
    )
    assert result_preview(instance, {})["title"] == "i"
