from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.errors import AppError
from app.services.extraction import ExtractedDocument, _limit_sections
from app.services.ocr import OcrClient

IMAGE_FORMATS: Dict[str, str] = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".webp": "WEBP",
}


def validate_uploaded_image(path: Path, extension: str, max_pixels: int) -> None:
    expected = IMAGE_FORMATS.get(extension)
    if expected is None:
        raise AppError(415, "UNSUPPORTED_IMAGE_TYPE", "Image type is not supported")
    try:
        with Image.open(str(path)) as image:
            if image.format != expected:
                raise AppError(
                    422,
                    "IMAGE_TYPE_MISMATCH",
                    "Image content does not match its extension",
                )
            width, height = image.size
            if width <= 0 or height <= 0:
                raise AppError(422, "IMAGE_INVALID", "Image has invalid dimensions")
            if width * height > max_pixels:
                raise AppError(
                    422,
                    "IMAGE_TOO_LARGE",
                    "Image dimensions exceed the configured pixel limit",
                )
            image.verify()
    except AppError:
        raise
    except Image.DecompressionBombError as exc:
        raise AppError(422, "IMAGE_TOO_LARGE", "Image is too large to decode") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise AppError(422, "IMAGE_INVALID", "Image could not be decoded") from exc


async def extract_image_document(
    path: Path,
    extension: str,
    max_chars: int,
    settings: Settings,
    content_type: str,
) -> ExtractedDocument:
    await run_in_threadpool(
        validate_uploaded_image,
        path,
        extension,
        settings.image_max_pixels,
    )
    lines = await OcrClient(settings).recognize(
        path, f"upload{extension}", content_type
    )
    raw_sections: List[Tuple[Dict[str, object], str]] = []
    for index, line in enumerate(lines, start=1):
        locator: Dict[str, object] = {
            "kind": "image",
            "index": index,
            "label": f"OCR 第 {index} 行",
        }
        if line.confidence is not None:
            locator["confidence"] = line.confidence
        if line.box:
            locator["box"] = line.box
        raw_sections.append((locator, line.text))
    return _limit_sections(raw_sections, 1, max_chars)
