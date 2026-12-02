from httpx import ASGITransport, AsyncClient

from app.core.config import Settings, settings
from app.main import create_app


async def test_docs_use_self_hosted_swagger_assets(client: AsyncClient) -> None:
    response = await client.get("/docs")

    assert response.status_code == 200
    assert "/static/swagger-ui/swagger-ui-bundle.js" in response.text
    assert "/static/swagger-ui/swagger-ui.css" in response.text
    assert "cdn.jsdelivr.net" not in response.text


async def test_swagger_assets_are_served_locally(client: AsyncClient) -> None:
    bundle = await client.get("/static/swagger-ui/swagger-ui-bundle.js")
    stylesheet = await client.get("/static/swagger-ui/swagger-ui.css")
    source_map = await client.get("/static/swagger-ui/swagger-ui.css.map")

    assert bundle.status_code == 200
    assert "javascript" in bundle.headers["content-type"]
    assert stylesheet.status_code == 200
    assert "text/css" in stylesheet.headers["content-type"]
    assert source_map.status_code == 200
    assert '"version"' in source_map.text


async def test_chrome_devtools_workspace_probe_is_quiet(client: AsyncClient) -> None:
    response = await client.get("/.well-known/appspecific/com.chrome.devtools.json")

    assert response.status_code == 204
    assert response.headers["cache-control"] == "no-store"


async def test_openapi_schema_is_available(client: AsyncClient) -> None:
    response = await client.get(f"{settings.api_v1_prefix}/openapi.json")

    assert response.status_code == 200
    assert response.json()["info"]["title"] == settings.app_name


async def fetch(app, path: str):
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as probe:
        return await probe.get(path)


async def test_production_hides_docs_schema_and_swagger_assets(monkeypatch) -> None:
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "api_docs_enabled", None)
    app = create_app()

    for path in (
        "/docs",
        f"{settings.api_v1_prefix}/openapi.json",
        "/static/swagger-ui/swagger-ui.css",
    ):
        response = await fetch(app, path)
        assert response.status_code == 404, path


async def test_production_can_opt_back_into_docs_explicitly(monkeypatch) -> None:
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "api_docs_enabled", True)
    app = create_app()

    response = await fetch(app, "/docs")
    assert response.status_code == 200
    assert "/static/swagger-ui/swagger-ui-bundle.js" in response.text


async def test_docs_can_be_disabled_outside_production(monkeypatch) -> None:
    monkeypatch.setattr(settings, "app_env", "development")
    monkeypatch.setattr(settings, "api_docs_enabled", False)
    app = create_app()

    response = await fetch(app, "/docs")
    assert response.status_code == 404


def test_docs_enabled_follows_env_unless_overridden(monkeypatch) -> None:
    base = Settings(app_env="development")

    assert base.docs_enabled is True

    monkeypatch.setattr(base, "app_env", "production")
    assert base.docs_enabled is False

    monkeypatch.setattr(base, "api_docs_enabled", True)
    assert base.docs_enabled is True

    monkeypatch.setattr(base, "app_env", "development")
    assert base.docs_enabled is True

    monkeypatch.setattr(base, "api_docs_enabled", False)
    assert base.docs_enabled is False

