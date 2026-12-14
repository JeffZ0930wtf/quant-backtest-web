"""指标表达式引擎（安全版）。

支持一小段算术表达式，用来让用户自定义技术指标，例如：

    MA(close,20)
    close / MA(close,60) - 1
    (close - LLV(low,20)) / (HHV(high,20) - LLV(low,20)) * 100
    EMA(close,12) - EMA(close,26)
    ROC(close,10)
    SUM(volume,5) / MA(volume,5)

设计原则：

- **绝不使用 eval/exec**：先切成 token，再用递归下降解析成 AST，再显式求值。
- 只允许算术（+ - * / ^）、括号、函数调用、列名与参数名。
- 没有属性访问、下标、字符串、比较、赋值，杜绝越界能力。
- 窗口参数只接受 1..500 的整数；表达式长度与 AST 节点数有上限。
- 求值结果是 ``pandas.Series``（与行情同索引），NaN 保持为 NaN，前端转 null。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


MAX_EXPRESSION_LENGTH = 400
MAX_AST_NODES = 400
MAX_WINDOW = 500

COLUMN_ALIASES = {
    "open": ("open",),
    "high": ("high",),
    "low": ("low",),
    "close": ("close",),
    "volume": ("volume", "vol"),
    "amount": ("amount",),
}

FUNCTION_NAMES = {
    "MA",
    "EMA",
    "SMA",
    "STD",
    "HHV",
    "LLV",
    "SUM",
    "REF",
    "ROC",
    "ABS",
    "MAX",
    "MIN",
    "LOG",
    "SQRT",
    "SIGN",
}


class ExpressionError(ValueError):
    """表达式非法（语法/未知标识符/参数越界）。"""


# ---------------------------------------------------------------------------
# 词法
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Token:
    kind: str  # number / name / op / lparen / rparen / comma
    text: str
    position: int


def tokenize(expression: str) -> list[Token]:
    if not isinstance(expression, str):
        raise ExpressionError("指标表达式必须是字符串")
    text = expression.strip()
    if not text:
        raise ExpressionError("指标表达式不能为空")
    if len(text) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError(f"指标表达式太长（上限 {MAX_EXPRESSION_LENGTH} 字符）")

    tokens: list[Token] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char in "+-*/^":
            tokens.append(Token("op", char, index))
            index += 1
            continue
        if char in "<>=!":
            pair = text[index:index + 2]
            if pair in (">=", "<=", "==", "!="):
                tokens.append(Token("op", pair, index))
                index += 2
                continue
            if char in "<>":
                tokens.append(Token("op", char, index))
                index += 1
                continue
            raise ExpressionError(f"不认识的字符 {char!r}（位置 {index}）")
        if char == "(":
            tokens.append(Token("lparen", char, index))
            index += 1
            continue
        if char == ")":
            tokens.append(Token("rparen", char, index))
            index += 1
            continue
        if char == ",":
            tokens.append(Token("comma", char, index))
            index += 1
            continue
        if char.isdigit() or (char == "." and index + 1 < len(text) and text[index + 1].isdigit()):
            start = index
            seen_dot = False
            while index < len(text) and (text[index].isdigit() or text[index] == "."):
                if text[index] == ".":
                    if seen_dot:
                        raise ExpressionError(f"数字格式错误（位置 {start}）")
                    seen_dot = True
                index += 1
            if index < len(text) and text[index] in "eE":
                probe = index + 1
                if probe < len(text) and text[probe] in "+-":
                    probe += 1
                if probe < len(text) and text[probe].isdigit():
                    index = probe
                    while index < len(text) and text[index].isdigit():
                        index += 1
            tokens.append(Token("number", text[start:index], start))
            continue
        if char.isalpha() or char == "_":
            start = index
            while index < len(text) and (text[index].isalnum() or text[index] == "_"):
                index += 1
            tokens.append(Token("name", text[start:index], start))
            continue
        raise ExpressionError(f"不认识的字符 {char!r}（位置 {index}）")
    if not tokens:
        raise ExpressionError("指标表达式不能为空")
    return tokens


# ---------------------------------------------------------------------------
# 语法（递归下降）→ AST
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class NumberNode:
    value: float


@dataclass(frozen=True)
class NameNode:
    name: str


@dataclass(frozen=True)
class UnaryNode:
    op: str
    operand: Any


@dataclass(frozen=True)
class BinaryNode:
    op: str
    left: Any
    right: Any


@dataclass(frozen=True)
class CompareNode:
    op: str
    left: Any
    right: Any


@dataclass(frozen=True)
class CallNode:
    name: str
    args: tuple[Any, ...]


class _Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.index = 0
        self.nodes = 0

    def peek(self) -> Token | None:
        return self.tokens[self.index] if self.index < len(self.tokens) else None

    def take(self) -> Token:
        token = self.peek()
        if token is None:
            raise ExpressionError("表达式意外结束")
        self.index += 1
        return token

    def count_node(self) -> None:
        self.nodes += 1
        if self.nodes > MAX_AST_NODES:
            raise ExpressionError("指标表达式过于复杂")

    def parse(self) -> Any:
        node = self.parse_or()
        remaining = self.peek()
        if remaining is not None:
            raise ExpressionError(f"多余的字符 {remaining.text!r}（位置 {remaining.position}）")
        return node

    def _peek_keyword(self) -> str:
        token = self.peek()
        if token is not None and token.kind == "name":
            return token.text.lower()
        return ""

    def parse_or(self) -> Any:
        node = self.parse_and()
        while self._peek_keyword() == "or":
            self.take()
            right = self.parse_and()
            self.count_node()
            node = BinaryNode("or", node, right)
        return node

    def parse_and(self) -> Any:
        node = self.parse_not()
        while self._peek_keyword() == "and":
            self.take()
            right = self.parse_not()
            self.count_node()
            node = BinaryNode("and", node, right)
        return node

    def parse_not(self) -> Any:
        if self._peek_keyword() == "not":
            self.take()
            operand = self.parse_not()
            self.count_node()
            return UnaryNode("not", operand)
        return self.parse_compare()

    def parse_compare(self) -> Any:
        node = self.parse_sum()
        token = self.peek()
        if token is not None and token.kind == "op" and token.text in ("<", ">", "<=", ">=", "==", "!="):
            operator = token.text
            self.take()
            right = self.parse_sum()
            self.count_node()
            following = self.peek()
            if (
                following is not None
                and following.kind == "op"
                and following.text in ("<", ">", "<=", ">=", "==", "!=")
            ):
                raise ExpressionError("不支持连续比较，请用 and 连接（例如 1 < close and close < 2）")
            return CompareNode(operator, node, right)
        return node

    def parse_sum(self) -> Any:
        node = self.parse_product()
        while True:
            token = self.peek()
            if token is None or token.kind != "op" or token.text not in "+-":
                return node
            self.take()
            right = self.parse_product()
            self.count_node()
            node = BinaryNode(token.text, node, right)

    def parse_product(self) -> Any:
        node = self.parse_unary()
        while True:
            token = self.peek()
            if token is None or token.kind != "op" or token.text not in "*/":
                return node
            self.take()
            right = self.parse_unary()
            self.count_node()
            node = BinaryNode(token.text, node, right)

    def parse_power(self) -> Any:
        # 幂比一元负号先结合：-close^2 == -(close^2)，与通行数学/Excel 一致
        node = self.parse_primary()
        token = self.peek()
        if token is not None and token.kind == "op" and token.text == "^":
            self.take()
            right = self.parse_unary()
            self.count_node()
            return BinaryNode("^", node, right)
        return node

    def parse_unary(self) -> Any:
        token = self.peek()
        if token is not None and token.kind == "op" and token.text in "+-":
            self.take()
            operand = self.parse_unary()
            self.count_node()
            return UnaryNode(token.text, operand)
        return self.parse_power()

    def parse_primary(self) -> Any:
        token = self.take()
        if token.kind == "number":
            self.count_node()
            return NumberNode(float(token.text))
        if token.kind == "lparen":
            node = self.parse_or()
            closing = self.peek()
            if closing is None or closing.kind != "rparen":
                raise ExpressionError("括号没有闭合")
            self.take()
            return node
        if token.kind == "name":
            following = self.peek()
            if following is not None and following.kind == "lparen":
                return self.parse_call(token)
            self.count_node()
            return NameNode(token.text)
        raise ExpressionError(f"多余的符号 {token.text!r}（位置 {token.position}）")

    def parse_call(self, name_token: Token) -> Any:
        upper = name_token.text.upper()
        if upper not in FUNCTION_NAMES:
            raise ExpressionError(f"不支持的函数 {name_token.text}（可用：{', '.join(sorted(FUNCTION_NAMES))}）")
        self.take()  # 吃掉 '('
        args: list[Any] = []
        if self.peek() is not None and self.peek().kind == "rparen":
            self.take()
        else:
            while True:
                args.append(self.parse_sum())
                token = self.peek()
                if token is None:
                    raise ExpressionError("函数调用没有闭合")
                if token.kind == "comma":
                    self.take()
                    continue
                if token.kind == "rparen":
                    self.take()
                    break
                raise ExpressionError(f"函数参数格式错误（位置 {token.position}）")
        self.count_node()
        return CallNode(upper, tuple(args))


def parse(expression: str) -> Any:
    return _Parser(tokenize(expression)).parse()


# ---------------------------------------------------------------------------
# 求值
# ---------------------------------------------------------------------------

def _as_int(value: float, name: str) -> int:
    if isinstance(value, float) and not float(value).is_integer():
        raise ExpressionError(f"{name} 必须是整数")
    result = int(value)
    if result < 1 or result > MAX_WINDOW:
        raise ExpressionError(f"{name} 必须在 1..{MAX_WINDOW} 之间")
    return result


def _series(value: Any, index: pd.Index, name: str) -> pd.Series:
    if isinstance(value, pd.Series):
        if not value.index.equals(index):
            return value.reindex(index)
        return value.astype("float64")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ExpressionError(f"{name} 需要是序列") from None
    return pd.Series(number, index=index, dtype="float64")


def _number(value: Any, name: str) -> float:
    if isinstance(value, pd.Series):
        raise ExpressionError(f"{name} 需要是常数，不能是序列")
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ExpressionError(f"{name} 需要是常数") from None


def _window_arg(node: Any, context: dict[str, Any], index: pd.Index, name: str = "窗口") -> int:
    value = evaluate(node, context, index)
    return _as_int(_number(value, name), name)


def _bool_series(value: Any, index: pd.Index) -> pd.Series:
    if isinstance(value, pd.Series):
        series = value if value.index.equals(index) else value.reindex(index)
        return series.fillna(False).astype(bool)
    return pd.Series(bool(value), index=index, dtype=bool)


_COMPARE_OPS = {"<", ">", "<=", ">=", "==", "!="}


def _compare(op: str, left: Any, right: Any, index: pd.Index) -> Any:
    if op not in _COMPARE_OPS:  # pragma: no cover - 保险
        raise ExpressionError(f"不支持的比较运算符 {op}")
    if not isinstance(left, pd.Series) and not isinstance(right, pd.Series):
        try:
            lval = float(left)
            rval = float(right)
        except (TypeError, ValueError):
            raise ExpressionError("比较运算需要数值") from None
        if lval != lval or rval != rval:  # NaN 与任何值比较都为假
            return False
        if op == "<":
            return lval < rval
        if op == ">":
            return lval > rval
        if op == "<=":
            return lval <= rval
        if op == ">=":
            return lval >= rval
        if op == "==":
            return lval == rval
        return lval != rval
    left_series = _series(left, index, "左操作数")
    right_series = _series(right, index, "右操作数")
    valid = left_series.notna() & right_series.notna()
    with np.errstate(invalid="ignore"):
        if op == "<":
            result = left_series < right_series
        elif op == ">":
            result = left_series > right_series
        elif op == "<=":
            result = left_series <= right_series
        elif op == ">=":
            result = left_series >= right_series
        elif op == "==":
            result = left_series == right_series
        else:
            result = left_series != right_series
    return result.where(valid, False).astype(bool)


def _bool_series_compat(value: Any) -> pd.Series:  # pragma: no cover - 预留
    return value


def evaluate(node: Any, context: dict[str, Any], index: pd.Index) -> Any:
    """返回 Series 或 float。"""
    if isinstance(node, NumberNode):
        return node.value
    if isinstance(node, NameNode):
        key = node.name.lower()
        for canonical, aliases in COLUMN_ALIASES.items():
            if key in aliases:
                series = context.get(canonical)
                if series is None:
                    raise ExpressionError(f"行情缺少字段 {canonical}，无法计算")
                return _series(series, index, canonical).astype("float64")
        if key in context["params"]:
            return float(context["params"][key])
        if key in context.get("declared_fields", {}):
            return context["declared_fields"][key]
        raise ExpressionError(f"未知标识符 {node.name}（可用：open/high/low/close/volume/amount 及参数名）")
    if isinstance(node, UnaryNode):
        operand = evaluate(node.operand, context, index)
        if node.op == "-":
            return -_series(operand, index, "-")
        if node.op == "not":
            return ~_bool_series(operand, index)
        return operand
    if isinstance(node, CompareNode):
        left = evaluate(node.left, context, index)
        right = evaluate(node.right, context, index)
        return _compare(node.op, left, right, index)
    if isinstance(node, BinaryNode):
        left = evaluate(node.left, context, index)
        right = evaluate(node.right, context, index)
        if node.op in ("and", "or"):
            left_b = _bool_series(left, index)
            right_b = _bool_series(right, index)
            return (left_b & right_b) if node.op == "and" else (left_b | right_b)
        return _binary(node.op, left, right, index)
    if isinstance(node, CallNode):
        return _call(node, context, index)
    raise ExpressionError("表达式节点非法")


def _binary(op: str, left: Any, right: Any, index: pd.Index) -> Any:
    if not isinstance(left, pd.Series) and not isinstance(right, pd.Series):
        lval = float(left)
        rval = float(right)
        if op == "+":
            return lval + rval
        if op == "-":
            return lval - rval
        if op == "*":
            return lval * rval
        if op == "/":
            return lval / rval if rval else float("nan")
        return lval**rval
    left_series = _series(left, index, "左操作数")
    right_series = _series(right, index, "右操作数")
    with np.errstate(divide="ignore", invalid="ignore"):
        if op == "+":
            return left_series + right_series
        if op == "-":
            return left_series - right_series
        if op == "*":
            return left_series * right_series
        if op == "/":
            result = left_series / right_series.replace(0, np.nan)
            return result
        return left_series.pow(right_series)


def _call(node: CallNode, context: dict[str, Any], index: pd.Index) -> Any:
    name = node.name
    args = node.args
    if name in {"MA", "STD", "HHV", "LLV", "SUM", "EMA"}:
        if len(args) != 2:
            raise ExpressionError(f"{name} 需要 2 个参数：{name}(序列, 窗口)")
        base = _series(evaluate(args[0], context, index), index, name)
        window = _window_arg(args[1], context, index)
        if name == "MA":
            return base.rolling(window=window, min_periods=window).mean()
        if name == "STD":
            return base.rolling(window=window, min_periods=window).std(ddof=0)
        if name == "HHV":
            return base.rolling(window=window, min_periods=window).max()
        if name == "LLV":
            return base.rolling(window=window, min_periods=window).min()
        if name == "SUM":
            return base.rolling(window=window, min_periods=window).sum()
        return base.ewm(span=window, adjust=False, min_periods=1).mean()
    if name == "SMA":
        if len(args) not in (2, 3):
            raise ExpressionError("SMA 需要 2 或 3 个参数：SMA(序列, 窗口[, 权重])")
        base = _series(evaluate(args[0], context, index), index, name)
        window = _window_arg(args[1], context, index)
        weight = 1
        if len(args) == 3:
            weight = _as_int(_number(evaluate(args[2], context, index), "权重"), "权重")
            if weight > window:
                raise ExpressionError("SMA 权重不能大于窗口")
        values: list[float | None] = []
        previous: float | None = None
        for value in base.to_numpy(dtype="float64"):
            if np.isnan(value):
                values.append(np.nan)
                continue
            previous = float(value) if previous is None else (weight * float(value) + (window - weight) * previous) / window
            values.append(previous)
        return pd.Series(values, index=index, dtype="float64")
    if name == "REF":
        if len(args) != 2:
            raise ExpressionError("REF 需要 2 个参数：REF(序列, 周期)")
        base = _series(evaluate(args[0], context, index), index, name)
        period = _window_arg(args[1], context, index, "周期")
        return base.shift(period)
    if name == "ROC":
        if len(args) != 2:
            raise ExpressionError("ROC 需要 2 个参数：ROC(序列, 周期)")
        base = _series(evaluate(args[0], context, index), index, name)
        period = _window_arg(args[1], context, index, "周期")
        with np.errstate(divide="ignore", invalid="ignore"):
            return (base / base.shift(period).replace(0, np.nan) - 1.0) * 100.0
    if name in {"ABS", "LOG", "SQRT", "SIGN"}:
        if len(args) != 1:
            raise ExpressionError(f"{name} 需要 1 个参数")
        value = evaluate(args[0], context, index)
        series = _series(value, index, name)
        with np.errstate(divide="ignore", invalid="ignore"):
            if name == "ABS":
                return series.abs()
            if name == "LOG":
                return np.log(series.where(series > 0))
            if name == "SQRT":
                return np.sqrt(series.where(series >= 0))
            return np.sign(series)
    if name in {"MAX", "MIN"}:
        if len(args) != 2:
            raise ExpressionError(f"{name} 需要 2 个参数")
        left = evaluate(args[0], context, index)
        right = evaluate(args[1], context, index)
        if not isinstance(left, pd.Series) and not isinstance(right, pd.Series):
            return max(float(left), float(right)) if name == "MAX" else min(float(left), float(right))
        left_series = _series(left, index, name)
        right_series = _series(right, index, name)
        return pd.concat([left_series, right_series], axis=1).max(axis=1) if name == "MAX" else pd.concat(
            [left_series, right_series], axis=1
        ).min(axis=1)
    raise ExpressionError(f"不支持的函数 {name}")


_PARSE_CACHE: dict[str, Any] = {}


def parse_cached(expression: str) -> Any:
    """解析并缓存 AST（选股要对几千只股票重复算同一个表达式）。"""
    node = _PARSE_CACHE.get(expression)
    if node is None:
        node = parse(expression)
        if len(_PARSE_CACHE) > 256:
            _PARSE_CACHE.clear()
        _PARSE_CACHE[expression] = node
    return node


def is_boolean_expression(expression: str) -> bool:
    """表达式的结果是不是布尔（比较/and/or/not）。选股时布尔表达式用来过滤。"""
    return _is_boolean_node(parse_cached(expression))


def _is_boolean_node(node: Any) -> bool:
    if isinstance(node, CompareNode):
        return True
    if isinstance(node, UnaryNode) and node.op == "not":
        return True
    if isinstance(node, BinaryNode) and node.op in ("and", "or"):
        return True
    return False


def compute(
    expression: str,
    data: pd.DataFrame,
    params: dict[str, float] | None = None,
    *,
    declared_fields: tuple[str, ...] = (),
) -> pd.Series:
    """把表达式在行情表上算成一条序列。"""
    if "trade_date" not in data.columns:
        raise ExpressionError("行情缺少 trade_date 字段")
    index = data.index
    context: dict[str, Any] = {"params": {str(k).lower(): float(v) for k, v in (params or {}).items()}}
    if declared_fields:
        context["declared_fields"] = {
            field.lower(): pd.to_numeric(data[field], errors="coerce")
            for field in declared_fields if field in data
        }
    for canonical, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            if alias in data.columns:
                context[canonical] = pd.to_numeric(data[alias], errors="coerce")
                break
    node = parse_cached(expression)
    value = evaluate(node, context, index)
    series = _series(value, index, expression)
    return series.replace([np.inf, -np.inf], np.nan)
