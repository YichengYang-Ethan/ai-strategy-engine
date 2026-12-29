import pytest
from pydantic import ValidationError
from support import make

from strategy_engine.domain.strategy import WEEKDAYS


@pytest.mark.parametrize(
    "over",
    [
        dict(exit=dict(stop_loss_price=0.70)),
        dict(exit=dict(stop_loss_price=0.36, take_profit_price=0.6)),
        dict(exit=dict(take_profit_price=0.30)),
        dict(risk=dict(max_daily_exposure_usd=50)),
        dict(entry=[dict(type="halftime_score", team_is="losing")], schedule=dict(time="09:00", days=WEEKDAYS)),
        dict(schedule=dict(time="9am", days=WEEKDAYS)),
        dict(universe=dict(venue="predictit")),
    ],
    ids=["stop over target", "stop over entry", "target under entry", "cap under size", "halftime scan",
         "bad time", "unknown venue"],
)  # fmt: skip
def test_contradictions_are_rejected(over):
    with pytest.raises(ValidationError):
        make(**over)
