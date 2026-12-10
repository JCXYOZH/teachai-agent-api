from ocr_service.result_parser import parse_ocr_result


class FakeResult:
    def __init__(self, payload):
        self.json = payload


def test_parse_ocr_result_accepts_json_dict() -> None:
    lines = parse_ocr_result(
        FakeResult(
            {
                "res": {
                    "rec_texts": ["极限与连续", ""],
                    "rec_scores": [0.98, 0.5],
                    "rec_boxes": [[0, 1, 20, 9], [0, 0, 0, 0]],
                }
            }
        )
    )

    assert lines == [
        {
            "text": "极限与连续",
            "confidence": 0.98,
            "box": [[0.0, 1.0], [20.0, 1.0], [20.0, 9.0], [0.0, 9.0]],
        }
    ]


def test_parse_ocr_result_accepts_polygons_and_clamps_scores() -> None:
    lines = parse_ocr_result(
        [
            {
                "rec_texts": ["导数"],
                "rec_scores": [1.8],
                "rec_polys": [[[1, 2], [10, 2], [10, 8], [1, 8]]],
            }
        ]
    )

    assert lines[0]["confidence"] == 1.0
    assert lines[0]["box"] == [
        [1.0, 2.0],
        [10.0, 2.0],
        [10.0, 8.0],
        [1.0, 8.0],
    ]


def test_parse_ocr_result_ignores_unknown_payloads() -> None:
    assert parse_ocr_result(object()) == []
    assert parse_ocr_result({"res": {"rec_texts": []}}) == []
