"""Build a compact preview from the same BIBFRAME fields as the record page."""

from typing import NotRequired, TypedDict

from bluecore_models.models import ResourceBase

from bluecore_api.app.views import fields, model, nodes

PREVIEW_FIELDS = (
    ("title", "Title"),
    (fields.VARIANT_TITLE_KEY, "Other titles"),
    ("@type", "Type"),
    ("contribution", "Contribution"),
    ("subject", "Subject"),
    ("genreForm", "Genre"),
    ("language", "Language"),
)


class PreviewField(TypedDict):
    label: str
    values: list[dict[str, object]]


class ResultPreview(TypedDict):
    uri: str
    title: str
    fields: list[PreviewField]
    href: NotRequired[str]


def result_preview(record: ResourceBase, label_map: dict[str, str]) -> ResultPreview:
    resource = model.as_model(record)
    preview: list[PreviewField] = []
    title = ""
    if resource is not None:
        title = fields.title_of(resource).strip()
        for key, label in PREVIEW_FIELDS:
            if key == "@type":
                values = fields.extra_types(resource, frozenset())
            else:
                field = fields.build_field(label, key, resource, label_map)
                values = field["values"] if field else []
            if isinstance(values, list):
                visible = [value for value in values if str(value["text"]).strip()]
                if visible:
                    preview.append({"label": label, "values": visible})
    return {
        "uri": record.uri,
        "title": title or nodes.id_tail(record.uri or "") or "Untitled resource",
        "fields": preview,
    }
