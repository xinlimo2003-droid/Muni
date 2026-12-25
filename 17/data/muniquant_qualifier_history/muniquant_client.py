"""Python client for the muniQuant finals market API (the server's guide: <server>/api/guide), for participant bots.

Put this file next to your bot (download it from <server>/api/client.py) and import it:

    from muniquant_client import Client    # this file next to your bot
    # from client import Client            # or: from the root of the repository

    with Client("http://127.0.0.1:8000", api_key="...") as c:
        c.wait_for_start()            # until the round starts
        m = c.market()
        print("bid", m["bid"], "ask", m["ask"])
        c.buy(1, m["bid"])            # limit: 1 lot at the bid (no price = market)
        c.cancel_all()                # cancel it again
        for msg in c.stream():        # live feed, one tick per step
            if msg["type"] == "tick":
                print(msg["day"], msg["mid"], [n["headline"] for n in msg["news"]])
            elif msg["type"] == "finished":
                s = c.season()        # in a season the next quarter follows
                if not s.get("enabled") or s.get("done"):
                    break

`stream(until_done=True)` ends by itself instead: after `finished` in a single round, after the last quarter's `season`
message in a season.

What it does for you, and nothing more (rulebook Section 4: no strategy here):
- sends the X-API-Key header on every call;
- gives every order a request_id, so a retry after a timeout or a lost answer is answered with the first result
  (also when the retry arrives while the first request is still being processed);
- waits and retries when the server answers HTTP 429 (over the order-action limit: nothing changed, open orders stay),
  at least as long as the server's Retry-After header asks;
- turns error answers into exceptions with the server's message (Rejected for 422, RateLimited for 429, ...) and
  network failures into ServerUnavailable; all of them are APIError;
- reconnects the WebSocket feed with since=<seq> and fills the gap from GET /ticks, so a bot misses no tick.

Throttling, retries and reconnects are logged on the logger "muniquant_client" (warnings show on stderr by default;
logging.basicConfig(level=logging.INFO) shows more).

Needs httpx; stream() also needs websockets (13 or later). Both are in requirements.txt.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Callable, Iterator, Literal

import httpx

LOT_T = 25   # tonnes per lot

__all__ = ["Client", "APIError", "Unauthorized", "NotFound", "Conflict", "Rejected", "RateLimited",
           "ServerUnavailable"]

log = logging.getLogger("muniquant_client")

Side = Literal["buy", "sell"]


class APIError(Exception):
    """The server refused a call (or, as ServerUnavailable, could not be reached).

    status: the HTTP status (0 = no answer came). detail: the server's message, one readable sentence. errors: the
    field errors of a malformed request (a list, else None). retry_after: seconds the server asked to wait (429)."""

    def __init__(self, status: int, detail: Any, method: str = "", path: str = "", *, errors: list | None = None,
                 retry_after: float | None = None):
        self.status, self.detail, self.method, self.path = status, detail, method, path
        self.errors, self.retry_after = errors, retry_after
        super().__init__(f"{method} {path}: HTTP {status}: {detail}".strip() if status else
                         f"{method} {path}: {detail}".strip())


class Unauthorized(APIError):
    """401: missing or unknown API key."""


class NotFound(APIError):
    """404: e.g. an order id that is not yours or no longer resting."""


class Conflict(APIError):
    """409: not possible in this state of the round (e.g. candles in a round without one-second updates), or a
    request_id that was already used for a different order."""


class Rejected(APIError):
    """422: the order or setting breaks a rule (lot size, position limit, gross cap, loss limit, margin, market closed,
    round paused, ...). Nothing changed."""


class RateLimited(APIError):
    """429: still over the order-action limit after all retries. Nothing changed; open orders stay."""


class ServerUnavailable(APIError, ConnectionError):
    """No answer from the server: connection refused, timeout, connection dropped, or the live feed could not be
    reopened (status 0). Also a ConnectionError, so `except ConnectionError` catches it. The network error behind it
    is in `__cause__`."""


_ERRORS = {401: Unauthorized, 404: NotFound, 409: Conflict, 422: Rejected, 429: RateLimited}


class Client:
    """One participant's connection to the market.

    url: the server, e.g. http://127.0.0.1:8000 (from the organiser).
    api_key: your key (`X-API-Key`); a one-time sign-in code can be swapped for it with `Client.sign_in`.
    timeout: seconds per HTTP request.
    retries: how often a call is repeated after HTTP 429 or a network error (only where repeating is safe).
    backoff: the first wait in seconds; it doubles on every retry. After HTTP 429 the client waits at least as long
        as the server's Retry-After header says.
    http, connect, sleep: for tests (an httpx.Client such as FastAPI's TestClient, a WebSocket opener, a sleep).

    `throttled` counts the HTTP 429 answers the client waited out. `last_refusal` keeps the Rejected error that
    stopped the last target_position() or set_exposure() early (None if it reached its target). `feed_account` is the
    account the live feed signed in as (stream(); None until the server confirmed the key).
    """

    def __init__(self, url: str, api_key: str, *, timeout: float = 5.0, retries: int = 3, backoff: float = 0.25,
                 http: httpx.Client | None = None, connect: Callable[[str], Any] | None = None,
                 sleep: Callable[[float], None] = time.sleep):
        self.url = url.rstrip("/")
        self.api_key = api_key
        self.retries, self.backoff, self.sleep = retries, backoff, sleep
        self._own_http = http is None
        self.http = http if http is not None else httpx.Client(base_url=self.url, timeout=timeout)
        self._connect = connect or self._websocket
        self.throttled = 0
        self.last_refusal: Rejected | None = None
        self.feed_account: str | None = None

    # ---- sign-in ---------------------------------------------------------------------------------------------------
    @staticmethod
    def sign_in(url: str, code: str, *, http: httpx.Client | None = None, **kwargs) -> "Client":
        """Swap the code of a personal sign-in link (`.../#c=<code>`) for an API key. Each code works once."""
        h = http if http is not None else httpx.Client(base_url=url.rstrip("/"), timeout=kwargs.get("timeout", 5.0))
        try:
            r = h.post("/session", json={"code": code})
        except httpx.TransportError as exc:
            raise ServerUnavailable(0, f"no answer from the server ({_why(exc)})", "POST", "/session") from exc
        finally:
            if http is None:
                h.close()
        if r.status_code != 200:
            raise _error(r, "POST", "/session")
        body = r.json()
        if body.get("role") != "player":
            raise APIError(r.status_code, "this is an organiser link, not a player link", "POST", "/session")
        return Client(url, body["api_key"], http=http, **kwargs)

    # ---- low level ---------------------------------------------------------------------------------------------------
    def request(self, method: str, path: str, *, json_body: Any = None, params: dict | None = None,
                retry: bool = True) -> Any:
        """One API call; returns the decoded JSON answer.

        Retries after HTTP 429 always (the server changed nothing), waiting at least the server's Retry-After, and
        after a network error only when `retry` is true (reads, and orders with a request_id). Raises an APIError
        subclass when the server refuses the call, ServerUnavailable when no answer came."""
        wait = self.backoff
        for attempt in range(self.retries + 1):
            last = attempt == self.retries
            try:
                r = self.http.request(method, path, json=json_body, params=params,
                                      headers={"X-API-Key": self.api_key})
            except httpx.TransportError as exc:
                if not retry or last:
                    raise ServerUnavailable(0, f"no answer from the server ({_why(exc)})", method, path) from exc
                log.warning("%s %s: no answer (%s), retrying in %.2f s", method, path, _why(exc), wait)
                self.sleep(wait)
                wait *= 2
                continue
            if r.status_code == 429 and not last:
                pause = max(wait, _retry_after(r) or 0.0)
                self.throttled += 1
                log.warning("%s %s: HTTP 429, over the order-action limit; waiting %.2f s, then the same call again",
                            method, path, pause)
                self.sleep(pause)
                wait *= 2
                continue
            if r.status_code >= 400:
                raise _error(r, method, path)
            return r.json()
        raise AssertionError("unreachable")

    # ---- reading the market -----------------------------------------------------------------------------------------
    def market(self) -> dict:
        """GET /market: best bid/ask, last, mid, depth, step, day (0-based), state, the last 50 headlines, the pace
        (seconds_per_step, steps_per_day, days, total_steps) and the round's rules. The Official Mark too, in rounds
        that have one."""
        return self.request("GET", "/market")

    def account(self) -> dict:
        """GET /account: position, cash (the change since the round started), equity, PnL, open orders, fills (history,
        newest first), stop, take-profit, limits, completed trades and, on newer servers, notices and risk."""
        return self.request("GET", "/account")

    def news(self) -> list[dict]:
        """Every headline of the round so far, oldest first."""
        return self.request("GET", "/news")

    def event_types(self) -> list[dict]:
        """The news booklet: one entry per event type, no numbers."""
        return self.request("GET", "/event-types")

    def leaderboard(self) -> list[dict]:
        """GET /leaderboard, best first. Before two Daily Records: name, pnl, score None and no rank (None on newer
        servers). After that, in championship rounds: rank, name, pnl as of the last Daily Record, score (the hourly
        Sharpe, updated every hour), sharpe, max_dd_pct (percentage points), trades (completed trades), eligible, reason
        and reason_code. An unranked team
        has rank None and penalty_rank (the N + 1 the year standings count) on newer servers, N + 1 as rank on older
        ones. Ranking: profitable teams first, then by score."""
        return self.request("GET", "/leaderboard")

    def season(self) -> dict:
        """Quarter, break countdown and year standings (`{"enabled": false}` without season mode). `done` is true once
        the last quarter is over."""
        return self.request("GET", "/season")

    def ticks(self, since: int = -1, round_id: str | None = None) -> dict:
        """The compact ticks after `since` (at most the last 2,000). `reset` = reload a full snapshot."""
        params: dict = {"since": since}
        if round_id is not None:
            params["round"] = round_id
        return self.request("GET", "/ticks", params=params)

    def candles(self, tf: str = "1m", since: int | None = None, limit: int = 2000) -> dict:
        """Server-side candles: tf = tick | 1s | 5s | 1m | 1h (1h = one server step). Only in rounds with one-second
        updates (`market()["subticks"]`); else Conflict. `since` = rows that start after it, `limit` = the newest n."""
        params: dict = {"tf": tf, "limit": limit}
        if since is not None:
            params["since"] = since
        return self.request("GET", "/candles", params=params)

    def position(self, market: str = "lme") -> int:
        """Your lots in one market (positive = long). With a bot key (qualifier "My bots"): this bot's own lots, so
        several bots on one account each trade their own position (set_exposure, target_position)."""
        a = self.account()
        if "bot" in a and market == "lme":
            return a["bot"]["position"]
        return a["position"] if market == "lme" else a["markets"][market]["position"]

    def wait_for_start(self, poll: float = 0.5, timeout: float | None = None) -> dict:
        """Poll /market until the round runs (or is over) and return that market view. In a season, the break between
        two quarters also counts as waiting: it returns when the next quarter runs, or once the last one is over.

        A server that does not answer yet (not started, restarting) counts as waiting too. With `timeout` (seconds)
        it raises TimeoutError once that time is up, at the latest one request timeout later."""
        end = None if timeout is None else time.monotonic() + timeout
        down = False
        while True:
            try:
                m = self.request("GET", "/market", retry=False)
                if down:
                    log.warning("wait_for_start: the server answers again")
                    down = False
                if m.get("state") == "running":
                    return m
                if (m.get("state") == "finished" or m.get("finished")) and not self.season().get("waiting"):
                    return m
            except ServerUnavailable as exc:
                if end is not None and time.monotonic() >= end:
                    raise TimeoutError(f"the round has not started: {exc.detail}") from exc
                if not down:
                    log.warning("wait_for_start: %s; still waiting", exc.detail)
                    down = True
            if end is not None and time.monotonic() >= end:
                raise TimeoutError("the round has not started")
            self.sleep(poll if end is None else max(0.0, min(poll, end - time.monotonic())))

    # ---- trading -----------------------------------------------------------------------------------------------------
    def order(self, side: Side, qty: int, price: float | None = None, *, market: str = "lme",
              request_id: str | None = None) -> dict:
        """Place one order: market order without `price`, limit order with it (USD/t, a multiple of 0.50). Returns
        order_id, filled, resting, fills. A request_id is made for you; pass your own to retry a call yourself (the
        server answers a known id with the first result). Use a new id for every different order: an id that was used
        for a different order gets Conflict (409) on newer servers."""
        if side not in ("buy", "sell"):
            raise ValueError("side must be 'buy' or 'sell'")
        body: dict = {"side": side, "qty": qty, "type": "market" if price is None else "limit",
                      "request_id": request_id or str(uuid.uuid4()), "market": market}
        if price is not None:
            body["price"] = price
        return self.request("POST", "/orders", json_body=body)

    def buy(self, qty: int, price: float | None = None, *, market: str = "lme", request_id: str | None = None) -> dict:
        """Buy `qty` lots: at market without `price`, as a limit order with it. See order()."""
        return self.order("buy", qty, price, market=market, request_id=request_id)

    def sell(self, qty: int, price: float | None = None, *, market: str = "lme", request_id: str | None = None) -> dict:
        """Sell `qty` lots: at market without `price`, as a limit order with it. See order()."""
        return self.order("sell", qty, price, market=market, request_id=request_id)

    def cancel(self, order_id: int) -> dict:
        """Cancel one of your resting orders (NotFound if it is not resting any more)."""
        return self.request("DELETE", f"/orders/{order_id}", retry=False)

    def cancel_all(self, market: str = "lme") -> dict:
        """All your resting orders in one market, as one order action."""
        return self.request("POST", "/orders/cancel-all", json_body={"market": market}, retry=False)

    def close_position(self, market: str = "lme") -> dict:
        """Cancel your resting orders in one market and trade back to 0 at market, as one order action."""
        return self.request("POST", "/position/close", json_body={"market": market}, retry=False)

    def max_lots(self, fraction: float = 1.0, side: Side = "buy") -> int:
        """Lots worth at most `fraction` of your equity at the current buy (side="buy") or sell price, never more
        than the position limit. 1.0 = 100 % of your capital (the most a qualifier round allows). It does not look at
        your open orders or at a gross cap below 100 %; the server still checks every order."""
        if not 0 <= fraction <= 1:
            raise ValueError("fraction must be between 0 and 1")
        a, m = self.account(), self.market()
        price = m.get("ask" if side == "buy" else "bid") or m.get("mid")
        if not price:
            return 0
        return max(0, min(int(fraction * a["equity"] // (price * LOT_T)), a["position_limit"]))

    def target_position(self, lots: int, market: str = "lme", *, strict: bool = False) -> int:
        """Trade at market until your position is `lots` (negative = short), in clips of the round's max lots per
        order. Returns the position afterwards.

        When the server refuses a clip (position limit, gross cap, margin), it tries a smaller one, so it gets as close
        to the target as the limits allow. When even that is refused (or the refusal is not about size: loss limit,
        market closed, round paused) it stops: it logs the server's reason, keeps the error in `last_refusal`, and
        with `strict=True` raises it (Rejected) instead of returning."""
        a = self.account()
        pos, clip = self.position(market), a["max_clip"]
        self.last_refusal = None
        while pos != lots:
            qty = min(abs(lots - pos), clip)
            try:
                self.order("buy" if lots > pos else "sell", qty, market=market)
            except Rejected as exc:
                self.last_refusal = exc
                if qty > 1:
                    clip = qty // 2            # a smaller order may still fit under the limit
                    continue
                log.warning("target_position(%d): stopped at %d lots: %s", lots, pos, exc.detail)
                if strict:
                    raise
                break
            pos = self.position(market)
        return pos

    def set_exposure(self, fraction: float, *, strict: bool = False) -> int:
        """Hold `fraction` of your capital: +1.0 = long with 100 %, -1.0 = short with 100 %, 0 = flat. Works out
        the lots from your equity and the current price. Returns the position afterwards (see target_position for
        what happens at a limit)."""
        if not -1 <= fraction <= 1:
            raise ValueError("fraction must be between -1 and 1")
        lots = self.max_lots(abs(fraction), "buy" if fraction > 0 else "sell") if fraction else 0
        return self.target_position(lots if fraction >= 0 else -lots, strict=strict)

    def download_history(self, folder: str = "qualifier_history", challenge: str | None = None) -> dict[str, str]:
        """Qualifier rounds: save the history (prices per hour and per day, every news item) as CSV files into
        `folder` and return their paths. Read them with pandas, e.g. pd.read_csv(paths["prices_hourly.csv"]).
        Daily challenge: `challenge` names the challenge (default: the one your team is playing). Every challenge
        has its own history; the download never starts a challenge (the server answers 409 until your team has
        started it on the trading screen). Use one folder per challenge."""
        import os
        os.makedirs(folder, exist_ok=True)
        out = {}
        for name in ("prices_hourly.csv", "prices_daily.csv", "news.csv"):
            path = f"/data/history/{name}"
            try:
                r = self.http.get(path, timeout=60, headers={"X-API-Key": self.api_key},   # the key picks the team
                                  params={"challenge": challenge} if challenge else None)
            except httpx.TransportError as exc:
                raise ServerUnavailable(0, f"no answer from the server ({_why(exc)})", "GET", path) from exc
            if r.status_code != 200:
                raise _error(r, "GET", path)
            dest = os.path.join(folder, name)
            with open(dest, "wb") as f:
                f.write(r.content)
            out[name] = dest
        return out

    def set_stop(self, price: float) -> dict:
        """Stop loss on the valuation mark (the Official Mark in championship rounds): once per step, when the mark is
        at or beyond `price` (long: at or below, short: at or above), the whole position is closed at market. Needs a
        position; long: below the mark, short: above it. One order action. Returns {"stop": {"price", "side"}}."""
        return self.request("POST", "/stop", json_body={"price": price}, retry=False)

    def clear_stop(self) -> dict:
        """Remove your stop loss. Returns {"cleared": true} or false when there was none. One order action."""
        return self.request("DELETE", "/stop", retry=False)

    def set_take_profit(self, price: float) -> dict:
        """Take-profit on the valuation mark: once per step, when the mark is at or beyond `price` (long: at or above,
        short: at or below), the whole position is closed at market. Needs a position; long: above the mark, short:
        below it. One order action. Returns {"take_profit": {"price", "side"}}."""
        return self.request("POST", "/take-profit", json_body={"price": price}, retry=False)

    def clear_take_profit(self) -> dict:
        """Remove your take-profit. Returns {"cleared": true} or false when there was none. One order action."""
        return self.request("DELETE", "/take-profit", retry=False)

    def set_leverage(self, leverage: float) -> dict:
        """1 up to the round's maximum: whole numbers, and 1.5, 2.5 when the round allows 0.5x steps. Also before the
        round starts. The server checks the value (Rejected otherwise) and refuses it in a round without leverage."""
        return self.request("POST", "/leverage", json_body={"leverage": leverage}, retry=False)

    def set_cancel_on_disconnect(self, enabled: bool) -> dict:
        """Before the round starts (on newer servers also in a season break between quarters; Conflict during a
        round). Switch it off for a REST-only bot that rests orders and polls less often than every 10 s; stream()
        keeps you connected otherwise."""
        return self.request("POST", "/cancel-on-disconnect", json_body={"enabled": enabled}, retry=False)

    # ---- live feed ---------------------------------------------------------------------------------------------------
    def stream(self, *, reconnect: bool = True, max_reconnects: int | None = None, auth: bool = True,
               until_done: bool = False, give_up_after: float | None = None, idle_timeout: float | None = None,
               on_reconnect: Callable[[dict], None] | None = None) -> Iterator[dict]:
        """Live messages from /ws/market: a `snapshot` first, then `tick` (one per step), `sub` (in rounds with
        one-second updates), `status`, `season`, `finished`, and `hello` after a reconnect. With `auth` (default) it
        signs the socket in with your key; the server's answer is not yielded: `feed_account` is your account name
        once the server accepted the key (None if it did not; a warning is logged).

        until_done: end the generator by itself once nothing more will come: after `finished` in a single round, after
            the `season` message with `done` true in a season (both are still yielded). False (default) = it keeps
            waiting, e.g. for a new round the organiser starts.
        max_reconnects: failed reconnects in a row before it gives up. give_up_after: seconds without a working
            connection before it gives up. Giving up raises ServerUnavailable. Default: it never gives up.
        idle_timeout: seconds without any message after which the connection counts as dead and is reopened. Pick it
            well above seconds_per_step: nothing comes while the round is paused or during a season break.
        on_reconnect: called before each reconnect attempt with {"attempt", "error", "down_for", "wait"}. Every
            reconnect is also logged on the "muniquant_client" logger.

        After a dropped connection it reconnects with since=<seq>. The server then sends a short `hello`; the ticks
        missed in between are fetched from /ticks and yielded in order as compact ticks with `"recovered": True`
        (step, day, mid, volume, official_mark, news, state "running"). They have no book: `bid`, `ask` and `last`
        are None and `depth` is empty; the next live tick has the book again, the `hello` before them the state now.
        If the gap cannot be filled, a new `snapshot` comes instead: start your state over from it. Ticks are never
        yielded twice.
        """
        seq, round_id, last_tick, drops = None, None, None, 0
        down_since: float | None = None
        season_on: bool | None = None

        def retry_or_raise(exc: BaseException) -> None:
            nonlocal drops, down_since
            drops += 1
            now = time.monotonic()
            if down_since is None:
                down_since = now
            down_for = now - down_since
            give_up = (not reconnect or (max_reconnects is not None and drops > max_reconnects)
                       or (give_up_after is not None and down_for >= give_up_after))
            if give_up:
                if isinstance(exc, APIError) and not isinstance(exc, ServerUnavailable):
                    raise exc
                raise ServerUnavailable(0, f"live feed lost for {down_for:.1f} s after {drops} attempt(s): "
                                           f"{_why(exc)}", "WS", "/ws/market") from exc
            wait = min(self.backoff * 2 ** min(drops, 5), 5.0)
            log.warning("live feed: %s; reconnecting in %.2f s (attempt %d, down for %.1f s)", _why(exc), wait, drops,
                        down_for)
            if on_reconnect is not None:
                on_reconnect({"attempt": drops, "error": _why(exc), "down_for": round(down_for, 3), "wait": wait})
            self.sleep(wait)

        while True:
            query = "" if seq is None else f"?since={seq}&round={round_id}"
            try:
                ws = self._connect("/ws/market" + query)
            except Exception as exc:
                retry_or_raise(exc)
                continue
            try:
                if auth:
                    ws.send(json.dumps({"type": "auth", "key": self.api_key}))
                while True:
                    raw = ws.recv() if idle_timeout is None else ws.recv(timeout=idle_timeout)
                    msg = json.loads(raw)
                    if drops:
                        log.warning("live feed: connected again")
                    drops, down_since = 0, None       # max_reconnects counts drops in a row, not over the session
                    kind = msg.get("type")
                    if kind == "auth":                # the answer to our own auth message: kept, not yielded
                        self.feed_account = msg.get("name") if msg.get("ok") else None
                        if not msg.get("ok"):
                            log.warning("live feed: the server did not accept the API key (%s); the feed goes on, "
                                        "but cancel_on_disconnect does not see this bot", msg.get("detail"))
                        continue
                    if kind == "snapshot":
                        last_tick = msg.get("seq")
                    elif kind == "hello" and seq is not None:
                        yield msg
                        gap = self.ticks(seq, round_id)
                        if gap["reset"]:              # gap no longer fillable: get a fresh snapshot
                            raise _Resync()
                        for t in gap["ticks"]:
                            if last_tick is None or t["seq"] > last_tick:
                                last_tick = t["seq"]
                                yield {"type": "tick", "recovered": True, "round": gap["round"], "state": "running",
                                       "bid": None, "ask": None, "last": None, "depth": {"buy": [], "sell": []}, **t}
                        seq, round_id = gap["seq"], gap["round"]
                        if until_done and self._feed_done(msg):   # reconnected after the end
                            return
                        continue
                    elif kind == "tick":
                        if last_tick is not None and msg.get("seq", 0) <= last_tick and msg.get("round") == round_id:
                            continue
                        last_tick = msg.get("seq")
                    seq, round_id = msg.get("seq", seq), msg.get("round", round_id)
                    yield msg
                    if until_done and self._feed_done(msg):
                        return
                    if until_done and kind == "finished" and season_on is None:
                        if msg.get("season_done") is False:   # newer servers: another quarter follows
                            season_on = True
                        else:
                            season_on = self._season_enabled()
                            if season_on is False or (season_on is None and msg.get("season_done") is True
                                                      and msg.get("quarter") is None):
                                return                # a single round is over (/season did not answer: trust finished)
            except _Resync:
                seq, round_id, last_tick = None, None, None
            except ServerUnavailable as exc:          # /ticks or /season did not answer: like a dropped connection
                retry_or_raise(exc)
            except APIError as exc:
                if exc.status < 500:                  # refused (e.g. 401 on /ticks): reconnecting will not help
                    raise
                retry_or_raise(exc)                   # 5xx: the server is restarting; treat it like a drop
            except json.JSONDecodeError:
                raise                                 # not a connection problem: show it instead of reconnecting
            except Exception as exc:
                retry_or_raise(exc)
            finally:
                _close(ws)

    def _season_enabled(self) -> bool | None:
        try:
            return bool(self.season().get("enabled"))
        except ServerUnavailable:
            return None                               # ask again at the next message

    def _feed_done(self, msg: dict) -> bool:
        """stream(until_done=True): is this the last message the feed will send?"""
        kind = msg.get("type")
        if kind == "season":
            return bool(msg.get("done"))
        if kind in ("snapshot", "hello") and (msg.get("state") == "finished" or msg.get("finished")):
            try:                                      # connected after the end: nothing more comes if it is over
                s = self.season()
            except ServerUnavailable:
                return False
            return not s.get("enabled") or bool(s.get("done"))
        return False

    def _websocket(self, path: str):
        from websockets.sync.client import connect   # imported here so REST-only bots do not need it

        base = "wss://" + self.url[8:] if self.url.startswith("https://") else "ws://" + self.url.split("://", 1)[-1]
        return connect(base + path)

    # ---- housekeeping ------------------------------------------------------------------------------------------------
    def close(self) -> None:
        """Close the HTTP connection pool (when the client made it). `with Client(...) as c:` does this for you."""
        if self._own_http:
            self.http.close()

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc) -> None:
        self.close()


class _Resync(Exception):
    """Internal: reconnect without since, to get a full snapshot."""


def _why(exc: BaseException) -> str:
    text = str(exc)
    return f"{type(exc).__name__}: {text}" if text else type(exc).__name__


def _retry_after(r: httpx.Response) -> float | None:
    """Seconds from a Retry-After header (a number; an HTTP date is ignored)."""
    try:
        return max(0.0, float(r.headers.get("retry-after", "")))
    except ValueError:
        return None


def _error(r: httpx.Response, method: str, path: str) -> APIError:
    """The server's {"detail": "<one sentence>", "errors": [...]} as an exception. Older servers sent pydantic's
    list of field errors as `detail`: it is joined into one sentence and kept in `errors`."""
    errors = None
    try:
        body = r.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        detail, errors = body.get("detail", r.text), body.get("errors")
    else:
        detail = r.text
    if isinstance(detail, list):
        errors = errors or detail
        detail = "; ".join(_field_error(e) for e in detail) or r.text
    return _ERRORS.get(r.status_code, APIError)(r.status_code, detail, method, path, errors=errors,
                                                retry_after=_retry_after(r))


def _field_error(e: Any) -> str:
    if not isinstance(e, dict):
        return str(e)
    where = ".".join(str(x) for x in e.get("loc", []) if x != "body")
    return f"{where}: {e.get('msg', '')}" if where else str(e.get("msg", ""))


def _close(ws) -> None:
    try:
        ws.close()
    except Exception:
        pass
