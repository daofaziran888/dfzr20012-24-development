"""文本指纹与数量解析等无领域依赖的小工具。

模板核验用正文哈希锁定"实际推断的版本"，保证凭据不会把更正前后的内容混在一起。
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

_CN_DIGITS = {
    "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
    "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}

_DURATION_RE = re.compile(r"([0-9]+|[一二两三四五六七八九十]{1,3})\s*(年|个?月|日|天)")


def content_hash(text: str | None) -> str:
    """正文内容指纹：同一文本永远得到同一短哈希。"""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def chinese_number(token: str) -> int | None:
    """把简单中文数字（一、十、十二、二十、三十六）解析为整数。"""
    token = (token or "").strip()
    if not token:
        return None
    if token.isdigit():
        return int(token)
    if token == "十":
        return 10
    if "十" in token:
        left, _, right = token.partition("十")
        tens = _CN_DIGITS.get(left, 1) if left else 1
        ones = _CN_DIGITS.get(right, 0) if right else 0
        return tens * 10 + ones
    if all(ch in _CN_DIGITS for ch in token):
        return _CN_DIGITS[token]
    return None


def parse_duration(text: str) -> dict[str, Any] | None:
    """从一段文本中抽取第一个期限表述并归一化为月/日。"""
    match = _DURATION_RE.search(text or "")
    if not match:
        return None
    raw_number = match.group(1)
    number = int(raw_number) if raw_number.isdigit() else chinese_number(raw_number)
    if number is None:
        return None
    unit = match.group(2)
    if unit == "年":
        return {"value": number, "unit": "年", "period_months": number * 12,
                "period_days": None, "raw": match.group(0)}
    if unit in ("月", "个月"):
        return {"value": number, "unit": "个月", "period_months": number,
                "period_days": None, "raw": match.group(0)}
    return {"value": number, "unit": "日", "period_months": None,
            "period_days": number, "raw": match.group(0)}
