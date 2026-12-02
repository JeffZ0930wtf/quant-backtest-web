"""板块归属：主板 / 创业板 / 科创板 / 北交所。

只按代码规则判断，不依赖外部数据（同一只股票在某些日期可能因板块改革而
变更所属市场，例如 2021 年前后创业板与科创板代码段并未变化，所以按代码判断
在 A 股是稳定的）。
"""

from __future__ import annotations

from typing import Iterable, Optional, Sequence

MAIN = "main"
CHINEXT = "chinext"
STAR = "star"
BSE = "bse"
OTHER = "other"

BOARD_LABELS = {
    MAIN: "主板",
    CHINEXT: "创业板",
    STAR: "科创板",
    BSE: "北交所",
    OTHER: "其它",
}

#: 允许写进报表/接口的别名（中文与常见英文）
ALIASES = {
    "main": MAIN,
    "主板": MAIN,
    "sh-main": MAIN,
    "sz-main": MAIN,
    "chinext": CHINEXT,
    "创业板": CHINEXT,
    "cyb": CHINEXT,
    "star": STAR,
    "科创板": STAR,
    "kcb": STAR,
    "bse": BSE,
    "北交所": BSE,
    "bj": BSE,
    "other": OTHER,
}

#: 「双创」= 创业板 + 科创板，常用组合
GROUPS = {
    "shuangchuang": (CHINEXT, STAR),
    "双创": (CHINEXT, STAR),
    "all": (MAIN, CHINEXT, STAR, BSE, OTHER),
}


def strip_code(code: object) -> str:
    """``"etf:512100.SH"`` / ``"sz.000001"`` → ``"000001"``。"""
    text = str(code or "").strip().upper()
    if ":" in text:
        text = text.split(":", 1)[1]
    text = text.replace("SH.", "").replace("SZ.", "").replace("BJ.", "")
    if "." in text:
        text = text.split(".", 1)[0]
    return text.strip()


def classify(code: object) -> str:
    """按代码前缀判断板块。"""
    text = strip_code(code)
    if not text:
        return OTHER
    if text.startswith(("688", "689")):
        return STAR
    if text.startswith(("300", "301")):
        return CHINEXT
    if text.startswith(("920", "43", "83", "87", "88", "889")):
        return BSE
    if text.startswith(("600", "601", "603", "605", "000", "001", "002", "003", "004")):
        return MAIN
    return OTHER


def label(board: str) -> str:
    return BOARD_LABELS.get(board, board)


def normalize_boards(values: Optional[Iterable[str]]) -> Optional[set[str]]:
    """把用户写的板块名规范化；``None``/空表示不过滤。"""
    if values is None:
        return None
    if isinstance(values, str):
        values = [item for item in values.replace("，", ",").split(",") if item.strip()]
    result: set[str] = set()
    for raw in values:
        key = str(raw).strip().lower()
        if not key:
            continue
        if key in GROUPS:
            result.update(GROUPS[key])
        elif key in ALIASES:
            result.add(ALIASES[key])
        else:
            raise ValueError(f"不认识的板块 {raw!r}（可用：main/创业板/科创板/北交所/双创）")
    return result or None


def matches(code: object, boards: Optional[Sequence[str] | set[str]]) -> bool:
    if not boards:
        return True
    return classify(code) in set(boards)
