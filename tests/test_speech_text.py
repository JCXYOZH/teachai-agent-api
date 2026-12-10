from app.services.speech_text import markdown_to_speech_text, split_speech_text


def test_markdown_is_cleaned_for_speech() -> None:
    content = (
        "## 核心结论\n\n"
        "**重点**：$\\frac{1}{n(n+1)}$ 可以裂项。\n\n"
        "```python\nprint(1)\n```\n\n"
        "[参考文档](https://example.com) 与 `inline`。"
    )

    text = markdown_to_speech_text(content)

    assert "核心结论" in text
    assert "重点" in text
    assert "除以" in text
    assert "代码示例" in text
    assert "参考文档" in text
    assert "https://" not in text
    assert "**" not in text
    assert "```" not in text


def test_currency_is_not_treated_as_math() -> None:
    text = markdown_to_speech_text("价格 $5 和 $10 元，公式 $x^2$。")

    assert "$5" in text
    assert "$10" in text
    assert "的平方" in text


def test_split_speech_text_respects_limit_and_sentence_boundaries() -> None:
    chunks = split_speech_text("第一句。第二句。第三句。", 7)

    assert chunks
    assert all(len(chunk) <= 7 for chunk in chunks)
    assert "".join(chunks).replace(" ", "") == "第一句。第二句。第三句。"


def test_split_speech_text_hard_splits_a_long_sentence() -> None:
    chunks = split_speech_text("一二三四五六七八九十", 4)

    assert chunks == ["一二三四", "五六七八", "九十"]
