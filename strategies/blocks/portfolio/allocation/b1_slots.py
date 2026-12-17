"""B1 新仓和补仓。先核对剩余名额与未成交委托，有实际需求才调用选股和买点函数。"""

from typing import Any

from strategies.blocks.portfolio.allocation.equal_slots import allocated_weight, available_slots


_BOOK = "main"


def fill_vacancies(ctx, positions, plan, market, params, orders, eligible_candidates, rank):
    full_exits = plan.full
    max_positions = int(params["max_positions"])
    occupied_positions, free = available_slots(max_positions, positions, orders.pending_entries.values())

    readd_positions = []
    if params["readd_on_signal"]:
        pending_readd_assets = set(orders.pending_readds.values())
        for key, position in positions.items():
            rules = orders.positions.get(key)
            if (
                key not in full_exits
                and rules is not None
                and rules.rearm
                and key not in pending_readd_assets
                and ctx.trade_date > orders.last_sell_dates.get(key, "")
                and not orders.has_pending_sale(key)
            ):
                readd_positions.append((key, position))

    restore = orders.reduced_entries if market.restored else {}
    if free <= 0 and not readd_positions and not restore:
        return

    candidate_rows = eligible_candidates(ctx)
    eligible_assets = {
        str(row["asset"])
        for row in candidate_rows
        if ctx.trade_date > orders.last_sell_dates.get(str(row["asset"]), "")
    }

    for key, fraction in tuple(restore.items()):
        if (key in eligible_assets and key in positions and key not in full_exits
                and key not in orders.pending_entries.values() and not orders.has_pending_sale(key)):
            needed = ctx.normalize_quantity(positions[key].quantity * (1 / fraction - 1))
            if needed > 0:
                oid = ctx.buy(key, quantity=needed, book_id=_BOOK, reason="b1_restore",
                              timing="same_close", tif="DAY")
                orders.pending_entries[oid] = key

    for key, position in readd_positions:
        _queue_readd(ctx, orders, key, position.quantity, eligible_assets)

    if free <= 0:
        return
    candidates = [
        (str(row["asset"]), str(row["code"]))
        for row in candidate_rows
        if str(row["asset"]) not in occupied_positions
        and ctx.trade_date > orders.last_sell_dates.get(str(row["asset"]), "")
    ]

    if not candidates:
        return
    picked = rank(candidates, free, ctx.trade_date)
    for key, _code in picked:
        order_id = ctx.buy(
            key,
            weight=allocated_weight(market, 1.0 / max_positions),
            book_id=_BOOK,
            reason="b1_half" if market.size < 1 else "b1_entry",
            timing="same_close",
            tif="DAY",
        )
        orders.pending_entries[order_id] = key


def _queue_readd(ctx: Any, orders, asset: str, quantity: float, eligible_assets: set[str]) -> None:
    rules = orders.positions.get(asset)
    if rules is None or not rules.rearm or asset in orders.pending_readds.values():
        return
    if asset not in eligible_assets or ctx.trade_date <= orders.last_sell_dates.get(asset, ""):
        return
    if orders.has_pending_sale(asset):
        return
    needed = ctx.normalize_quantity(max(0.0, rules.slot_quantity - quantity))
    if needed <= 0:
        return
    order_id = ctx.buy(
        asset,
        quantity=needed,
        book_id=_BOOK,
        reason="b1_readd",
        timing="same_close",
        tif="DAY",
    )
    orders.pending_readds[order_id] = asset
