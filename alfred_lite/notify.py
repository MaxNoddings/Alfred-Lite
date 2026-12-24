"""Trade alerts: post every executed trade to a Discord channel.

One embed per trade (green for buys, red for sells) carrying what the trade log
records plus Alfred's reasoning, so the channel doubles as a readable trade journal.
Configured by one env var, DISCORD_WEBHOOK_URL; unset means alerts are off.

Never allowed to affect trading. Every failure (network, timeout, a rejected payload,
a deleted webhook) is logged and swallowed: a missed alert is an annoyance, a trade
blocked by a chat app would be a bug. Alerts are sent only AFTER orders are placed
and logged, so even a hung request cannot delay an order.

Standard library only (urllib): no new dependency to pin.
"""
from __future__ import annotations

import json
import logging
import urllib.request

from . import config

log = logging.getLogger(__name__)

_GREEN, _RED, _BLUE = 0x2ECC71, 0xE74C3C, 0x3498DB
_PER_MESSAGE = 5      # embeds per POST — keeps each message well under Discord's
                      # 10-embed / 6,000-character limits
# Discord sits behind Cloudflare, which rejects urllib's default "Python-urllib/x"
# agent with a 403. Any descriptive agent is accepted.
_USER_AGENT = "AlfredLite/1.0 (+https://github.com/MaxNoddings/Alfred-Lite)"
_LABEL = {"buy": "BUY", "sell": "SELL", "short": "SHORT", "exit": "EXIT"}


def _clip(text, limit: int) -> str:
    text = str(text or "")
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _embed(t: dict) -> dict:
    """One trade → one Discord embed."""
    side = t.get("side", "")
    reasoning = str(t.get("reasoning") or "")
    automatic = reasoning.startswith("risk exit") or reasoning.startswith("dust sweep")
    fields = [
        {"name": "Size", "value": f"${t['notional']:,.0f}", "inline": True},
        {"name": "Price", "value": f"${t['price']:,.2f}", "inline": True},
        {"name": "Shares", "value": f"{t['qty']:,.2f}", "inline": True},
    ]
    if t.get("confidence") not in (None, ""):
        fields.append({"name": "Confidence", "value": f"{float(t['confidence']):.2f}", "inline": True})
    if t.get("equity") is not None:
        fields.append({"name": "Equity after", "value": f"${t['equity']:,.0f}", "inline": True})
    if t.get("cash") is not None:
        fields.append({"name": "Cash after", "value": f"${t['cash']:,.0f}", "inline": True})
    label = _LABEL.get(t.get("action"), side.upper() or "TRADE")
    embed = {
        "title": _clip(f"{'🟢' if side == 'buy' else '🔴'} {label}  {t['ticker']}", 256),
        "description": _clip(reasoning, 600),
        "color": _GREEN if side == "buy" else _RED,
        "fields": fields,
        "footer": {"text": "Automatic risk exit" if automatic else "Alfred's decision"},
    }
    if t.get("timestamp"):
        embed["timestamp"] = t["timestamp"]
    return embed


def _send(payload: dict) -> bool:
    req = urllib.request.Request(
        config.DISCORD_WEBHOOK_URL,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={"Content-Type": "application/json", "User-Agent": _USER_AGENT},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return 200 <= resp.status < 300


def post_trades(trades: list[dict]) -> bool:
    """Post executed trades to Discord. Returns True if every message sent; never raises.

    Live account only: sim fills aren't real trades and would make the channel lie.
    """
    if not (config.DISCORD_WEBHOOK_URL and trades and config.BROKER == "alpaca"):
        return False
    try:
        embeds = [_embed(t) for t in trades]
        ok = True
        for i in range(0, len(embeds), _PER_MESSAGE):
            ok &= _send({"username": "Alfred", "embeds": embeds[i : i + _PER_MESSAGE]})
        return ok
    except Exception as exc:  # noqa: BLE001 — an alert must never take down a run
        # Type and message only: never log the request, whose URL carries the token.
        log.warning("trade alert not sent (%s: %s) — trading unaffected",
                    type(exc).__name__, _clip(exc, 120))
        return False


def send_test() -> bool:
    """A one-off 'connected' message plus a clearly-labelled sample card."""
    if not config.DISCORD_WEBHOOK_URL:
        return False
    sample = _embed({
        "ticker": "MSFT", "action": "buy", "side": "buy", "notional": 15546.0,
        "price": 452.42, "qty": 34.36, "confidence": 0.65, "equity": 103854.0,
        "cash": 65657.0, "reasoning": "EXAMPLE ONLY — not a real trade. This is how "
        "each trade will look, with Alfred's reasoning here.",
    })
    sample["title"] = "🧪 EXAMPLE (not a real trade) — " + sample["title"]
    return _send({"username": "Alfred", "embeds": [{
        "title": "✅ Alfred is connected",
        "description": "Every trade Alfred makes (its own decisions and automatic "
                       "stop-loss / trailing-stop exits) will post here.",
        "color": _BLUE,
    }, sample]})
