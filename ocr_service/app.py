import importlib
import logging
import os
import tempfile
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator, Dict, List, Optional

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import JSONResponse
from PIL import Image, ImageOps, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger("teachai-ocr")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))

MAX_UPLOAD_BYTES = int(os.getenv("OCR_MAX_UPLOAD_BYTES", str(55 * 1024 * 1024)))
MAX_PIXELS = int(os.getenv("OCR_MAX_PIXELS", "25000000"))
OCR_LANG = os.getenv("OCR_LANG", "ch")
OCR_VERSION = os.getenv("OCR_VERSION", "PP-OCRv5")
OCR_WARMUP = os.getenv("OCR_WARMUP", "1").lower() not in {"0", "false", "no"}
OCR_ENABLE_MKLDNN = os.getenv("OCR_ENABLE_MKLDNN", "0").lower() not in {
    "0",
    "false",
    "no",
}
ALLOWED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
EXPECTED_FORMATS = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".webp": "WEBP",
}

_engine: Optional[Any] = None
_engine_lock = threading.Lock()
_predict_lock = threading.Lock()


def _create_engine() -> Any:
    # PaddleOCR is installed only in the Python 3.11 OCR image.
    # noinspection PyUnresolvedReferences
    from paddleocr import PaddleOCR

    logger.info("ocr_engine_loading lang=%s version=%s", OCR_LANG, OCR_VERSION)
    # noinspection PyUnresolvedReferences
    engine = PaddleOCR(
        lang=OCR_LANG,
        ocr_version=OCR_VERSION,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=True,
        enable_mkldnn=OCR_ENABLE_MKLDNN,
    )
    logger.info("ocr_engine_ready")
    return engine


def _get_engine_sync() -> Any:
    global _engine
    if _engine is not None:
        return _engine
    with _engine_lock:
        if _engine is None:
            _engine = _create_engine()
    return _engine


async def _get_engine() -> Any:
    return await run_in_threadpool(_get_engine_sync)


def _normalize_image(source: Path, target: Path, suffix: str) -> None:
    expected = EXPECTED_FORMATS.get(suffix)
    if expected is None:
        raise HTTPException(status_code=415, detail="Unsupported image type")
    try:
        with Image.open(str(source)) as opened:
            if opened.format != expected:
                raise HTTPException(
                    status_code=422,
                    detail="Image content does not match its extension",
                )
            width, height = opened.size
            if width <= 0 or height <= 0:
                raise HTTPException(status_code=422, detail="Image has invalid dimensions")
            if width * height > MAX_PIXELS:
                raise HTTPException(status_code=422, detail="Image pixel limit exceeded")
            image = ImageOps.exif_transpose(opened) or opened
            image = image.convert("RGB")
            image.save(str(target), format="PNG")
    except HTTPException:
        raise
    except Image.DecompressionBombError as exc:
        raise HTTPException(status_code=422, detail="Image is too large") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise HTTPException(status_code=422, detail="Image could not be decoded") from exc


def _predict(engine: Any, path: Path) -> List[Dict[str, Any]]:
    module = importlib.import_module(
        ".result_parser" if __package__ else "result_parser",
        package=__package__ or None,
    )
    with _predict_lock:
        return module.parse_ocr_result(engine.predict(str(path)))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if OCR_WARMUP:
        await _get_engine()
    yield


app = FastAPI(title="TeachAI OCR", version="0.1.0", lifespan=lifespan)


@app.get("/health")
async def health() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/ready")
async def ready() -> JSONResponse:
    if _engine is None:
        return JSONResponse(status_code=503, content={"status": "loading"})
    return JSONResponse(content={"status": "ready"})


@app.post("/ocr")
async def recognize(file: UploadFile = File(...)) -> Dict[str, List[Dict[str, Any]]]:
    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(status_code=415, detail="Unsupported image type")
    with tempfile.TemporaryDirectory(prefix="teachai-ocr-") as temp_dir:
        source = Path(temp_dir) / f"source{suffix}"
        normalized = Path(temp_dir) / "normalized.png"
        total = 0
        try:
            with source.open("wb") as output:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES:
                        raise HTTPException(status_code=413, detail="Image is too large")
                    output.write(chunk)
        finally:
            await file.close()
        if total == 0:
            raise HTTPException(status_code=422, detail="Image is empty")
        await run_in_threadpool(_normalize_image, source, normalized, suffix)
        engine = await _get_engine()
        lines = await run_in_threadpool(_predict, engine, normalized)
        return {"lines": lines}
