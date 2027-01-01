"""Hundreds of random strategies on random prices, checked by a second reading of the rules.

The checks below don't call the engine's own rule functions. They work out from the quotes what should have happened.
"""

import random
from collections import defaultdict
from decimal import Decimal as D

import pytest
from pydantic import ValidationError
from support import T0, Rig, make, q

from strategy_engine.domain.calendar import trading_day
from strategy_engine.domain.market import Book

MARKETS = ["G-LAL", "G-BOS", "H-NYK", "H-MIA"]
STEP, STEPS = 60, 70
HOLDS = {
    "below": lambda x, v: x < v,
    "above": lambda x, v: x > v,
    "at_least": lambda x, v: x >= v,
    "at_most": lambda x, v: x <= v,
}


def cents(rng, low, high):
    return round(rng.randint(low, high) / 100, 2)


def random_spec(rng):
    """Draws again when validation refuses the draw, for example a stop above the entry price."""
    while True:
        try:
            return draw_spec(rng)
        except ValidationError:
            continue


def draw_spec(rng):
    entry = []
    if rng.random() < 0.7:
        entry.append(dict(type="price_level", op=rng.choice(list(HOLDS)), value=cents(rng, 10, 90)))
    if not entry or rng.random() < 0.4:
        way = rng.choice(["up_more_than", "down_more_than"])
        move = dict(type="price_change", op=way, points=cents(rng, 2, 12), window_minutes=rng.randint(1, 10))
        entry.append(move)
    exits = dict(
        take_profit_price=None,
        stop_loss_price=cents(rng, 5, 60) if rng.random() < 0.4 else None,
        max_hold_minutes=rng.randint(2, 60) if rng.random() < 0.3 else None,
    )
    match rng.randint(0, 2):
        case 0:
            exits["take_profit_price"] = cents(rng, 40, 95)
        case 1:
            exits["take_profit_points"] = cents(rng, 2, 20)
    if not exits["stop_loss_price"] and rng.random() < 0.5:
        exits["stop_loss_points"] = cents(rng, 2, 20)
    size = rng.choice([5, 20, 50, 100])
    risk = dict(
        max_open_positions=rng.randint(1, 4),
        max_entries_per_market=rng.randint(1, 3),
        one_team_per_game=rng.random() < 0.5,
        max_spread=cents(rng, 1, 10),
        max_slippage=cents(rng, 0, 5),
        max_daily_exposure_usd=size * rng.randint(1, 4) if rng.random() < 0.4 else None,
        max_daily_loss_usd=rng.choice([10, 50]) if rng.random() < 0.4 else None,
    )
    match = rng.choice(["all", "any"])
    return make(
        universe=dict(team=None), entry_match=match, entry=entry, position_usd=size, exit=exits, risk=risk
    )


def random_quotes(rng):
    """Both teams of two games. Prices drift, jump, lose a side of the book, and settle at the end."""
    price = {"G": rng.uniform(0.1, 0.9), "H": rng.uniform(0.1, 0.9)}
    start = T0 + rng.choice([0, 6 * 3600])  # some runs cross midnight in New York
    for i in range(STEPS):
        for game, p in price.items():
            jump = rng.choice([-0.15, 0.15]) if rng.random() < 0.03 else 0
            price[game] = min(0.98, max(0.02, p + rng.gauss(0, 0.015) + jump))
        for m in MARKETS:
            p = price[m[0]] if m in ("G-LAL", "H-NYK") else 1 - price[m[0]]
            half = rng.choice([0.005, 0.01, 0.03])
            bid, ask = round(max(0.01, p - half), 2), round(min(0.99, p + half), 2)
            bid, ask = min(bid, ask - 0.01), ask
            gone = rng.random()
            yield q(
                None if gone < 0.03 or bid <= 0 else round(bid, 2),
                None if gone > 0.97 else ask,
                t=start - T0 + i * STEP,
                market_id=m,
            )
    for m in MARKETS:
        won = (price[m[0]] > 0.5) == (m in ("G-LAL", "H-NYK"))
        yield q(None, None, t=start - T0 + STEPS * STEP, market_id=m, tradable=False, payout=D(int(won)))


def rule_holds(spec, quote, mids):
    """The entry rule, read again from the spec and the raw quotes."""
    if quote.bid is None or quote.ask is None:
        return False
    hits = []
    for c in spec.entry:
        if c.type == "price_level":
            hits.append(HOLDS[c.op](quote.ask, D(str(c.value))))
        else:
            window = c.window_minutes * 60
            limit = D(str(spec.risk.max_spread))
            old = [m for t, m, wide in mids if -90 <= t - (quote.ts - window) <= 0 and wide <= limit]
            move = mids[-1][1] - old[-1] if old else D(0)
            hits.append((move if c.op == "up_more_than" else -move) > D(str(c.points)))
    return all(hits) if spec.entry_match == "all" else any(hits)


@pytest.mark.parametrize("block", range(10))
def test_every_trade_follows_the_rules(block):
    traded = 0
    for seed in range(block * 50, block * 50 + 50):
        traded += check_one(random.Random(seed), seed)
    assert traded > 20  # a run in which nothing trades proves nothing


def two_levels(quote, size):
    """The best price, and one two cents worse behind it."""
    bids = [(p, size) for p in (quote.bid, quote.bid - D("0.02")) if p > 0] if quote.bid else []
    asks = [(p, size) for p in (quote.ask, quote.ask + D("0.02")) if p < 1] if quote.ask else []
    return Book(bids, asks)


def check_one(rng, seed):
    spec, depth = random_spec(rng), rng.choice([3, 40, 100_000])
    rig = Rig(spec, book=lambda x: two_levels(x, D(depth)))
    risk, exits, why = spec.risk, spec.exit, f"seed {seed}: {spec.model_dump_json()}"
    mids, spent, before = defaultdict(list), defaultdict(D), []
    for quote in random_quotes(rng):
        m, was_active = quote.market.id, rig.status == "active"
        if quote.mid is not None:
            mids[m].append((quote.ts, quote.mid, quote.ask - quote.bid))
        blocked = sum(rig.engine.blocked.values())
        after = rig.feed(quote)
        held = next((p for p in before if p.market_id == m and p.is_open), None)
        new = after[len(before) :]
        holds = rule_holds(spec, quote, mids[m])

        for p in new:
            spent[trading_day(quote.ts)] += p.cost
            assert was_active and holds and held is None and p.market_id == m, why
            assert p.cost <= D(str(spec.position_usd)), why
            assert quote.ask - quote.bid <= D(str(risk.max_spread)), why
            assert p.entry_price <= quote.ask + D(str(risk.max_slippage)), why
            assert not exits.stop_loss_price or quote.bid > D(str(exits.stop_loss_price)), why
            assert not exits.take_profit_price or quote.bid < D(str(exits.take_profit_price)), why
            assert not exits.take_profit_points or quote.ask + D(str(exits.take_profit_points)) < 1, why
        if was_active and rig.status == "active" and holds and held is None and not new:
            used = sum(p.market_id == m for p in before) >= risk.max_entries_per_market
            assert used or sum(rig.engine.blocked.values()) > blocked, f"skipped without a reason, {why}"

        is_open = [p for p in after if p.is_open]
        assert len(is_open) <= risk.max_open_positions, why
        assert all(sum(p.market_id == x for p in after) <= risk.max_entries_per_market for x in MARKETS), why
        if risk.one_team_per_game:
            assert len({p.event_id for p in is_open}) == len(is_open), why
        if risk.max_daily_exposure_usd:
            assert spent[trading_day(quote.ts)] <= D(str(risk.max_daily_exposure_usd)), why

        if held:
            check_exit(quote, held, next(p for p in after if p.id == held.id), exits, depth, why)
        before = after
    assert not [p for p in before if p.is_open], why
    return len(before)


def check_exit(quote, was, now, exits, depth, why):
    if quote.payout is not None:
        assert now.proceeds == was.proceeds + was.qty * quote.payout, why
        return
    sold, bid = was.qty - now.qty, quote.bid
    target = was.entry_price + D(str(exits.take_profit_points)) if exits.take_profit_points else None
    target = D(str(exits.take_profit_price)) if exits.take_profit_price else target
    floor = was.entry_price - D(str(exits.stop_loss_points)) if exits.stop_loss_points else None
    floor = D(str(exits.stop_loss_price)) if exits.stop_loss_price else floor
    stop = bid is not None and floor is not None and bid <= floor
    profit = bid is not None and target is not None and bid >= target
    late = exits.max_hold_minutes and quote.ts - was.opened_at >= exits.max_hold_minutes * 60
    prices = [p for p in (bid, bid - D("0.02")) if p > 0] if bid else []
    if not stop and profit:
        prices = [p for p in prices if p >= target]  # a take profit never sells for less than its price
    elif not stop and not late:
        prices = []
    assert sold == min(was.qty, depth * len(prices)), why
    if sold:
        assert was.proceeds < now.proceeds <= was.proceeds + sold * bid, why
