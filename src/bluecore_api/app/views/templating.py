"""Shared Jinja2 templating setup for the HTML views.

Templates reference absolute URLs built from:
`TEMPLATES_DIR` `BLUECORE_URL`, `MARVA_BASE_URL`, `SINOPIA_BASE_URL`,
`KEYCLOAK_EXTERNAL_URL`, `KEYCLOAK_CLIENT_ID`.
These values are exposed as Jinja globals so every template can use them.
"""

import os
from pathlib import Path

from fastapi.templating import Jinja2Templates

BLUECORE_URL = os.environ.get("BLUECORE_URL", "https://bcld.info/")
MARVA_BASE_URL = os.environ.get("MARVA_BASE_URL", "https://dev.bcld.info/marva/")
SINOPIA_BASE_URL = os.environ.get("SINOPIA_BASE_URL", "https://dev.bcld.info/sinopia/")
KEYCLOAK_EXTERNAL_URL = os.environ.get(
    "KEYCLOAK_EXTERNAL_URL", "http://localhost/keycloak"
).rstrip("/")
KEYCLOAK_CLIENT_ID = os.environ.get("API_KEYCLOAK_CLIENT_ID", "bluecore_api")

HEADER_FOOTER_SCRIPT = os.environ.get(
    "BLUECORE_HEADER_FOOTER_SCRIPT", "/assets/bluecore/bluecore-header-footer.js"
)
SEARCH_LOGOUT_URL = os.environ.get(
    "BLUECORE_SEARCH_LOGOUT_URL", "/workflows/api/v2/auth/logout"
)

TEMPLATES_DIR = os.path.join(os.path.dirname(__file__), "templates")
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"


def static_asset_version(path: str) -> int:
    """Refresh asset URLs when their files change, including in dev."""
    return (STATIC_DIR / path).stat().st_mtime_ns


templates = Jinja2Templates(directory=TEMPLATES_DIR)
templates.env.globals["static_asset_version"] = static_asset_version  # ty: ignore[invalid-assignment]
templates.env.globals["BLUECORE_URL"] = BLUECORE_URL  # ty: ignore[invalid-assignment]
templates.env.globals["MARVA_BASE_URL"] = MARVA_BASE_URL  # ty: ignore[invalid-assignment]
templates.env.globals["SINOPIA_BASE_URL"] = SINOPIA_BASE_URL  # ty: ignore[invalid-assignment]
templates.env.globals["KEYCLOAK_EXTERNAL_URL"] = KEYCLOAK_EXTERNAL_URL  # ty: ignore[invalid-assignment]
templates.env.globals["KEYCLOAK_CLIENT_ID"] = KEYCLOAK_CLIENT_ID  # ty: ignore[invalid-assignment]
templates.env.globals["HEADER_FOOTER_SCRIPT"] = HEADER_FOOTER_SCRIPT  # ty: ignore[invalid-assignment]
templates.env.globals["SEARCH_LOGOUT_URL"] = SEARCH_LOGOUT_URL  # ty: ignore[invalid-assignment]
