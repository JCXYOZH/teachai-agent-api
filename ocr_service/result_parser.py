import math
from typing import Any, Dict, List, Optional, Sequence


def parse_ocr_result(results: Any) -> List[Dict[str, Any]]:
    """Convert PaddleOCR 3.x result objects into the API's line contract."""
    items = results if isinstance(results, (list, tuple)) else [results]
    lines: List[Dict[str, Any]] = []
    for result in items:
        payload = _result_payload(result)
        if not isinstance(payload, dict):
            continue
        data = payload.get("res", payload)
        if not isinstance(data, dict):
            continue
        texts = _as_list(data.get("rec_texts"))
        scores = _as_list(data.get("rec_scores"))
        boxes = data.get("rec_boxes")
        if boxes is None:
            boxes = data.get("rec_polys")
        if boxes is None:
            boxes = data.get("dt_polys")
        boxes_list = _as_list(boxes)
        for index, raw_text in enumerate(texts[:5000]):
            text = str(raw_text or "").strip()
            if not text:
                continue
            score = scores[index] if index < len(scores) else None
            box = boxes_list[index] if index < len(boxes_list) else None
            lines.append(
                {
                    "text": text[:5000],
                    "confidence": _confidence(score),
                    "box": _box(box),
                }
            )
    return lines


def _result_payload(result: Any) -> Any:
    if isinstance(result, dict):
        return result
    value = getattr(result, "json", None)
    if callable(value):
        try:
            value = value()
        except Exception:
            value = None
    if isinstance(value, dict):
        return value
    to_dict = getattr(result, "to_dict", None)
    if callable(to_dict):
        try:
            return to_dict()
        except Exception:
            return None
    return None


def _as_list(value: Any) -> List[Any]:
    value = _python_value(value)
    return value if isinstance(value, list) else []


def _python_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, dict):
        return {key: _python_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_python_value(item) for item in value]
    tolist = getattr(value, "tolist", None)
    if callable(tolist):
        try:
            return _python_value(tolist())
        except Exception:
            return None
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return _python_value(item())
        except Exception:
            return None
    return value


def _confidence(value: Any) -> Optional[float]:
    value = _python_value(value)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return round(max(0.0, min(1.0, number)), 4)


def _box(value: Any) -> Optional[List[List[float]]]:
    value = _python_value(value)
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes, bytearray)):
        return None
    points = list(value)
    if len(points) == 4 and all(
        isinstance(item, (int, float)) and not isinstance(item, bool)
        for item in points
    ):
        x1, y1, x2, y2 = (float(item) for item in points)
        if not all(math.isfinite(item) for item in (x1, y1, x2, y2)):
            return None
        return [[x1, y1], [x2, y1], [x2, y2], [x1, y2]]
    cleaned: List[List[float]] = []
    for point in points[:8]:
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
        cleaned.append([float(x), float(y)])
    return cleaned or None
