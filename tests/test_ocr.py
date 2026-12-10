import io
from pathlib import Path
from typing import Any, List

import pytest
from PIL import Image

from app.core.config import settings
from app.core.errors import AppError
from app.services.image_ocr import extract_image_document, validate_uploaded_image
from app.services.ocr import OcrClient, OcrLine


def png_bytes(size: tuple = (24, 16)) -> bytes:
    output = io.BytesIO()
    Image.new("RGB", size, "white").save(output, format="PNG")
    return output.getvalue()


def test_validate_uploaded_image_accepts_png(tmp_path: Path) -> None:
    path = tmp_path / "source.png"
    path.write_bytes(png_bytes())

    validate_uploaded_image(path, ".png", settings.image_max_pixels)


def test_validate_uploaded_image_rejects_mismatch_and_oversize(
    tmp_path: Path,
) -> None:
    mismatch = tmp_path / "source.jpg"
    mismatch.write_bytes(png_bytes())
    with pytest.raises(AppError) as mismatch_error:
        validate_uploaded_image(mismatch, ".jpg", settings.image_max_pixels)
    assert mismatch_error.value.code == "IMAGE_TYPE_MISMATCH"

    oversized = tmp_path / "large.png"
    oversized.write_bytes(png_bytes((4, 4)))
    with pytest.raises(AppError) as size_error:
        validate_uploaded_image(oversized, ".png", 8)
    assert size_error.value.code == "IMAGE_TOO_LARGE"


def test_validate_uploaded_image_rejects_corrupt_file(tmp_path: Path) -> None:
    path = tmp_path / "broken.png"
    path.write_bytes(b"not an image")

    with pytest.raises(AppError) as error:
        validate_uploaded_image(path, ".png", settings.image_max_pixels)
    assert error.value.code == "IMAGE_INVALID"


async def test_extract_image_document_keeps_ocr_locators(
    tmp_path: Path, monkeypatch: Any
) -> None:
    path = tmp_path / "source.png"
    path.write_bytes(png_bytes())

    async def fake_recognize(
        self: OcrClient,
        path: Path,
        filename: str,
        content_type: str,
    ) -> List[OcrLine]:
        assert filename.endswith(".png")
        return [
            OcrLine(text="第一行", confidence=0.98, box=[[1, 2], [10, 2], [10, 8], [1, 8]]),
            OcrLine(text="第二行", confidence=None, box=None),
        ]

    monkeypatch.setattr(OcrClient, "recognize", fake_recognize)
    extracted = await extract_image_document(
        path,
        ".png",
        1000,
        settings,
        "image/png",
    )

    assert extracted.text == "第一行\n\n第二行"
    assert extracted.page_count == 1
    assert extracted.sections[0]["locator"]["kind"] == "image"
    assert extracted.sections[0]["locator"]["confidence"] == 0.98
    assert extracted.sections[0]["locator"]["box"][0] == [1.0, 2.0]
