import json
import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Sequence

import httpx
from starlette.concurrency import run_in_threadpool

from app.core.config import Settings
from app.core.errors import AppError
from app.core.text import sanitize_text

MAX_OCR_RESPONSE_BYTES = 16 * 1024 * 1024
MAX_OCR_LINES = 5000
MAX_OCR_LINE_CHARS = 5000

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OcrLine:
    text: str
    confidence: Optional[float]
    box: Optional[List[List[float]]]


class OcrClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def recognize(
        self,
        path: Path,
        filename: str,
        content_type: str,
    ) -> List[OcrLine]:
        if not self.settings.ocr_enabled:
            raise AppError(503, "OCR_DISABLED", "Image recognition is not enabled")
        data = await run_in_threadpool(path.read_bytes)
        if not data:
            raise AppError(422, "IMAGE_EMPTY", "Uploaded image is empty")
        url = f"{self.settings.ocr_base_url.rstrip('/')}/ocr"
        timeout = httpx.Timeout(
            self.settings.ocr_timeout_seconds,
            connect=min(10.0, self.settings.ocr_timeout_seconds),
        )
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "POST",
                    url,
                    files={"file": (filename, data, content_type)},
                ) as response:
                    if response.status_code >= 400:
                        detail = await response.aread()
                        logger.warning(
                            "ocr_provider_error status=%s body=%s",
                            response.status_code,
                            detail[:500].decode("utf-8", "ignore"),
                        )
                        raise AppError(
                            502,
                            "OCR_PROVIDER_ERROR",
                            "Image recognition service returned an error",
                            details={"status": response.status_code},
                        )
                    buffer = bytearray()
                    async for chunk in response.aiter_bytes():
                        buffer.extend(chunk)
                        if len(buffer) > MAX_OCR_RESPONSE_BYTES:
                            raise AppError(
                                502,
                                "OCR_RESPONSE_TOO_LARGE",
                                "Image recognition response is too large",
                            )
        except AppError:
            raise
        except httpx.TimeoutException as exc:
            raise AppError(
                504, "OCR_TIMEOUT", "Image recognition timed out"
            ) from exc
        except httpx.HTTPError as exc:
            raise AppError(
                503, "OCR_UNAVAILABLE", "Image recognition service is unavailable"
            ) from exc

        try:
            payload = json.loads(bytes(buffer).decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise AppError(
                502, "OCR_INVALID_RESPONSE", "Image recognition response is invalid"
            ) from exc
        return _parse_lines(payload)


def _parse_lines(payload: Any) -> List[OcrLine]:
    if not isinstance(payload, dict) or not isinstance(payload.get("lines"), list):
        raise AppError(
            502, "OCR_INVALID_RESPONSE", "Image recognition response is invalid"
        )
    lines: List[OcrLine] = []
    for item in payload["lines"][:MAX_OCR_LINES]:
        if not isinstance(item, dict):
            continue
        text = sanitize_text(str(item.get("text") or "")).strip()
        if not text:
            continue
        lines.append(
            OcrLine(
                text=text[:MAX_OCR_LINE_CHARS],
                confidence=_clean_confidence(item.get("confidence")),
                box=_clean_box(item.get("box")),
            )
        )
    return lines


def _clean_confidence(value: Any) -> Optional[float]:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return round(max(0.0, min(1.0, number)), 4)


def _clean_box(value: Any) -> Optional[List[List[float]]]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return None
    points: List[List[float]] = []
    for point in list(value)[:8]:
        if not isinstance(point, Sequence) or isinstance(point, (str, bytes, bytearray)):
            continue
        coords = list(point)
        if len(coords) < 2:
            continue
        x, y = coords[0], coords[1]
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)):
            continue
        if not math.isfinite(float(x)) or not math.isfinite(float(y)):
            continue
        points.append([float(x), float(y)])
    return points or None
