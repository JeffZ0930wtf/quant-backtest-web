"""Point-in-time universes. All clocks are trading dates at the open, in China time."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date
import re


_TOKEN = re.compile(r"(?:members|sw|tracking|stock|index|etf|all):[A-Za-z0-9_.]+|[&|()\-]")
_PRECEDENCE = {"|": 1, "-": 2, "&": 2}


def compile_pool(expression: str) -> tuple[str, ...]:
    """Small set algebra, never evaluates Python. & and - bind more tightly than |."""
    output, stack = [], []
    operand = True
    pos = 0
    for match in _TOKEN.finditer(expression):
        if expression[pos:match.start()].strip():
            raise ValueError("无法识别标的池表达式，请检查代码与运算符")
        pos = match.end()
        token = match.group()
        if operand and token == "(":
            stack.append(token)
        elif operand and ":" in token:
            output.append(token)
            operand = False
        elif not operand and token == ")" and "(" in stack:
            while stack[-1] != "(":
                output.append(stack.pop())
            stack.pop()
        elif not operand and token in _PRECEDENCE:
            while stack and _PRECEDENCE.get(stack[-1], 0) >= _PRECEDENCE[token]:
                output.append(stack.pop())
            stack.append(token)
            operand = True
        else:
            raise ValueError(f"标的池表达式格式错误：{token}")
    if operand or "(" in stack or expression[pos:].strip():
        raise ValueError("标的池表达式不完整或括号不匹配")
    return tuple(output + stack[::-1])


@dataclass(frozen=True)
class PoolRequest:
    name: str
    expression: str
    frequency: str = "daily"

    def __post_init__(self):
        if not self.name.strip() or self.frequency not in ("daily", "weekly", "monthly"):
            raise ValueError("请指定标的池名称及刷新周期 daily / weekly / monthly")
        compile_pool(self.expression)


@dataclass(frozen=True)
class PoolChange:
    name: str
    trade_date: str
    members: frozenset[str]
    added: frozenset[str]
    removed: frozenset[str]


@dataclass(frozen=True)
class Valuation:
    trade_date: str
    available_at: str
    pe: float | None
    pe_ttm: float | None
    pb: float | None


@dataclass
class ReferenceData:
    pools: tuple[PoolRequest, ...] = ()
    listed_from: dict[str, str] = field(default_factory=dict)
    events: dict = field(default_factory=lambda: defaultdict(list))
    valuations: dict = field(default_factory=dict)

    def interval(self, source, asset, effective_from, available_at, effective_to="", removed_at=""):
        start = max(effective_from, available_at)
        end = max(effective_to, removed_at)
        if end and end <= start:
            return
        self.events[start].append((source, asset, 1))
        if end:
            self.events[end].append((source, asset, -1))

    def valuation(self, code, day):
        if code not in self.valuations:
            raise ValueError(f"未声明指数估值 {code}")
        dates, observations = self.valuations[code]
        i = bisect_right(dates, day) - 1
        return observations[i] if i >= 0 else None


def _period(day, frequency):
    if frequency == "weekly":
        return date.fromisoformat(f"{day[:4]}-{day[4:6]}-{day[6:]}").isocalendar()[:2]
    return day[:6] if frequency == "monthly" else day


class UniverseClock:
    """Per-run cursor. Membership never mutates positions, orders or the pricing universe."""

    def __init__(self, data: ReferenceData):
        self.data = data
        self._days = sorted(data.events)
        self._offset = 0
        self._active = defaultdict(Counter)
        self._compiled = {p.name: compile_pool(p.expression) for p in data.pools}
        self._dirty = set(self._compiled)
        self._periods = {}
        self._current = {name: frozenset() for name in self._compiled}
        self._history = {name: [] for name in self._compiled}
        self.changes = {}

    def _evaluate(self, name):
        stack = []
        for key in self._compiled[name]:
            if key in _PRECEDENCE:
                b, a = stack.pop(), stack.pop()
                stack.append(a & b if key == "&" else a | b if key == "|" else a - b)
            else:
                stack.append(frozenset(self._active[key]))
        return stack[0]

    def advance(self, day):
        touched = set()
        self.changes = {}
        while self._offset < len(self._days) and self._days[self._offset] <= day:
            for source, asset, delta in self.data.events[self._days[self._offset]]:
                members = self._active[source]
                members[asset] += delta
                if members[asset] == 0:
                    del members[asset]
                touched.add(source)
            self._offset += 1
        self._dirty.update(k for k, tokens in self._compiled.items() if touched.intersection(tokens))
        for pool in self.data.pools:
            name = pool.name
            period = _period(day, pool.frequency)
            if self._periods.get(name) == period:
                continue
            self._periods[name] = period
            if name not in self._dirty:
                continue
            self._dirty.remove(name)
            old = self._current[name]
            new = self._evaluate(name)
            if old != new:
                added, removed = new - old, old - new
                self._current[name] = new
                self._history[name].append((day, added, removed))
                self.changes[name] = PoolChange(name, day, new, added, removed)
        return tuple(self.changes.values())

    def members(self, name, day):
        if name not in self._history:
            raise ValueError(f"未声明标的池 {name}")
        members = self._current[name]
        for changed, added, removed in reversed(self._history[name]):
            if changed <= day:
                break
            members = (members - added) | removed
        return members
