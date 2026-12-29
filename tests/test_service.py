import pytest
from support import T0, FakeScores, FakeVenue, make, q
from test_drafting import Scripted, reply

from strategy_engine.adapters.sqlite_store import SqliteStore
from strategy_engine.application.service import NotAllowed, Service


def service(venue, *answers):
    return Service(
        SqliteStore(), {venue.venue: venue}, FakeScores(), Scripted(*answers), lambda: T0, SqliteStore
    )


def test_chat_drafts_and_only_activate_starts_it():
    svc = service(FakeVenue(q(0.33, 0.34)), reply())
    _, sid = svc.chat([("user", "buy the Lakers")], None)
    assert svc.status(sid).strategy.status == "draft"
    assert svc.activate(sid).markets == 1 and svc.status(sid).strategy.status == "active"


def test_an_edit_waits_for_activation():
    svc = service(FakeVenue(q(0.33, 0.34)), reply(), reply())
    _, sid = svc.chat([("user", "buy the Lakers")], None)
    svc.activate(sid)
    svc.chat([("user", "half the size")], sid)
    s = svc.status(sid)
    assert s.strategy.live_version == 1 and s.draft_version == 2


def test_preview_leaves_no_trace():
    svc = service(FakeVenue(q(0.33, 0.34)), reply())
    _, sid = svc.chat([("user", "buy the Lakers")], None)
    assert len(svc.preview(sid).would_buy) == 1
    assert not svc.status(sid).positions


def test_what_the_state_does_not_allow_is_refused():
    svc = service(FakeVenue(), reply())
    sid = svc._store.create(make(), "test", T0)
    for action in (svc.activate, svc.pause, svc.resume):
        with pytest.raises(NotAllowed):
            action(sid)
