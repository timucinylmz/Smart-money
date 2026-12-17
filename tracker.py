#!/usr/bin/env python3
"""Read-only Hyperliquid leaderboard and trader-fill monitor."""
from __future__ import annotations
import html
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
import requests

INFO_URL = "https://api.hyperliquid.xyz/info"
LEADERBOARD_URL = "https://stats-data.hyperliquid.xyz/Mainnet/leaderboard"
STATE_PATH = Path("data/state.json")
MAX_TRADERS = 100
LEADERBOARD_REFRESH_SECONDS = 6 * 60 * 60
REQUEST_TIMEOUT = 30
REQUEST_DELAY_SECONDS = 1.05
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "SmartMoneyTracker/0.1", "Content-Type": "application/json"})

def log(message: str) -> None:
    print("[{}] {}".format(datetime.now(timezone.utc).isoformat(), message), flush=True)

def empty_state() -> dict[str, Any]:
    return {"version": 1, "traders": {}, "wallets": [], "leaderboardFetchedAt": 0}

def load_state() -> dict[str, Any]:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    if not STATE_PATH.exists():
        return empty_state()
    try:
        state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
        if not isinstance(state, dict):
            return empty_state()
        state.setdefault("traders", {})
        state.setdefault("wallets", [])
        state.setdefault("leaderboardFetchedAt", 0)
        return state
    except (json.JSONDecodeError, OSError):
        log("WARNING: state file unreadable; starting fresh.")
        return empty_state()

def save_state(state: dict[str, Any]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp = STATE_PATH.with_suffix(".tmp")
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(STATE_PATH)

def as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0

def performance_map(row: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = row.get("windowPerformances", [])
    result: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for name, stats in raw.items():
            if isinstance(stats, dict):
                result[str(name).lower()] = stats
    elif isinstance(raw, list):
        for item in raw:
            if isinstance(item, (list, tuple)) and len(item) >= 2 and isinstance(item[1], dict):
                result[str(item[0]).lower()] = item[1]
    return result

def fetch_leaderboard(state: dict[str, Any]) -> list[dict[str, Any]]:
    now = int(time.time())
    cached = state.get("wallets", [])
    fetched_at = int(state.get("leaderboardFetchedAt", 0) or 0)
    if cached and now - fetched_at < LEADERBOARD_REFRESH_SECONDS:
        return cached
    log("Fetching public leaderboard...")
    response = SESSION.get(LEADERBOARD_URL, timeout=60)
    response.raise_for_status()
    payload = response.json()
    rows = payload.get("leaderboardRows", []) if isinstance(payload, dict) else []
    candidates: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        address = str(row.get("ethAddress", "")).lower()
        if len(address) != 42 or not address.startswith("0x"):
            continue
        windows = performance_map(row)
        month = windows.get("month", {})
        week = windows.get("week", {})
        month_pnl = as_float(month.get("pnl"))
        week_pnl = as_float(week.get("pnl"))
        if month_pnl <= 0:
            continue
        candidates.append({
            "address": address,
            "displayName": row.get("displayName") or "",
            "monthPnl": month_pnl,
            "weekPnl": week_pnl,
            "monthRoi": as_float(month.get("roi")),
        })
    candidates.sort(key=lambda item: (item["monthPnl"], item["weekPnl"], item["monthRoi"]), reverse=True)
    selected = candidates[:MAX_TRADERS]
    if not selected:
        raise RuntimeError("No eligible wallets parsed from leaderboard; API schema may have changed.")
    state["wallets"] = selected
    state["leaderboardFetchedAt"] = now
    log("Selected {} wallets with positive monthly leaderboard PnL.".format(len(selected)))
    return selected

def info_post(body: dict[str, Any]) -> Any:
    response = SESSION.post(INFO_URL, json=body, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    return response.json()

def fill_key(fill: dict[str, Any]) -> str:
    tid = fill.get("tid")
    if tid is not None:
        return str(tid)
    return "{}:{}:{}:{}:{}".format(fill.get("hash", ""), fill.get("oid", ""), fill.get("time", ""), fill.get("coin", ""), fill.get("px", ""))

def alert_direction(fill: dict[str, Any]) -> str | None:
    direction = str(fill.get("dir", "")).lower()
    if "open long" in direction or "short > long" in direction:
        return "LONG"
    if "open short" in direction or "long > short" in direction:
        return "SHORT"
    return None

def send_telegram(token: str, chat_id: str, message: str) -> None:
    url = "https://api.telegram.org/bot{}/sendMessage".format(token)
    response = SESSION.post(url, json={"chat_id": chat_id, "text": message, "parse_mode": "HTML", "disable_web_page_preview": True}, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()
    result = response.json()
    if not result.get("ok"):
        raise RuntimeError("Telegram rejected the message: {}".format(result))

def make_alert(wallet: dict[str, Any], fill: dict[str, Any], direction: str) -> str:
    address = wallet["address"]
    name = html.escape(str(wallet.get("displayName") or "Unnamed trader"))
    coin = html.escape(str(fill.get("coin", "Unknown")))
    price = as_float(fill.get("px"))
    size = as_float(fill.get("sz"))
    value = abs(price * size)
    timestamp = int(fill.get("time", 0) or 0) / 1000
    when = datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") if timestamp else "Unknown"
    return (
        "<b>SMART MONEY · NEW {}</b>\n".format(direction)
        + "<b>{}</b> · {}\n\n".format(coin, direction)
        + "<b>Trader:</b> {}\n".format(name)
        + "<b>Wallet:</b> <code>{}</code>\n".format(address)
        + "<b>30d leaderboard PnL:</b> \${:,.0f}\n".format(wallet.get("monthPnl", 0))
        + "<b>7d leaderboard PnL:</b> \${:,.0f}\n\n".format(wallet.get("weekPnl", 0))
        + "<b>Fill price:</b> {:g}\n".format(price)
        + "<b>Fill size:</b> {:g}\n".format(size)
        + "<b>Approx. fill value:</b> \${:,.0f}\n".format(value)
        + "<b>Time:</b> {}\n\n".format(when)
        + '<a href="https://app.hyperliquid.xyz/explorer/address/{}">View trader on Hyperliquid</a>\n'.format(address)
        + "<i>Activity alert only; not a recommendation to copy the trade.</i>"
    )

def main() -> int:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        log("Missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID. Add both as GitHub Actions secrets.")
        return 2
    state = load_state()
    wallets = fetch_leaderboard(state)
    trader_states = state.setdefault("traders", {})
    alerts_sent = 0
    failures = 0
    for index, wallet in enumerate(wallets, start=1):
        address = wallet["address"]
        saved = trader_states.get(address)
        try:
            if not saved:
                fills = info_post({"type": "userFills", "user": address})
                if not isinstance(fills, list):
                    raise RuntimeError("Unexpected userFills response")
                fills = [item for item in fills if isinstance(item, dict)]
                latest = max((int(item.get("time", 0) or 0) for item in fills), default=0)
                seen = sorted({fill_key(item) for item in fills})[-500:]
                trader_states[address] = {"lastFillTime": latest, "seen": seen}
                log("[{}/{}] Baseline recorded for {}".format(index, len(wallets), address[:10]))
            else:
                last_time = int(saved.get("lastFillTime", 0) or 0)
                if last_time > 0:
                    fills = info_post({"type": "userFillsByTime", "user": address, "startTime": max(0, last_time - 1), "endTime": int(time.time() * 1000)})
                else:
                    fills = info_post({"type": "userFills", "user": address})
                if not isinstance(fills, list):
                    raise RuntimeError("Unexpected fills response")
                fills = [item for item in fills if isinstance(item, dict)]
                fills.sort(key=lambda item: int(item.get("time", 0) or 0))
                known = set(str(item) for item in saved.get("seen", []))
                for fill in fills:
                    key = fill_key(fill)
                    if key in known:
                        continue
                    known.add(key)
                    direction = alert_direction(fill)
                    if direction:
                        send_telegram(token, chat_id, make_alert(wallet, fill, direction))
                        alerts_sent += 1
                        log("Sent {} {} alert for {}".format(direction, fill.get("coin"), address[:10]))
                latest = max(int(saved.get("lastFillTime", 0) or 0), max((int(item.get("time", 0) or 0) for item in fills), default=0))
                saved["lastFillTime"] = latest
                saved["seen"] = sorted(known)[-500:]
                trader_states[address] = saved
                log("[{}/{}] Checked {}".format(index, len(wallets), address[:10]))
        except Exception as exc:
            failures += 1
            log("ERROR for {}: {}".format(address, exc))
        time.sleep(REQUEST_DELAY_SECONDS)
    active_addresses = {wallet["address"] for wallet in wallets}
    state["traders"] = {address: value for address, value in trader_states.items() if address in active_addresses}
    save_state(state)
    log("Finished. Alerts sent: {}; trader errors: {}.".format(alerts_sent, failures))
    return 0 if failures == 0 else 1

if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        log("FATAL: {}".format(exc))
        sys.exit(1)
