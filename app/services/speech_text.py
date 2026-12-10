import re
from typing import List

from app.core.text import normalize_user_text

_FENCED_CODE = re.compile(r"```[^\n]*\n?.*?```", re.S)
_INLINE_CODE = re.compile(r"`([^`]+)`")
_IMAGE = re.compile(r"!\[([^\]]*)\]\([^)]+\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_HTML = re.compile(r"<[^>]+>")
_URL = re.compile(r"https?://\S+", re.I)
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*", re.M)
_BLOCKQUOTE = re.compile(r"^\s*>\s?", re.M)
_LIST = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+", re.M)
_EMPHASIS = re.compile(r"(\*\*|__|~~|\*|_)")
_HR = re.compile(r"^\s*(?:[-*_]\s*){3,}$", re.M)
_TABLE_SEPARATOR = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*$", re.M)
_DISPLAY_MATH = re.compile(r"\$\$(.+?)\$\$", re.S)
_BRACKET_MATH = re.compile(r"\\\[(.+?)\\\]", re.S)
_INLINE_MATH = re.compile(r"(?<!\$)\$(?!\s)([^$\n]+?)(?<!\s)\$(?!\$)")
_PAREN_MATH = re.compile(r"\\\((.+?)\\\)", re.S)
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?；;：:])\s*|\n+")
_LONG_PART_SPLIT = re.compile(r"(?<=[，,、；;])\s*")

_MATH_COMMANDS = {
    "times": " 乘 ",
    "cdot": " 乘 ",
    "div": " 除以 ",
    "pm": " 正负 ",
    "le": " 小于等于 ",
    "leq": " 小于等于 ",
    "ge": " 大于等于 ",
    "geq": " 大于等于 ",
    "ne": " 不等于 ",
    "neq": " 不等于 ",
    "approx": " 约等于 ",
    "infty": " 无穷 ",
    "sum": " 求和 ",
    "prod": " 连乘 ",
    "int": " 积分 ",
    "partial": " 偏导 ",
    "pi": " 派 ",
    "alpha": " 阿尔法 ",
    "beta": " 贝塔 ",
    "gamma": " 伽马 ",
    "delta": " 德尔塔 ",
    "theta": " 西塔 ",
    "lambda": " 兰布达 ",
    "mu": " 米尤 ",
    "sigma": " 西格玛 ",
    "phi": " 斐 ",
    "omega": " 欧米伽 ",
    "sin": " 正弦 ",
    "cos": " 余弦 ",
    "tan": " 正切 ",
    "log": " 对数 ",
    "ln": " 自然对数 ",
    "lim": " 极限 ",
    "left": " ",
    "right": " ",
    "quad": " ",
    "qquad": " ",
}


def _speechify_math(value: str) -> str:
    text = value
    for _ in range(5):
        updated = re.sub(
            r"\\frac\s*\{([^{}]+)\}\s*\{([^{}]+)\}",
            r" \1 除以 \2 ",
            text,
        )
        if updated == text:
            break
        text = updated
    text = re.sub(r"\\sqrt\s*\{([^{}]+)\}", r" 根号 \1 ", text)
    text = re.sub(r"\\text\s*\{([^{}]+)\}", r" \1 ", text)
    text = re.sub(r"\\mathrm\s*\{([^{}]+)\}", r" \1 ", text)
    text = re.sub(
        r"\\([A-Za-z]+)",
        lambda match: _MATH_COMMANDS.get(match.group(1).lower(), " "),
        text,
    )
    text = re.sub(r"\^\s*\{?2\}?", " 的平方 ", text)
    text = re.sub(r"\^\s*\{?3\}?", " 的立方 ", text)
    text = re.sub(r"\^\s*\{([^{}]+)\}", r" 的 \1 次方 ", text)
    text = re.sub(r"\^\s*([A-Za-z0-9]+)", r" 的 \1 次方 ", text)
    text = text.replace("_", " 下标 ")
    text = text.replace("+", " 加 ")
    text = text.replace("-", " 减 ")
    text = text.replace("=", " 等于 ")
    text = text.replace("<", " 小于 ")
    text = text.replace(">", " 大于 ")
    text = text.replace("%", " 百分之 ")
    text = text.replace("&", " 和 ")
    text = re.sub(r"[{}\[\]\\]", " ", text)
    return text


def markdown_to_speech_text(content: str) -> str:
    """把教师回答转换成适合中文 TTS 朗读的纯文本。"""
    text = normalize_user_text(content)
    text = _FENCED_CODE.sub(" 代码示例。 ", text)
    text = _INLINE_CODE.sub(r" \1 ", text)
    text = _IMAGE.sub(r" \1 ", text)
    text = _LINK.sub(r" \1 ", text)
    text = _HTML.sub(" ", text)
    text = _URL.sub(" ", text)
    text = _TABLE_SEPARATOR.sub("", text)
    text = _HR.sub("", text)
    text = _HEADING.sub("", text)
    text = _BLOCKQUOTE.sub("", text)
    text = _LIST.sub("", text)
    text = _DISPLAY_MATH.sub(lambda match: _speechify_math(match.group(1)), text)
    text = _BRACKET_MATH.sub(lambda match: _speechify_math(match.group(1)), text)
    text = _PAREN_MATH.sub(lambda match: _speechify_math(match.group(1)), text)
    text = _INLINE_MATH.sub(lambda match: _speechify_math(match.group(1)), text)
    text = _EMPHASIS.sub("", text)
    text = text.replace("|", "，")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{2,}", "\n", text)
    text = re.sub(r"([，。！？；：,.!?;:])\1+", r"\1", text)
    return text.strip()


def split_speech_text(text: str, max_chars: int) -> List[str]:
    """按句子边界切分，保证每块不超过 TTS 单次限制。"""
    if max_chars <= 0:
        return []
    normalized = " ".join(text.split())
    if not normalized:
        return []
    if len(normalized) <= max_chars:
        return [normalized]

    parts = [part.strip() for part in _SENTENCE_SPLIT.split(normalized) if part.strip()]
    chunks: List[str] = []
    current = ""

    def flush() -> None:
        nonlocal current
        if current:
            chunks.append(current)
            current = ""

    for part in parts:
        if len(part) > max_chars:
            flush()
            pieces = [
                piece.strip()
                for piece in _LONG_PART_SPLIT.split(part)
                if piece.strip()
            ]
            for piece in pieces:
                while len(piece) > max_chars:
                    chunks.append(piece[:max_chars])
                    piece = piece[max_chars:]
                if not piece:
                    continue
                if current and len(current) + 1 + len(piece) > max_chars:
                    flush()
                current = f"{current} {piece}".strip()
            continue
        if current and len(current) + 1 + len(part) > max_chars:
            flush()
        current = f"{current} {part}".strip()
    flush()
    return chunks
