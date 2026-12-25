"""What a paired phone's device token may reach: only the routes on the allow-list.

Walks every route the app serves, so a route added later is refused to phones until
it's put on ``auth.DEVICE_ROUTES`` on purpose.
"""

import re

import pytest
from httpx import ASGITransport, AsyncClient
from starlette.routing import Route

from brn_daemon import main as main_mod
from brn_daemon.auth import DEVICE_ROUTES, PUBLIC_PATHS, device_may_call
from brn_daemon.config import ProviderConfig, load_config, save_config
from brn_daemon.db import init_db
from brn_daemon.repository import create_device
from brn_daemon.routes import connection_info


def _concrete(path: str) -> str:
    """A route path with each {parameter} filled in."""
    return re.sub(r"\{[^}]+\}", "1", path)


def _endpoints(app) -> list[tuple[str, str]]:
    """Every (method, path) the app serves: the API (from its OpenAPI schema, which
    lists every included router's routes) plus the docs pages."""
    found = {
        (method.upper(), _concrete(path))
        for path, operations in app.openapi()["paths"].items()
        for method in operations
        if method != "parameters"
    }
    found |= {
        (method, route.path)
        for route in app.routes
        if isinstance(route, Route) and route.methods
        for method in route.methods
        if method not in ("HEAD", "OPTIONS")
    }
    return sorted(found)


@pytest.fixture
async def phone(tmp_home):
    """(app, client, auth header) for a paired phone calling over the LAN."""
    await init_db()
    app = main_mod.create_app()
    app.state.context.api_token = "master-token"
    _id, token = await create_device("phone")
    transport = ASGITransport(app=app, client=("192.168.1.50", 5555))
    async with AsyncClient(transport=transport, base_url="http://t") as client:
        yield app, client, {"Authorization": f"Bearer {token}"}


async def test_device_token_is_refused_everywhere_off_the_allow_list(phone):
    app, client, auth = phone
    refused = [
        (m, p) for m, p in _endpoints(app) if p not in PUBLIC_PATHS and not device_may_call(m, p)
    ]
    assert refused, "expected desktop-only routes"
    for method, path in refused:
        resp = await client.request(method, path, headers=auth)
        assert resp.status_code == 403, f"{method} {path} answered {resp.status_code} to a phone"


def test_every_allowed_route_exists():
    """The allow-list names real routes (catches typos and removed routes)."""
    endpoints = _endpoints(main_mod.create_app())
    for method, pattern in DEVICE_ROUTES:
        assert any(m == method and pattern.fullmatch(p) for m, p in endpoints), (
            f"{method} {pattern.pattern} matches no route"
        )


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/plugins"),
        ("POST", "/plugins"),
        ("GET", "/logs"),
        ("PUT", "/settings"),
        ("GET", "/devices"),
        ("POST", "/data/delete-all"),
    ],
)
def test_desktop_only_routes_are_off_the_list(method, path):
    assert not device_may_call(method, path)


async def test_device_token_reaches_the_phone_routes(phone):
    _app, client, auth = phone
    assert (await client.get("/captures?date=2026-01-01", headers=auth)).status_code == 200
    assert (await client.get("/instructions", headers=auth)).status_code == 200
    assert (await client.get("/ingest/notes", headers=auth)).status_code == 200


async def test_settings_hide_provider_headers_from_a_phone(phone):
    app, client, auth = phone
    cfg = load_config()
    cfg.chat_provider = ProviderConfig(
        type="openai",
        base_url="https://proxy.example",
        model="m",
        extra_headers={"X-Api-Key": "secret"},
    )
    save_config(cfg)

    from_phone = (await client.get("/settings", headers=auth)).json()
    assert from_phone["chat_provider"]["extra_headers"] == {}
    assert from_phone["chat_provider"]["model"] == "m"

    desktop = ASGITransport(app=app)  # loopback
    async with AsyncClient(transport=desktop, base_url="http://t") as c:
        from_desktop = (
            await c.get("/settings", headers={"Authorization": "Bearer master-token"})
        ).json()
    assert from_desktop["chat_provider"]["extra_headers"] == {"X-Api-Key": "secret"}


async def test_refuses_to_serve_the_network_without_a_token(tmp_home, monkeypatch):
    monkeypatch.setattr(main_mod, "load_or_create_token", lambda: "")
    monkeypatch.setattr(connection_info, "BOUND_HOST", "0.0.0.0")
    app = main_mod.create_app()
    with pytest.raises(RuntimeError, match="refusing to start"):
        async with main_mod.lifespan(app):
            pass
