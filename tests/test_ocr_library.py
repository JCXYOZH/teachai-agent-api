import asyncio
import io
from typing import Any, Dict, List

from httpx import AsyncClient
from PIL import Image
from support import register_and_verify

from app.core.config import settings
from app.core.errors import AppError
from app.services.ocr import OcrClient, OcrLine

API = settings.api_v1_prefix


def png_bytes() -> bytes:
    output = io.BytesIO()
    Image.new("RGB", (32, 20), "white").save(output, format="PNG")
    return output.getvalue()


async def register_user(client: AsyncClient, email: str) -> Dict[str, str]:
    response = await register_and_verify(client, email, display_name="OCR")
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def test_image_upload_runs_ocr_and_is_searchable(
    client: AsyncClient, monkeypatch: Any
) -> None:
    headers = await register_user(client, "ocr-image@example.com")
    payload = png_bytes()

    async def fake_recognize(
        self: OcrClient,
        path: Any,
        filename: str,
        content_type: str,
    ) -> List[OcrLine]:
        return [
            OcrLine(text="极限与连续", confidence=0.99, box=[[0, 0], [10, 0], [10, 5], [0, 5]]),
            OcrLine(text="导数定义", confidence=0.95, box=None),
        ]

    monkeypatch.setattr(OcrClient, "recognize", fake_recognize)
    response = await client.post(
        f"{API}/assets",
        headers=headers,
        files={"file": ("lesson.png", payload, "image/png")},
    )
    assert response.status_code == 201, response.text
    asset = response.json()
    assert asset["extension"] == ".png"
    assert asset["media_type"] == "image/png"
    assert asset["extraction_status"] == "ready"
    assert asset["page_count"] == 1
    assert asset["char_count"] > 0

    detail = await client.get(f"{API}/assets/{asset['id']}", headers=headers)
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert "极限与连续" in body["text_preview"]
    assert body["sections"][0]["locator"]["kind"] == "image"
    assert body["sections"][0]["locator"]["confidence"] == 0.99

    search = await client.get(
        f"{API}/search", headers=headers, params={"q": "导数定义"}
    )
    assert search.status_code == 200, search.text
    assert search.json()["assets"][0]["id"] == asset["id"]

    download = await client.get(f"{API}/assets/{asset['id']}/download", headers=headers)
    assert download.status_code == 200
    assert download.content == payload


async def test_image_without_text_is_empty(
    client: AsyncClient, monkeypatch: Any
) -> None:
    headers = await register_user(client, "ocr-empty@example.com")

    async def fake_recognize(
        self: OcrClient,
        path: Any,
        filename: str,
        content_type: str,
    ) -> List[OcrLine]:
        return []

    monkeypatch.setattr(OcrClient, "recognize", fake_recognize)
    response = await client.post(
        f"{API}/assets",
        headers=headers,
        files={"file": ("blank.png", png_bytes(), "image/png")},
    )
    assert response.status_code == 201, response.text
    assert response.json()["extraction_status"] == "empty"


async def test_image_ocr_unavailable_and_timeout_do_not_leave_assets(
    client: AsyncClient, monkeypatch: Any
) -> None:
    headers = await register_user(client, "ocr-failure@example.com")

    async def unavailable(
        self: OcrClient,
        path: Any,
        filename: str,
        content_type: str,
    ) -> List[OcrLine]:
        raise AppError(503, "OCR_UNAVAILABLE", "Image recognition service is unavailable")

    monkeypatch.setattr(OcrClient, "recognize", unavailable)
    failed = await client.post(
        f"{API}/assets",
        headers=headers,
        files={"file": ("unavailable.png", png_bytes(), "image/png")},
    )
    assert failed.status_code == 503
    assert failed.json()["error"]["code"] == "OCR_UNAVAILABLE"

    async def timeout(
        self: OcrClient,
        path: Any,
        filename: str,
        content_type: str,
    ) -> List[OcrLine]:
        raise asyncio.TimeoutError

    monkeypatch.setattr(OcrClient, "recognize", timeout)
    timed_out = await client.post(
        f"{API}/assets",
        headers=headers,
        files={"file": ("timeout.png", png_bytes(), "image/png")},
    )
    assert timed_out.status_code == 504
    assert timed_out.json()["error"]["code"] == "OCR_TIMEOUT"

    listed = await client.get(f"{API}/assets", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 0


async def test_image_upload_rejects_mismatched_content(
    client: AsyncClient, monkeypatch: Any
) -> None:
    headers = await register_user(client, "ocr-mismatch@example.com")
    response = await client.post(
        f"{API}/assets",
        headers=headers,
        files={"file": ("lesson.jpg", png_bytes(), "image/jpeg")},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "IMAGE_TYPE_MISMATCH"
