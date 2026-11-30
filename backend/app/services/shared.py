"""校准追溯共用的数值与有效区间工具。"""
from __future__ import annotations

from typing import Any


def to_float(value: Any) -> float | None:
    """把输入解析成浮点数；空值或无法解析时返回 None。"""
    text = str(value if value is not None else "").strip()
    if not text:
        return None
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def to_int(value: Any) -> int | None:
    """把输入解析成整数编号；非整数或无法解析时返回 None。"""
    number = to_float(value)
    if number is None or not float(number).is_integer():
        return None
    return int(number)


def fmt_num(value: float) -> int | float:
    """整数值按 int 存储，避免回执里出现 20.0 这类显示。"""
    return int(value) if float(value).is_integer() else value


def range_of(row: dict[str, Any]) -> tuple[float | None, float | None]:
    """读取记录的有效区间，留空表示该端不设限。"""
    return to_float(row.get("有效下限")), to_float(row.get("有效上限"))


def in_range(value: float, row: dict[str, Any]) -> bool:
    """判断原始值是否落在记录的有效区间内。"""
    lo, hi = range_of(row)
    if lo is not None and value < lo:
        return False
    if hi is not None and value > hi:
        return False
    return True


def ranges_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """判断两条记录的有效区间是否重叠（用于系数更正时定位旧版本）。"""
    a_lo, a_hi = range_of(a)
    b_lo, b_hi = range_of(b)
    lo_candidates = [v for v in (a_lo, b_lo) if v is not None]
    hi_candidates = [v for v in (a_hi, b_hi) if v is not None]
    lo = max(lo_candidates) if lo_candidates else None
    hi = min(hi_candidates) if hi_candidates else None
    if lo is not None and hi is not None:
        return lo <= hi
    return True
