import io
from typing import Any, Dict, List

from httpx import ASGITransport, AsyncClient
from PIL import Image

from ocr_service import app as ocr_app


def png_bytes() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (32, 20), "white").save(output, format="PNG")
    return output.getvalue()


async def test_ocr_service_health_ready_and_contract(monkeypatch: Any) -> None:
    async def fake_get_engine() -> object:
        return object()

    def fake_predict(engine: object, path: Any) -> List[Dict[str, Any]]:
        return [
            {
                "text": "极限与连续",
                "confidence": 0.98,
                "box": [[0.0, 0.0], [20.0, 0.0], [20.0, 9.0], [0.0, 9.0]],
            }
        ]

    monkeypatch.setattr(ocr_app, "_engine", object())
    monkeypatch.setattr(ocr_app, "_get_engine", fake_get_engine)
    monkeypatch.setattr(ocr_app, "_predict", fake_predict)

    transport = ASGITransport(app=ocr_app.app)
    async with AsyncClient(transport=transport, base_url="http://ocr") as client:
        health = await client.get("/health")
        ready = await client.get("/ready")
        response = await client.post(
            "/ocr",
            files={"file": ("lesson.png", png_bytes(), "image/png")},
        )

    assert health.status_code == 200
    assert ready.json() == {"status": "ready"}
    assert response.status_code == 200, response.text
    assert response.json()["lines"][0]["text"] == "极限与连续"


async def test_ocr_service_rejects_mismatched_image(monkeypatch: Any) -> None:
    async def fake_get_engine() -> object:
        return object()

    monkeypatch.setattr(ocr_app, "_engine", object())
    monkeypatch.setattr(ocr_app, "_get_engine", fake_get_engine)
    transport = ASGITransport(app=ocr_app.app)
    async with AsyncClient(transport=transport, base_url="http://ocr") as client:
        response = await client.post(
            "/ocr",
            files={"file": ("lesson.jpg", png_bytes(), "image/jpeg")},
        )

    assert response.status_code == 422
    assert response.json()["detail"] == "Image content does not match its extension"
