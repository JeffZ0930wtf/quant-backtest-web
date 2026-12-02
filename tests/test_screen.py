"""选股（screen）与仓位分配（allocate）的回归测试 —— 对应 CONTRACT §11。"""

from __future__ import annotations

import pandas as pd
import pytest

from app.backtest.unified import UnifiedBacktest
from app.market.scope import AssetRef, AssetType, MarketScope
from app.screener.screen import PanelScreener, allocate_weights
from app.strategy.api import Strategy

DATES = [f"202001{day:02d}" for day in range(1, 21)]


class DictLoader:
    """把内存里的行情当成数据源，顺便提供 codes 让 PanelScreener 知道有哪些标的。"""

    def __init__(self, frames):
        self.frames = dict(frames)
        self.codes = sorted(self.frames)

    def __call__(self, code):
        frame = self.frames.get(code)
        return None if frame is None else frame.copy()


def _bars(closes, *, volume=1_000_000.0, limit_up_on=None):
    rows = []
    previous = None
    for index, close in enumerate(closes):
        day = DATES[index]
        open_price = previous if previous is not None else close
        high = max(open_price, close)
        low = min(open_price, close)
        if limit_up_on is not None and index == limit_up_on:
            high = low = open_price = close = round(previous * 1.1, 4)
        rows.append(
            {
                "trade_date": day,
                "open": open_price,
                "high": high,
                "low": low,
                "close": close,
                "volume": volume,
                "amount": close * volume,
            }
        )
        previous = close
    return pd.DataFrame(rows)


def _screener(frames):
    return PanelScreener(loader=DictLoader(frames))


# ---------------------------------------------------------------- 选股本体
def test_screen_ranks_by_expression():
    frames = {
        "000001.SZ": _bars([10.0 + 0.2 * i for i in range(20)]),  # 强势
        "000002.SZ": _bars([10.0 for _ in range(20)]),  # 横盘
        "000003.SZ": _bars([20.0 - 0.2 * i for i in range(20)]),  # 弱势
    }
    result = _screener(frames).screen(
        "20200120", "close / REF(close,5) - 1", universe="local", order_by="score desc"
    )
    assert result.count == 3
    assert result.codes[0] == "000001.SZ"
    assert result.codes[-1] == "000003.SZ"
    assert [row.rank for row in result.rows] == [1, 2, 3]
    assert set(result.rows[0].fields) >= {"close", "amount"}


def test_screen_is_deterministic_and_cached():
    frames = {"000001.SZ": _bars([10.0 + 0.1 * i for i in range(20)])}
    screener = _screener(frames)
    first = screener.screen("20200120", "MA(close,5)", universe="local")
    second = screener.screen("20200120", "MA(close,5)", universe="local")
    assert first.cached is False
    assert second.cached is True
    assert first.codes == second.codes
    # 换一天必须重算
    third = screener.screen("20200110", "MA(close,5)", universe="local")
    assert third.cached is False
    assert third.as_of == "20200110"


def test_screen_does_not_look_ahead():
    """把后面的行情改掉，as_of 当天的选股结果不能变。"""
    base = [10.0 + 0.1 * i for i in range(20)]
    frames = {"000001.SZ": _bars(base)}
    score_before = _screener(frames).screen("20200110", "MA(close,5)", universe="local").rows[0].score

    tampered = list(base)
    tampered[15:] = [50.0, 60.0, 70.0, 80.0, 90.0]
    frames_after = {"000001.SZ": _bars(tampered)}
    score_after = _screener(frames_after).screen("20200110", "MA(close,5)", universe="local").rows[0].score
    assert score_before == pytest.approx(score_after, rel=1e-12)


def test_screen_excludes_suspended_and_one_price_limit_up():
    frames = {
        "000001.SZ": _bars([10.0 + 0.1 * i for i in range(20)]),
        "000002.SZ": _bars([10.0 + 0.1 * i for i in range(20)], volume=0.0),  # 停牌
        "000003.SZ": _bars([10.0 + 0.1 * i for i in range(20)], limit_up_on=19),  # 一字涨停
    }
    strict = _screener(frames).screen("20200120", "close", universe="local")
    assert strict.codes == ["000001.SZ"]
    loose = _screener(frames).screen("20200120", "close", universe="local", tradable=False, exclude_suspended=False)
    assert set(loose.codes) == {"000001.SZ", "000002.SZ", "000003.SZ"}


def test_screen_order_by_field_and_limit():
    frames = {
        "000001.SZ": _bars([10.0 + 0.1 * i for i in range(20)], volume=1e6),
        "000002.SZ": _bars([10.0 + 0.2 * i for i in range(20)], volume=5e6),
    }
    result = _screener(frames).screen("20200120", "close", universe="local", order_by="amount desc", limit=1)
    assert result.count == 2  # 命中总数
    assert len(result.rows) == 1  # 只返回 1 条
    assert result.codes == ["000002.SZ"]


def test_screen_rejects_bad_date_and_expression():
    screener = _screener({"000001.SZ": _bars([10.0] * 20)})
    with pytest.raises(ValueError, match="as_of"):
        screener.screen("2020-1-2-3", "close", universe="local")
    with pytest.raises(Exception, match="不支持的函数"):
        screener.screen("20200120", "FOO(close)", universe="local")


# ---------------------------------------------------------------- 仓位分配
def test_allocate_methods():
    rows = [
        {"code": "A", "score": 3.0, "amount": 100.0},
        {"code": "B", "score": 1.0, "amount": 300.0},
    ]
    equal = allocate_weights(rows, method="equal")
    assert equal == pytest.approx({"A": 0.5, "B": 0.5})
    scored = allocate_weights(rows, method="score")
    assert scored == pytest.approx({"A": 0.75, "B": 0.25})
    by_amount = allocate_weights(rows, method="amount")
    assert by_amount == pytest.approx({"A": 0.25, "B": 0.75})
    capped = allocate_weights(rows, method="equal", max_holdings=1)
    assert capped == {"A": 1.0}
    limited = allocate_weights(rows, method="equal", max_weight=0.4)
    assert limited == pytest.approx({"A": 0.4, "B": 0.4})


def test_allocate_empty_and_bad_method():
    assert allocate_weights([], method="equal") == {}
    with pytest.raises(ValueError, match="分配方式"):
        allocate_weights([{"code": "A"}], method="unknown")


# ---------------------------------------------------------------- 引擎接线
class ScreenTopStrategy(Strategy):
    key = "screen-top"
    label = "选股测试"

    def on_bar(self, ctx):
        if ctx.trade_date < "20200110" or ctx.in_position("000001.SZ"):
            return
        rows = ctx.screen(
            "close / REF(close,5) - 1",
            universe=["000001.SZ", "000002.SZ"],
            as_of=ctx.trade_date,
            order_by="score desc",
            limit=1,
        )
        if not rows:
            return
        weights = ctx.allocate(rows, method="equal")
        ctx.target_weights(weights)


def _run_engine(strategy, frames, *, codes, initial_cash=1_000_000.0, screener=None):
    assets = {f"stock:{code}": AssetRef(asset_type=AssetType.STOCK, code=code) for code in codes}
    market_data = {key: frames[asset.code] for key, asset in assets.items()}
    scope = MarketScope(
        assets=list(assets.values()),
        start_date=DATES[0],
        end_date=DATES[-1],
    )
    engine = UnifiedBacktest(initial_cash=initial_cash, screener=screener)
    return engine, engine.run(strategy, market_data, scope, assets)


def test_engine_screen_and_allocate_end_to_end():
    frames = {
        "000001.SZ": _bars([10.0 + 0.2 * i for i in range(20)]),
        "000002.SZ": _bars([10.0 for _ in range(20)]),
    }
    engine, result = _run_engine(
        ScreenTopStrategy(),
        frames,
        codes=["000001.SZ", "000002.SZ"],
        screener=_screener(frames),
    )
    assert engine.screen_calls, "选股调用应被记录下来（CONTRACT §11.6）"
    assert engine.screen_calls[-1]["count"] == 2
    bought = [trade for trade in result.trades if trade.side == "buy"]
    assert bought, "选股 + 分配后应该真的买入"
    assert bought[0].asset.code == "000001.SZ"


def test_engine_screen_without_screener_raises():
    frames = {"000001.SZ": _bars([10.0 + 0.2 * i for i in range(20)])}
    # 引擎没有 screener 时，策略里的 ctx.screen 必须直接报错，而不是静默返回空列表
    engine = UnifiedBacktest()
    scope = MarketScope(assets=[AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")], start_date=DATES[0], end_date=DATES[-1])
    with pytest.raises(RuntimeError, match="没有配置选股器"):
        engine.run(
            ScreenTopStrategy(),
            {"stock:000001.SZ": frames["000001.SZ"]},
            scope,
            {"stock:000001.SZ": AssetRef(asset_type=AssetType.STOCK, code="000001.SZ")},
        )


class LimitUpChaser(Strategy):
    key = "limit-up-chaser"
    params = {"allow": False}

    def on_bar(self, ctx):
        if ctx.trade_date != "20200103":
            return
        ctx.buy("000001.SZ", weight=1.0, allow_limit_up=bool(self.param("allow", False)))


def test_limit_up_buy_is_blocked_by_default_and_can_be_opened():
    # 第 4 根（20200104）是一字涨停：买入单在 20200103 收盘挂出、次日开盘成交
    frames = {"000001.SZ": _bars([10.0, 10.1, 10.2, 10.2, 11.0, 11.0, 11.0], limit_up_on=3)}

    blocked_engine, blocked = _run_engine(LimitUpChaser({"allow": False}), frames, codes=["000001.SZ"])
    assert blocked_engine.block_reason(blocked_engine.resolve("000001.SZ"), "20200104") == "limit_up"
    assert all(trade.trade_date != "20200104" for trade in blocked.trades), "一字涨停当天不该成交"

    open_engine, opened = _run_engine(LimitUpChaser({"allow": True}), frames, codes=["000001.SZ"])
    buys = [trade for trade in opened.trades if trade.side == "buy"]
    assert buys, "允许涨停买入时应该成交"
    assert buys[0].trade_date == "20200104"
    assert buys[0].reason == "limit_up_open"

# ---------------------------------------------------------------- HTTP 接口
def _write_parquet(data_dir, code, frame):
    path = data_dir / "stock" / "daily" / f"code={code}" / "data.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path, index=False)


def test_screen_api_run_and_fields(tmp_path):
    from fastapi.testclient import TestClient

    from app.core.config import PathSettings, Settings
    from app.main import create_app

    data_dir = tmp_path / "data"
    _write_parquet(data_dir, "000001.SZ", _bars([10.0 + 0.2 * i for i in range(20)]))
    _write_parquet(data_dir, "000002.SZ", _bars([10.0 for _ in range(20)]))
    client = TestClient(
        create_app(Settings(paths=PathSettings(data_dir=data_dir, result_dir=tmp_path / "results")))
    )

    response = client.post(
        "/screen/run",
        json={
            "expression": "close / REF(close,5) - 1",
            "as_of": "20200120",
            "universe": "local",
            "order_by": "score desc",
            "limit": 10,
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == 2
    assert body["rows"][0]["code"] == "000001.SZ"
    assert body["rows"][0]["rank"] == 1
    assert "score" in body["rows"][0]
    assert body["local_codes"] == 2

    bad = client.post("/screen/run", json={"expression": "FOO(close)", "as_of": "20200120", "universe": "local"})
    assert bad.status_code == 400
    assert "表达式有误" in bad.json()["detail"]

    bad_date = client.post("/screen/run", json={"expression": "close", "as_of": "2020-13-45", "universe": "local"})
    assert bad_date.status_code == 400

    fields = client.get("/screen/fields")
    assert fields.status_code == 200
    assert any(item["name"] == "amount" for item in fields.json()["columns"])


# ---------------------------------------------------------------- 布尔筛选
def test_screen_boolean_filter_and_logic():
    frames = {
        "000001.SZ": _bars([10.0 + 0.5 * i for i in range(20)]),   # 一路涨
        "000002.SZ": _bars([20.0 for _ in range(20)]),            # 横盘
        "000003.SZ": _bars([20.0 - 0.5 * i for i in range(20)]),   # 一路跌
    }
    screener = _screener(frames)
    hit = screener.screen("20200120", "close > MA(close,5)", universe="local")
    assert hit.count == 1 and hit.codes == ["000001.SZ"]  # 只有一路涨的那只站在 5 日线之上

    both = screener.screen(
        "20200120",
        "close > 15 and volume > 0",
        universe="local",
        use_cache=False,
    )
    assert set(both.codes) == {"000001.SZ", "000002.SZ"}  # 收 19.5 与 20；下跌那只收 10.5

    either = screener.screen(
        "20200120",
        "close > MA(close,5) or close < MA(close,5)",
        universe="local",
        use_cache=False,
    )
    # 横盘那只 close == MA(close,5)，两边都不成立，被过滤掉
    assert either.codes == ["000001.SZ", "000003.SZ"]

    negated = screener.screen(
        "20200120",
        "not (close > 15)",
        universe="local",
        use_cache=False,
    )
    assert negated.count == 1 and negated.codes == ["000003.SZ"]


def test_screen_order_by_expression():
    frames = {
        "000001.SZ": _bars([10.0 + 0.1 * i for i in range(20)]),   # 20 日涨幅小
        "000002.SZ": _bars([10.0 + 0.4 * i for i in range(20)]),   # 20 日涨幅大
        "000003.SZ": _bars([10.0 + 0.2 * i for i in range(20)]),
    }
    result = _screener(frames).screen(
        "20200120",
        "close > 0",
        universe="local",
        order_by="ROC(close,10) desc",
        fields=("close",),
    )
    assert result.count == 3
    assert result.codes[0] == "000002.SZ"
    assert result.rows[0].fields["ROC(close,10)"] is not None


def test_expression_rejects_unknown_symbol():
    from app.indicators.expression import ExpressionError, compute
    import pytest as _pytest

    frame = _bars([10.0 + i for i in range(20)])
    with _pytest.raises(ExpressionError):
        compute("close > MA(close,5) and foo", frame)


# ---------------------------------------------------------------- 板块
def test_board_classification():
    from app.universe.board import classify, label, normalize_boards

    assert classify("600519.SH") == "main"
    assert classify("000001.SZ") == "main"
    assert classify("300750.SZ") == "chinext"
    assert classify("688981.SH") == "star"
    assert classify("920305.BJ") == "bse"
    assert classify("830799.BJ") == "bse"
    assert classify("etf:512100.SH") == "other"
    assert label("bse") == "北交所"
    assert normalize_boards(["双创"]) == {"chinext", "star"}
    assert normalize_boards("创业板,科创板") == {"chinext", "star"}
    with pytest.raises(ValueError):
        normalize_boards(["不存在的板块"])


def test_screen_filters_by_board():
    frames = {
        "600519.SH": _bars([10.0 + 0.3 * i for i in range(20)]),
        "300750.SZ": _bars([10.0 + 0.3 * i for i in range(20)]),
        "688981.SH": _bars([10.0 + 0.3 * i for i in range(20)]),
        "920305.BJ": _bars([10.0 + 0.3 * i for i in range(20)]),
    }
    screener = _screener(frames)
    both = screener.screen("20200120", "close > 0", universe="local", boards=["双创"], use_cache=False)
    assert set(both.codes) == {"300750.SZ", "688981.SH"}
    assert both.board_summary == {"chinext": 1, "star": 1}

    no_bse = screener.screen(
        "20200120", "close > 0", universe="local", exclude_boards=["bse"], use_cache=False
    )
    assert "920305.BJ" not in no_bse.codes
    assert all("board" in row.fields for row in no_bse.rows)

    api = screener.screen("20200120", "close > 0", universe="local", boards=["main"], use_cache=False)
    assert api.codes == ["600519.SH"]
