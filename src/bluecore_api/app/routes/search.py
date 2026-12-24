import os
import re
import unicodedata
from enum import StrEnum
from math import ceil
from typing import Literal
from urllib.parse import urlencode

from bluecore_models.models import (
    OtherResource,
    Profile,
    ResourceBase,
)
from bluecore_models.utils.search import normalize_symbols
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import ColumnElement, Select, and_, func, literal, or_, select
from sqlalchemy.orm import Session, noload, object_session

from bluecore_api.app.utils.jsonld import with_context
from bluecore_api.app.utils.profile_versions import with_version_uri
from bluecore_api.app.views import nodes
from bluecore_api.app.views.search_display import result_preview
from bluecore_api.app.views.templating import templates
from bluecore_api.app.views.vocabulary import labels_for_uris
from bluecore_api.constants import (
    DEFAULT_SEARCH_PAGE_LENGTH,
    SearchScope,
    SearchType,
)
from bluecore_api.database import get_db
from bluecore_api.schemas.schemas import (
    SearchProfileResultSchema,
    SearchResultSchema,
)

BLUECORE_URL: str = os.environ.get("BLUECORE_URL", "https://bcld.info/")

endpoints = APIRouter()

QUOTED_PHRASE = re.compile(r'"([^"]*)"')
# A ':' between two terms, as in "bluecore:bf2:Work", but not the one in "://".
TERM_COLON = re.compile(r":(?!//)")
# A run of text, and whether a '*' wildcard follows it.
WILDCARD_PIECE = re.compile(r"([^*]+)(\*?)")
WORD_CHARACTER = re.compile(r"\w")
# Characters to_tsquery reads as syntax rather than text. '*' is handled as the
# wildcard before anything is escaped, and '"' never reaches to_tsquery.
TSQUERY_SYNTAX = frozenset("&|!()<>:'\\")


def _separate_symbols(text: str) -> str:
    """
    Turn non-ASCII punctuation, symbols and fractions into spaces.

    unaccent runs after format_query, in SQL, and rewrites some of these into
    tsquery syntax: « becomes <<, © becomes (C), ½ becomes " 1/2". A backslash
    can't escape a character that turns into two, so they are dropped instead.
    The text parser discards them when it indexes a document anyway.
    """
    return "".join(
        " " if not ch.isascii() and _is_symbol(unicodedata.category(ch)) else ch
        for ch in text
    )


def _is_symbol(category: str) -> bool:
    """Punctuation, a symbol, or a number that isn't a digit (½, ⑴)."""
    return category[0] in "PS" or category == "No"


def _escape(text: str) -> str:
    """
    Backslash escape text so to_tsquery reads it as a single operand.

    Non-ASCII letters are escaped too: unaccent rewrites a few of them into
    syntax, ʻ into ', and leaves the backslash in front of what it produces.
    Escaping any other letter is harmless.
    """
    return "".join(
        "\\" + ch
        if ch in TSQUERY_SYNTAX
        or not ch.isascii()
        and unicodedata.category(ch).startswith("L")
        else ch
        for ch in text
    )


def _terms(word: str) -> list[str]:
    """
    The tsquery operands for one whitespace-free word.

    A '*' marks the text before it as a prefix ("worl*" -> "worl:*") and splits
    the word there, so "inval*wildcard" is two terms. A piece with no letter or
    digit in it, a bare "&" or "<->", is dropped: the document side holds no
    token for it, so in a phrase it would be a gap the index can never match.
    """
    return [
        _escape(piece) + (":*" if wildcard else "")
        for piece, wildcard in WILDCARD_PIECE.findall(word)
        if WORD_CHARACTER.search(piece)
    ]


def format_query(query: str) -> str:
    """
    Format a user query as to_tsquery input.

    Query syntax:
        - "double quotes" search for a phrase: its terms are joined with <->.
        - '|' outside a phrase is OR.
        - '*' after a term is a prefix search ("worl*" -> "worl:*"). A '*' with
          nothing before it is dropped.
        - ':' outside a phrase separates terms, except in "://".
        - Anything else separated by spaces is ANDed.

    Every other tsquery operator, '&', '!', '(', ')', '<->', is literal text.
    It is escaped when it sits inside a word ("AT&T"), and dropped when it
    stands alone ("fish & chips"), because the document side holds no token
    for it. The result is always valid to_tsquery syntax.

    Known limitations:
        - The asterisk (*) character cannot be used as literal value of a query string.
        - '!' and '(' ')' are not NOT or grouping.
    """

    # Each item is an operand, or None for an OR between two of them.
    items: list[str | None] = []
    for index, segment in enumerate(QUOTED_PHRASE.split(_separate_symbols(query))):
        if index % 2:
            phrase = [term for word in segment.split() for term in _terms(word)]
            if phrase:
                items.append(" <-> ".join(phrase))
            continue
        for position, alternative in enumerate(segment.replace('"', " ").split("|")):
            if position:
                items.append(None)
            items.extend(
                term
                for word in alternative.split()
                for part in TERM_COLON.split(word)
                for term in _terms(part)
            )

    formatted = ""
    pending_or = False
    for item in items:
        if item is None:
            pending_or = bool(formatted)
        else:
            if formatted:
                formatted += " | " if pending_or else " & "
            formatted += item
            pending_or = False
    return formatted


def search_tsquery(q: str):
    """
    Build the tsquery for a raw user query, or None if it is empty.

    normalize_symbols -> format_query -> unaccent -> to_tsquery

    normalize_symbols has to see raw input, before format_query inserts tsquery
    operators. It emits space padded sentinels, and a space introduced after the
    operators are in place would sit between two terms with nothing joining
    them, which to_tsquery rejects.

    unaccent stays on the SQL side.
    """
    formatted = format_query(normalize_symbols(q))
    if not formatted:
        return None
    lang = "simple" if "<->" in formatted else "english"
    return func.to_tsquery(lang, func.unaccent(formatted))


def get_types(type: SearchType) -> list[SearchType]:
    """Return a list of types based on the input type."""
    if type == SearchType.ALL:
        return [SearchType.WORKS, SearchType.INSTANCES, SearchType.HUBS]
    else:
        # fastapi should throw an error if the type is not recognized SearchType before getting here
        return [type]


# Each scope points directly to its indexed model column. Any future scopes
# only needs another enum value, indexed column, and entry here.
SEARCH_VECTORS = {
    SearchScope.ALL: ResourceBase.data_vector,
    SearchScope.TITLE: ResourceBase.title_vector,
}


def apply_resource_search(
    stmt: Select, q: str, scope: SearchScope
) -> tuple[Select, bool]:
    """Apply the chosen field scope and a stable relevance order to a query.
    The Identifier scope does an exact identifier lookup with the search text.

    The boolean tells callers whether there was search text, so they can build
    links without repeating the matching logic.
    """
    if scope == SearchScope.IDENTIFIER:
        if not q.strip():
            return stmt.order_by(ResourceBase.id), False
        stmt = stmt.where(identifier_match(q))
        return stmt.order_by(ResourceBase.id), True

    search_query = search_tsquery(q)
    if search_query is None:
        return stmt.order_by(ResourceBase.id), False

    search_vector = SEARCH_VECTORS[scope]
    # Break ties on rank with the primary key so equally-ranked results keep a
    # stable, repeatable order across identical searches.
    stmt = stmt.where(search_query.op("@@")(search_vector)).order_by(
        func.ts_rank(search_vector, search_query).desc(),
        ResourceBase.id,
    )
    return stmt, True


# The only identifier schemes that are indexed. A prefix from this list (like
# "isbn:") limits an identifier search to that one scheme.
IDENTIFIER_SCHEMES = ["isbn", "issn", "lccn", "doi"]


def identifier_match(identifier: str) -> ColumnElement[bool]:
    """Build the condition that finds records with the identifier a user typed.
    The text is cleaned up inside the query by the same database function that
    fills the identifiers column, so what a user types lines up with what is stored.

    - "isbn:9780140449112" only matches ISBNs
    - "9780140449112" matches that value as an ISBN, ISSN, LCCN or DOI
    """
    identifier = identifier.strip()
    prefix, colon, value = identifier.partition(":")
    scheme = prefix.strip().lower()

    if colon and scheme in IDENTIFIER_SCHEMES:
        cleaned_values = func.bluecore_identifier_values(scheme, value)
        # Put the scheme back in front of each cleaned value
        # ("isbn:9780140449112"), because only those match this one scheme
        cleaned_value = func.unnest(cleaned_values).column_valued("cleaned_value")
        prefixed_values = select(literal(f"{scheme}:") + cleaned_value)
        # Postgres can't see inside the prefixed values when it plans the query,
        # so it would scan the whole table. Matching the plain values too lets
        # it use the index; the prefixed ones then keep only this scheme.
        return and_(
            ResourceBase.identifiers.overlap(cleaned_values),
            ResourceBase.identifiers.overlap(
                func.array(prefixed_values.scalar_subquery())
            ),
        )

    # No prefix: clean up the text as each scheme would, and match the values
    # that are stored without a scheme
    return or_(
        *(
            ResourceBase.identifiers.overlap(
                func.bluecore_identifier_values(each_scheme, identifier)
            )
            for each_scheme in IDENTIFIER_SCHEMES
        )
    )


def search_params(
    q: str, type: SearchType, scope: SearchScope, has_search_query: bool
) -> dict[str, str]:
    """The parameters a next/prev link needs to repeat the current search.
    Both endpoints build their links here, so the two cannot drift apart.
    """
    params: dict[str, str] = {}
    if has_search_query:
        params["q"] = q
    params["type"] = str(type)
    if scope != SearchScope.ALL:
        params["scope"] = str(scope)
    return params


def generate_links(
    verb: str, slice_size: int, limit: int, offset: int, query: str = ""
) -> dict[str, str | None]:
    """
    NOTE: Current Paging strategy used by Sinopia
    """
    bluecore_url = BLUECORE_URL.rstrip("/")
    ret: dict[str, str | None] = {
        "first": f"{bluecore_url}/api/{verb}/?limit={limit}&offset=0{query}"
    }
    if offset > 0:
        ret["prev"] = (
            f"{bluecore_url}/api/{verb}/?limit={limit}&offset={max([offset - limit, 0])}{query}"
        )
    if not slice_size < limit:
        ret["next"] = (
            f"{bluecore_url}/api/{verb}/?limit={limit}&offset={limit + offset}{query}"
        )
    return ret


# Borrowed from https://github.com/uriyyo/fastapi-pagination/blob/main/fastapi_pagination/ext/sqlalchemy.py
def create_count_query(
    query: Select[tuple[ResourceBase]] | Select[Profile] | Select[tuple[OtherResource]],
):
    query = query.order_by(None).options(noload("*"))

    return query.with_only_columns(
        func.count(),
        maintain_column_froms=True,
    )


@endpoints.get(
    "/search/",
    response_model=SearchResultSchema,
    response_model_exclude_none=True,
    operation_id="search",
)
def search(
    db: Session = Depends(get_db),
    limit: int = Query(DEFAULT_SEARCH_PAGE_LENGTH, ge=0, le=100),
    offset: int = 0,
    q: str = "",
    type: SearchType = SearchType.ALL,
    scope: SearchScope = SearchScope.ALL,
) -> dict[str, object]:
    """
    Search for Works, Instances and Hubs.
    With `scope=identifier`, `q` is an exact identifier lookup instead:
        `isbn:9780140449112` searches ISBNs only, `9780140449112` searches ISBNs,
        ISSNs, LCCNs and DOIs. Spaces, hyphens and letter case don't matter.
    It transforms the query string to be compatible with PostgreSQL full-text search.
    It supports phrase search using double quotes.
    If the query contains a phrase in double quotes, it will use "simple" language for
        the full-text search to preserve the order of the words in the phrase.
        Stop words will not be ignored and stemming will not be applied in this mode.
    Otherwise, it will use "english" language for the full-text search.
    """
    stmt = select(ResourceBase).where(ResourceBase.type.in_(get_types(type)))
    stmt, has_search_query = apply_resource_search(stmt, q, scope)
    links_query = f"&{urlencode(search_params(q, type, scope, has_search_query))}"
    count_query = create_count_query(stmt)
    total = db.scalar(count_query)
    stmt = stmt.offset(offset).limit(limit)
    results = db.execute(stmt).scalars().all()
    for result in results:
        with_context(result.data)
    links = generate_links(
        verb="search",
        slice_size=len(results),
        limit=limit,
        offset=offset,
        query=links_query,
    )
    return {
        "results": results,
        "links": links,
        "total": total,
    }


class SearchSort(StrEnum):
    RELEVANCE = "relevance"
    NEWEST = "newest"
    OLDEST = "oldest"


def _html_search_query(
    stmt: Select, q: str, type: SearchType, scope: SearchScope, sort: SearchSort
) -> tuple[Select, bool]:
    stmt = stmt.where(ResourceBase.type.in_(get_types(type)))
    stmt, has_search_query = apply_resource_search(stmt, q, scope)
    if sort != SearchSort.RELEVANCE:
        date_order = (
            ResourceBase.created_at.desc()
            if sort == SearchSort.NEWEST
            else ResourceBase.created_at.asc()
        )
        stmt = stmt.order_by(None).order_by(date_order.nulls_last(), ResourceBase.id)
    return stmt, has_search_query


def _record_link(
    request: Request,
    kind: str,
    uuid: object,
    uri: str,
    params: dict[str, str | int],
    position: int,
) -> str:
    if uuid is None:
        return uri
    name = kind.removesuffix("s")
    path = request.url_for(f"read_{name}", **{f"{name}_uuid": f"{uuid}.html"}).path
    return f"{path}?{urlencode({**params, 'position': position})}"


def record_search_context(record: ResourceBase, request: Request) -> dict[str, object]:
    """Recover search navigation using the same order as the result list."""
    query = request.query_params
    q = query.get("q", "")
    if not q.strip() or "position" not in query:
        return {}
    try:
        kind = SearchType(query.get("type", SearchType.ALL))
        scope = SearchScope(query.get("scope", SearchScope.ALL))
        sort = SearchSort(query.get("sort", SearchSort.RELEVANCE))
        limit = int(query["limit"])
        offset = int(query["offset"])
        position = int(query["position"])
    except (KeyError, ValueError):
        return {}
    if not 1 <= limit <= 100 or not 0 <= offset < position <= offset + limit:
        return {}
    if position >= 2**63 - 1:
        return {}

    params: dict[str, str | int] = {
        "q": q,
        "type": kind,
        "scope": scope,
        "sort": sort,
        "limit": limit,
        "offset": offset,
    }
    results_params = params.copy()
    if query.get("search_expanded") == "all":
        params["search_expanded"] = "all"
        results_params["expand"] = "all"
    results_path = request.url_for("search_html").path
    pager: dict[str, str | int] = {
        "results_url": f"{results_path}?{urlencode(results_params)}"
    }
    context: dict[str, object] = {
        "search_q": q,
        "search_type": kind,
        "search_scope": scope,
        "sort": sort,
        "limit": limit,
        "record_pagination": pager,
    }
    db = object_session(record)
    if db is None:
        return context
    stmt, has_search_query = _html_search_query(
        select(
            ResourceBase.id,
            ResourceBase.type,
            ResourceBase.uuid,
            ResourceBase.uri,
            func.count().over().label("total"),
        ),
        q,
        kind,
        scope,
        sort,
    )
    if not has_search_query:
        return context

    start = max(0, position - 2)
    rows = db.execute(stmt.offset(start).limit(position + 1 - start)).all()
    index = position - 1 - start
    if index >= len(rows) or rows[index].id != record.id:
        # Results may have moved since the list was loaded.
        return context

    pager["position"] = position
    pager["total"] = rows[index].total
    for delta, direction in ((-1, "prev_url"), (1, "next_url")):
        neighbor = index + delta
        if not 0 <= neighbor < len(rows):
            continue
        _, neighbor_kind, uuid, uri, _ = rows[neighbor]
        target = position + delta
        target_offset = offset
        if target <= offset:
            target_offset = max(0, offset - limit)
        elif target > offset + limit:
            target_offset = offset + limit
        pager[direction] = _record_link(
            request,
            neighbor_kind,
            uuid,
            uri,
            {**params, "offset": target_offset},
            target,
        )
    return context


@endpoints.get("/search/auth", response_class=HTMLResponse, include_in_schema=False)
def search_login(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "search_login.html",
        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
    )


@endpoints.get("/search", response_class=HTMLResponse, include_in_schema=False)
def search_html(
    request: Request,
    db: Session = Depends(get_db),
    limit: int = Query(DEFAULT_SEARCH_PAGE_LENGTH, ge=0, le=100),
    offset: int = Query(0, ge=0),
    q: str = "",
    type: SearchType = SearchType.ALL,
    scope: SearchScope = SearchScope.ALL,
    sort: SearchSort = SearchSort.RELEVANCE,
    expand: Literal["all"] | None = None,
) -> HTMLResponse:
    """Public HTML search, distinct from JSON GET /search/."""
    context = {
        "search_q": q,
        "search_type": str(type),
        "search_scope": str(scope),
    }
    if not q.strip():
        return templates.TemplateResponse(
            request, "search_results.html", {**context, "landing": True}
        )

    stmt, has_search_query = _html_search_query(
        select(ResourceBase), q, type, scope, sort
    )

    total = (db.scalar(create_count_query(stmt)) or 0) if has_search_query else 0
    results = (
        db.execute(stmt.offset(offset).limit(limit)).scalars().all()
        if total and limit
        else []
    )
    cited: set[str] = set()
    for result in results:
        with_context(result.data)
        nodes.referenced_uris(result.data, cited)
    cited.difference_update(record.uri for record in results)
    label_map = labels_for_uris(db, cited)

    # url_for includes the deployment's root path (e.g. /api).
    base = request.url_for("search_html").path
    params: dict[str, str | int] = {
        "q": q,
        "type": type,
        "scope": scope,
        "sort": sort,
        "limit": limit,
    }

    def page_url(new_offset: int, *, expand_all: bool = False) -> str:
        page_params = {**params, "offset": new_offset}
        if expand_all:
            page_params["expand"] = "all"
        return f"{base}?{urlencode(page_params)}"

    record_params = {**params, "offset": offset}
    if expand == "all":
        record_params["search_expanded"] = "all"
    previews = []
    for position, record in enumerate(results, offset + 1):
        preview = result_preview(record, label_map)
        preview["href"] = _record_link(
            request, record.type, record.uuid, record.uri, record_params, position
        )
        previews.append(preview)

    page_count = ceil(total / limit) if limit else 0
    current_page = offset // limit + 1 if limit else 1
    nearby_pages = range(
        max(1, current_page - 2), min(page_count, current_page + 2) + 1
    )
    page_numbers = sorted({1, page_count, *nearby_pages}) if page_count else []
    pagination = {
        "current": current_page,
        "pages": [(number, page_url((number - 1) * limit)) for number in page_numbers],
        "prev_url": page_url(min(max(0, offset - limit), (page_count - 1) * limit))
        if page_count and offset
        else None,
        "next_url": page_url(offset + limit)
        if limit and offset + limit < total
        else None,
    }

    return templates.TemplateResponse(
        request,
        "search_results.html",
        {
            **context,
            "remember_search": offset == 0 and has_search_query,
            "total": total,
            "results": previews,
            "sort": sort,
            "limit": limit,
            "offset": offset,
            "pagination": pagination,
            "expanded": expand == "all",
            "expand_url": page_url(offset, expand_all=True),
            "collapse_url": page_url(offset),
        },
    )


@endpoints.get(
    "/search/profile",
    response_model=SearchProfileResultSchema,
    response_model_exclude_none=True,
    operation_id="search_profile",
)
def search_profile(
    db: Session = Depends(get_db),
    q: str = "",
    limit: int = Query(DEFAULT_SEARCH_PAGE_LENGTH, ge=0, le=100),
    offset: int = 0,
    nested: Literal["include", "exclude"] = "include",
) -> dict[str, object]:
    """
    Search for profiles in the resource base.
    """
    stmt = select(Profile)
    if nested == "exclude":
        # is_nested is a correlated NOT EXISTS over profile_relations, so this
        # stays one statement and the count and paging below still work. The
        # self-nesting case is a CHECK constraint on that table, so there is
        # nothing to exclude for it here.
        stmt = stmt.where(~Profile.is_nested)

    search_query = search_tsquery(q)
    params: dict[str, str] = {}
    if search_query is not None:
        stmt = stmt.where(search_query.op("@@")(Profile.data_vector))
        params["q"] = q
    if nested == "exclude":
        params["nested"] = nested
    links_query = f"&{urlencode(params)}" if params else ""
    count_query = create_count_query(stmt)
    total = db.scalar(count_query)

    stmt = stmt.offset(offset).limit(limit)
    # One version query per profile, which is fine at a page of profiles.
    results = [with_version_uri(db, profile) for profile in db.execute(stmt).scalars()]
    links = generate_links(
        verb="search/profile",
        slice_size=len(results),
        limit=limit,
        offset=offset,
        query=links_query,
    )
    return {
        "results": results,
        "links": links,
        "total": total,
    }
