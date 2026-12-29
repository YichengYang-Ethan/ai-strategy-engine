"""Orders on Kalshi, on the demo exchange or the real one. https://docs.kalshi.com"""

from __future__ import annotations

import base64
import time
from collections.abc import Mapping
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal
from pathlib import Path
from typing import Any

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.padding import MGF1, PSS
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey

from ..domain.fills import Fill
from ..domain.records import Ticket
from ..ports import OrderNotSeen, OrderRejected, OutcomeUnknown, SourceUnavailable

D = Decimal
DEMO = "https://demo-api.kalshi.co"
LIVE = "https://api.elections.kalshi.com"
ROOT = "/trade-api/v2"
LOOK_BACK = 60  # seconds of clock difference allowed when searching for an order


class KeyProblem(ValueError):
    """The API key is missing or unsafe. The message tells the user what to do."""


class KalshiOrders:
    def __init__(self, host: str, key_id: str, pem: bytes, transport: httpx.BaseTransport | None = None):
        signer = serialization.load_pem_private_key(pem, password=None)
        if not isinstance(signer, Ed25519PrivateKey | RSAPrivateKey):
            raise KeyProblem("the key must be Ed25519 or RSA")
        self._signer = signer
        self._owner = key_id
        self._http = httpx.Client(base_url=host, timeout=10, transport=transport)

    @classmethod
    def from_files(cls, host: str, id_file: Path, key_file: Path) -> KalshiOrders:
        if not (id_file.exists() and key_file.exists()):
            raise KeyProblem("it has no API key yet")
        if key_file.stat().st_mode & 0o077:
            raise KeyProblem(f"other users can read the private key. Run: chmod 600 {key_file}")
        try:
            return cls(host, id_file.read_text().strip(), key_file.read_bytes())
        except (ValueError, TypeError) as e:
            raise KeyProblem(f"{key_file} is not a readable private key") from e

    def send(self, t: Ticket) -> Fill | None:
        """A buy fills completely or not at all. A sell takes what it can and never sells more than is held."""
        buying = t.side == "buy"
        body = {
            "ticker": t.market_id,
            "client_order_id": t.id,
            "side": "bid" if buying else "ask",
            "count": str(t.qty),
            "price": f"{t.limit:.4f}",
            "time_in_force": "fill_or_kill" if buying else "immediate_or_cancel",
            "reduce_only": not buying,
            "self_trade_prevention_type": "taker_at_cross",
        }
        try:
            r = self._call("POST", "/portfolio/events/orders", json=body)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise OrderRejected(f"not sent, {type(e).__name__}") from e
        except httpx.TransportError as e:
            raise OutcomeUnknown(type(e).__name__) from e
        if r.status_code >= 500 or r.is_redirect:
            raise OutcomeUnknown(f"HTTP {r.status_code}")
        if not r.is_success:
            problem = _problem(r)
            if "insufficient resting volume" in problem:
                return None  # the price moved or the book was too thin, so nothing was bought
            if "order already exists" in problem:
                raise OutcomeUnknown(problem)
            raise OrderRejected(problem)
        try:
            a = r.json()
            n = D(a["fill_count"])
            return _fill(t, n, n * D(a["average_fill_price"]), n * D(a["average_fee_paid"])) if n else None
        except (ValueError, KeyError, ArithmeticError) as e:
            raise OutcomeUnknown(f"unreadable answer, {type(e).__name__}") from e

    def find(self, t: Ticket) -> Fill | None:
        query = {"ticker": t.market_id, "min_ts": t.ts - LOOK_BACK, "limit": 200}
        orders = self._read("/portfolio/orders", query)["orders"]
        o = next((o for o in orders if o["client_order_id"] == t.id), None)
        if o is None or o["status"] == "resting":
            raise OrderNotSeen(t.id)
        n = D(o["fill_count_fp"])
        if not n:
            return None
        cost = D(o["taker_fill_cost_dollars"]) + D(o["maker_fill_cost_dollars"])
        fee = D(o["taker_fees_dollars"]) + D(o["maker_fees_dollars"])
        # A sale is reported as the NO contracts it bought, at one minus the price
        return _fill(t, n, cost if t.side == "buy" else n - cost, fee)

    def cash(self) -> Decimal:
        return D(self._read("/portfolio/balance")["balance_dollars"])

    def holdings(self) -> dict[str, Decimal]:
        """Contracts held per market. Negative means NO."""
        out: dict[str, Decimal] = {}
        cursor = ""
        while True:
            page = self._read("/portfolio/positions", {"limit": 1000, "cursor": cursor})
            out |= {p["ticker"]: D(p["position_fp"]) for p in page["market_positions"] if D(p["position_fp"])}
            cursor = page.get("cursor") or ""
            if not cursor:
                return out

    def _read(self, path: str, params: Mapping[str, Any] | None = None) -> Any:
        try:
            r = self._call("GET", path, params=dict(params or {}))
        except httpx.TransportError as e:
            raise SourceUnavailable(f"Kalshi account: {type(e).__name__}") from e
        if not r.is_success:
            raise SourceUnavailable(f"Kalshi account: {_problem(r)}")
        return r.json()

    def _call(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """Signs the time, the method and the path without its query. One try."""
        ms = str(int(time.time() * 1000))
        text = f"{ms}{method}{ROOT}{path}".encode()
        if isinstance(self._signer, Ed25519PrivateKey):
            signature = self._signer.sign(text)
        else:
            pss = PSS(mgf=MGF1(hashes.SHA256()), salt_length=PSS.DIGEST_LENGTH)
            signature = self._signer.sign(text, pss, hashes.SHA256())
        headers = {
            "KALSHI-ACCESS-KEY": self._owner,
            "KALSHI-ACCESS-TIMESTAMP": ms,
            "KALSHI-ACCESS-SIGNATURE": base64.b64encode(signature).decode(),
        }
        return self._http.request(method, ROOT + path, headers=headers, **kwargs)


def _fill(t: Ticket, n: Decimal, notional: Decimal, fee: Decimal) -> Fill:
    """Positions are whole contracts. A split contract is rounded so that we never think we hold too much."""
    rounding = ROUND_FLOOR if t.side == "buy" else ROUND_CEILING
    return Fill(int(n.to_integral_value(rounding)), notional, fee)


def _problem(r: httpx.Response) -> str:
    try:
        return f"HTTP {r.status_code} {r.json()['error']['code'].replace('_', ' ')}"
    except (ValueError, KeyError, TypeError, AttributeError):
        return f"HTTP {r.status_code}"
