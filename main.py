import asyncio
import json
import math
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

HL_INFO_URL = "https://api.hyperliquid.xyz/info"

SCAN_INTERVAL_SECONDS = int(os.getenv("SCAN_INTERVAL_SECONDS", "60"))
MIN_SCORE = int(os.getenv("MIN_SCORE", "70"))
MIN_RR = float(os.getenv("MIN_RR", "2.0"))
DB_PATH = os.getenv("DB_PATH", "/tmp/gold_scanner_v3.db")
COIN_CANDIDATES = [
    c.strip()
    for c in os.getenv("GOLD_COIN_CANDIDATES", "xyz:GOLD,GOLD").split(",")
    if c.strip()
]

# Parâmetros da Banca de Teste (Quarta: $65 | Sábado: $200)
INITIAL_BANKROLL_USD = float(os.getenv("TEST_BANKROLL_USD", "65.0"))
RISK_PER_TRADE_PCT = float(os.getenv("RISK_PER_TRADE_PCT", "2.0"))
MAX_MARGIN_PCT = float(os.getenv("MAX_MARGIN_PCT", "25.0"))
LEVERAGE_X = float(os.getenv("LEVERAGE_X", "1.0"))

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

app = FastAPI(title="Gold Perp Scanner V3 — Paper Trading")

LATEST_STATE: Dict[str, Any] = {
    "status": "starting",
    "last_update": None,
    "active_coin": None,
    "error": None,
    "snapshot": None,
}


# ---------------- BANCO DE DADOS & PAPER TRADING ----------------
def init_db() -> None:
    os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS signal_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp_utc TEXT NOT NULL,
                coin TEXT NOT NULL,
                price REAL NOT NULL,
                direction TEXT NOT NULL,
                decision TEXT NOT NULL,
                score INTEGER NOT NULL,
                entry_price REAL,
                stop_price REAL,
                target1_price REAL,
                target2_price REAL,
                rr_1 REAL,
                allocated_usd REAL,
                trade_status TEXT,
                pnl_usd REAL,
                bankroll_after REAL,
                reasons_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS paper_trades (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                opened_at TEXT NOT NULL,
                closed_at TEXT,
                coin TEXT NOT NULL,
                direction TEXT NOT NULL,
                entry_price REAL NOT NULL,
                stop_price REAL NOT NULL,
                target1_price REAL NOT NULL,
                target2_price REAL NOT NULL,
                allocated_usd REAL NOT NULL,
                position_size_usd REAL NOT NULL,
                risk_usd REAL NOT NULL,
                status TEXT NOT NULL,
                exit_price REAL,
                pnl_usd REAL DEFAULT 0.0
            )
            """
        )
        conn.commit()


def get_paper_summary() -> Dict[str, Any]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        open_trade = conn.execute(
            "SELECT * FROM paper_trades WHERE status = 'ABERTA' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        closed_rows = conn.execute(
            "SELECT pnl_usd, status FROM paper_trades WHERE status != 'ABERTA'"
        ).fetchall()

    realized_pnl = sum(float(r["pnl_usd"] or 0.0) for r in closed_rows)
    wins = sum(1 for r in closed_rows if r["status"] == "WIN")
    losses = sum(1 for r in closed_rows if r["status"] == "LOSS")
    current_bankroll = round(INITIAL_BANKROLL_USD + realized_pnl, 2)

    return {
        "initial_bankroll": round(INITIAL_BANKROLL_USD, 2),
        "current_bankroll": current_bankroll,
        "realized_pnl": round(realized_pnl, 2),
        "total_closed": len(closed_rows),
        "wins": wins,
        "losses": losses,
        "open_trade": dict(open_trade) if open_trade else None,
    }


def update_open_paper_trade(current_price: float, now_iso: str) -> Optional[Dict[str, Any]]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM paper_trades WHERE status = 'ABERTA' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None

        trade = dict(row)
        direction = trade["direction"]
        entry = float(trade["entry_price"])
        stop = float(trade["stop_price"])
        target1 = float(trade["target1_price"])
        pos_usd = float(trade["position_size_usd"])

        new_status = None
        exit_px = None

        if direction == "LONG":
            if current_price <= stop:
                new_status = "LOSS"
                exit_px = stop
            elif current_price >= target1:
                new_status = "WIN"
                exit_px = target1
        elif direction == "SHORT":
            if current_price >= stop:
                new_status = "LOSS"
                exit_px = stop
            elif current_price <= target1:
                new_status = "WIN"
                exit_px = target1

        if new_status and exit_px is not None:
            pct_move = ((exit_px - entry) / entry) if direction == "LONG" else ((entry - exit_px) / entry)
            pnl = round(pos_usd * pct_move, 2)
            conn.execute(
                """
                UPDATE paper_trades
                SET status = ?, closed_at = ?, exit_price = ?, pnl_usd = ?
                WHERE id = ?
                """,
                (new_status, now_iso, exit_px, pnl, trade["id"]),
            )
            conn.execute(
                """
                UPDATE signal_logs
                SET trade_status = ?, pnl_usd = ?, bankroll_after = COALESCE(bankroll_after, 0) + ?
                WHERE id = (SELECT MAX(id) FROM signal_logs WHERE trade_status = 'ABERTA')
                """,
                (f"{new_status} (${exit_px:.2f})", pnl, pnl),
            )
            conn.commit()
            trade["status"] = new_status
            trade["exit_price"] = exit_px
            trade["pnl_usd"] = pnl
            return trade

        # Calcula PnL flutuante enquanto aberta
        pct_float = ((current_price - entry) / entry) if direction == "LONG" else ((entry - current_price) / entry)
        trade["floating_pnl"] = round(pos_usd * pct_float, 2)
        return trade


def open_paper_trade_if_free(snap: Dict[str, Any]) -> Tuple[Optional[float], str, float]:
    summary = get_paper_summary()
    bankroll = summary["current_bankroll"]

    if summary["open_trade"] is not None:
        return None, "POSIÇÃO JÁ ABERTA", bankroll

    if snap["decision"] != "ALERTA" or not snap.get("entry") or not snap.get("stop"):
        return None, "AGUARDANDO", bankroll

    entry = float(snap["entry"])
    stop = float(snap["stop"])
    stop_dist_pct = abs(entry - stop) / entry if entry > 0 else 0.005
    stop_dist_pct = max(stop_dist_pct, 0.001)

    risk_usd = round(bankroll * (RISK_PER_TRADE_PCT / 100.0), 2)
    raw_position_usd = risk_usd / stop_dist_pct
    max_margin_usd = bankroll * (MAX_MARGIN_PCT / 100.0)
    allocated_usd = round(min(max_margin_usd, raw_position_usd / LEVERAGE_X), 2)
    position_size_usd = round(allocated_usd * LEVERAGE_X, 2)

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO paper_trades (
                opened_at, coin, direction, entry_price, stop_price,
                target1_price, target2_price, allocated_usd, position_size_usd,
                risk_usd, status, pnl_usd
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'ABERTA', 0.0)
            """,
            (
                snap["timestamp_utc"],
                snap["coin"],
                snap["direction"],
                entry,
                stop,
                snap["target1"],
                snap["target2"],
                allocated_usd,
                position_size_usd,
                risk_usd,
            ),
        )
        conn.commit()

    return allocated_usd, "ABERTA", bankroll


def save_log(
    snap: Dict[str, Any],
    allocated_usd: Optional[float],
    trade_status: str,
    pnl_usd: Optional[float],
    bankroll_after: float,
) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO signal_logs (
                timestamp_utc, coin, price, direction, decision, score,
                entry_price, stop_price, target1_price, target2_price,
                rr_1, allocated_usd, trade_status, pnl_usd, bankroll_after, reasons_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snap["timestamp_utc"],
                snap["coin"],
                snap["price"],
                snap["direction"],
                snap["decision"],
                snap["score"],
                snap.get("entry"),
                snap.get("stop"),
                snap.get("target1"),
                snap.get("target2"),
                snap.get("rr1"),
                allocated_usd,
                trade_status,
                pnl_usd,
                bankroll_after,
                json.dumps(snap.get("reasons", []), ensure_ascii=False),
            ),
        )
        conn.commit()


def fetch_recent_logs(limit: int = 60) -> List[Dict[str, Any]]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM signal_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    out = []
    for r in rows:
        item = dict(r)
        item["reasons"] = json.loads(item.pop("reasons_json"))
        out.append(item)
    return out


# ---------------- INDICADORES EM PYTHON PURO ----------------
def calc_ema(values: List[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    alpha = 2.0 / (period + 1.0)
    val = sum(values[:period]) / period
    for price in values[period:]:
        val = alpha * price + (1.0 - alpha) * val
    return val


def calc_rsi(values: List[float], period: int = 14) -> float:
    if len(values) <= period:
        return 50.0
    deltas = [values[i] - values[i - 1] for i in range(1, len(values))]
    gains = [max(d, 0.0) for d in deltas]
    losses = [max(-d, 0.0) for d in deltas]

    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0.0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def calc_atr(highs: List[float], lows: List[float], closes: List[float], period: int = 14) -> float:
    if len(closes) < period + 1:
        return (sum(h - l for h, l in zip(highs, lows)) / len(highs)) if highs else 1.0
    trs = []
    for i in range(1, len(closes)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        trs.append(tr)
    return sum(trs[-period:]) / period


def market_structure(highs: List[float], lows: List[float], closes: List[float]) -> Tuple[str, bool]:
    if len(closes) < 12:
        return "INDEFINIDA", False
    h1, h2 = max(highs[-10:-5]), max(highs[-5:])
    l1, l2 = min(lows[-10:-5]), min(lows[-5:])
    last_close = closes[-1]
    prev_high = max(highs[-6:-1])
    prev_low = min(lows[-6:-1])

    breakout = last_close > prev_high or last_close < prev_low
    if h2 > h1 and l2 > l1:
        return "HIGHER HIGH / HIGHER LOW", breakout
    if h2 < h1 and l2 < l1:
        return "LOWER HIGH / LOWER LOW", breakout
    return "CONSOLIDAÇÃO / MISTA", breakout


def parse_candles(raw: List[Dict[str, Any]]) -> Dict[str, List[float]]:
    if not raw:
        return {"open": [], "high": [], "low": [], "close": [], "volume": []}
    return {
        "open": [float(c["o"]) for c in raw],
        "high": [float(c["h"]) for c in raw],
        "low": [float(c["l"]) for c in raw],
        "close": [float(c["c"]) for c in raw],
        "volume": [float(c["v"]) for c in raw],
    }


# ---------------- COLETA HYPERLIQUID ----------------
async def hl_post(client: httpx.AsyncClient, payload: Dict[str, Any]) -> Any:
    resp = await client.post(HL_INFO_URL, json=payload, timeout=15.0)
    resp.raise_for_status()
    return resp.json()


async def resolve_gold_coin(client: httpx.AsyncClient) -> str:
    for candidate in COIN_CANDIDATES:
        book_res = await hl_post(client, {"type": "l2Book", "coin": candidate})
        levels = book_res.get("levels", []) if isinstance(book_res, dict) else []
        if levels and (levels[0] or levels[1]):
            return candidate
    raise RuntimeError(f"Nenhum ativo encontrado em {COIN_CANDIDATES}")


async def fetch_candles(client: httpx.AsyncClient, coin: str, interval: str, lookback_hours: int) -> Dict[str, List[float]]:
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    start_ms = now_ms - lookback_hours * 3600 * 1000
    data = await hl_post(
        client,
        {
            "type": "candleSnapshot",
            "req": {
                "coin": coin,
                "interval": interval,
                "startTime": start_ms,
                "endTime": now_ms,
            },
        },
    )
    return parse_candles(data if isinstance(data, list) else [])


# ---------------- MOTOR DE AVALIAÇÃO ----------------
def evaluate_gold_setup(
    coin: str,
    c1h: Dict[str, List[float]],
    c15m: Dict[str, List[float]],
    book: Dict[str, Any],
    asset_ctx: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    levels = book.get("levels", []) if isinstance(book, dict) else []
    bids = levels[0][:20] if len(levels) > 0 else []
    asks = levels[1][:20] if len(levels) > 1 else []

    best_bid = float(bids[0]["px"]) if bids else c15m["close"][-1]
    best_ask = float(asks[0]["px"]) if asks else c15m["close"][-1]
    price = round((best_bid + best_ask) / 2.0, 2)

    spread_pct = ((max(0.0, best_ask - best_bid) / price) * 100.0) if price > 0 else 0.0

    bid_top5 = sum(float(x["px"]) * float(x["sz"]) for x in bids[:5])
    ask_top5 = sum(float(x["px"]) * float(x["sz"]) for x in asks[:5])
    tot_top5 = bid_top5 + ask_top5
    imbalance_top5_pct = ((bid_top5 - ask_top5) / tot_top5 * 100.0) if tot_top5 > 0 else 0.0

    funding_pct = (float(asset_ctx.get("funding", 0.0)) * 100.0) if isinstance(asset_ctx, dict) else 0.0

    # 1. Tendência (35 pts)
    close_1h = c1h["close"]
    ema21_1h = calc_ema(close_1h, 21)
    ema50_1h = calc_ema(close_1h, 50)
    ema200_1h = calc_ema(close_1h, 200)

    bull_1h = (
        ema21_1h is not None
        and ema50_1h is not None
        and price > ema21_1h
        and ema21_1h >= ema50_1h
        and (ema200_1h is None or price >= ema200_1h * 0.995)
    )
    bear_1h = (
        ema21_1h is not None
        and ema50_1h is not None
        and price < ema21_1h
        and ema21_1h <= ema50_1h
        and (ema200_1h is None or price <= ema200_1h * 1.005)
    )
    bias_1h = "BULLISH" if bull_1h else ("BEARISH" if bear_1h else "NEUTRO")

    close_15m = c15m["close"]
    open_15m = c15m["open"]
    high_15m = c15m["high"]
    low_15m = c15m["low"]
    vol_15m = c15m["volume"]

    ema9_15m = calc_ema(close_15m, 9)
    ema21_15m = calc_ema(close_15m, 21)
    ema50_15m = calc_ema(close_15m, 50)

    bull_15m = (
        ema9_15m is not None
        and ema21_15m is not None
        and price > ema9_15m
        and ema9_15m >= ema21_15m
        and (ema50_15m is None or ema21_15m >= ema50_15m * 0.998)
    )
    bear_15m = (
        ema9_15m is not None
        and ema21_15m is not None
        and price < ema9_15m
        and ema9_15m <= ema21_15m
        and (ema50_15m is None or ema21_15m <= ema50_15m * 1.002)
    )
    bias_15m = "BULLISH" if bull_15m else ("BEARISH" if bear_15m else "NEUTRO")

    struct_1h, _ = market_structure(c1h["high"], c1h["low"], close_1h)
    struct_15m, breakout_15m = market_structure(high_15m, low_15m, close_15m)

    bull_votes = int(bull_1h) + int(bull_15m) + int("HIGHER HIGH" in struct_1h) + int("HIGHER HIGH" in struct_15m) + int(imbalance_top5_pct > 5)
    bear_votes = int(bear_1h) + int(bear_15m) + int("LOWER HIGH" in struct_1h) + int("LOWER HIGH" in struct_15m) + int(imbalance_top5_pct < -5)

    if bull_votes > bear_votes and bull_votes >= 2:
        direction = "LONG"
    elif bear_votes > bull_votes and bear_votes >= 2:
        direction = "SHORT"
    else:
        direction = "NEUTRO"

    trend_score = 0
    reasons: List[str] = []
    if direction == "LONG":
        if bias_1h == "BULLISH":
            trend_score += 14
            reasons.append("1H em alta (EMAs 21/50/200)")
        if bias_15m == "BULLISH":
            trend_score += 11
            reasons.append("15M em alta (EMAs 9/21/50)")
        if "HIGHER HIGH" in struct_15m or "HIGHER HIGH" in struct_1h:
            trend_score += 6
            reasons.append(f"Estrutura {struct_15m}")
        if breakout_15m:
            trend_score += 4
            reasons.append("Rompimento 15M")
    elif direction == "SHORT":
        if bias_1h == "BEARISH":
            trend_score += 14
            reasons.append("1H em baixa (EMAs 21/50/200)")
        if bias_15m == "BEARISH":
            trend_score += 11
            reasons.append("15M em baixa (EMAs 9/21/50)")
        if "LOWER HIGH" in struct_15m or "LOWER HIGH" in struct_1h:
            trend_score += 6
            reasons.append(f"Estrutura {struct_15m}")
        if breakout_15m:
            trend_score += 4
            reasons.append("Rompimento 15M")
    trend_score = min(35, trend_score)

    # 2. Momentum (25 pts) — usando último candle 15M fechado [-2] para volume real
    rsi_1h = calc_rsi(close_1h, 14)
    rsi_15m = calc_rsi(close_15m, 14)
    if len(vol_15m) > 22:
        vol_avg = sum(vol_15m[-22:-2]) / 20.0
        vol_closed = vol_15m[-2]
    else:
        vol_avg = (sum(vol_15m) / len(vol_15m)) if vol_15m else 1.0
        vol_closed = vol_15m[-1] if vol_15m else 0.0
    vol_ratio = round(vol_closed / vol_avg, 2) if vol_avg > 0 else 1.0

    last_green = close_15m[-1] > open_15m[-1]
    last_red = close_15m[-1] < open_15m[-1]

    momentum_score = 0
    if direction == "LONG":
        if 45.0 <= rsi_15m <= 68.0:
            momentum_score += 8
            reasons.append(f"RSI 15M ({rsi_15m})")
        if 45.0 <= rsi_1h <= 70.0:
            momentum_score += 6
        if vol_ratio >= 1.2:
            momentum_score += 6
            reasons.append(f"Volume fechado {vol_ratio}x")
        elif vol_ratio >= 0.85:
            momentum_score += 3
        if last_green:
            momentum_score += 5
            reasons.append("Candle 15M comprador")
    elif direction == "SHORT":
        if 32.0 <= rsi_15m <= 55.0:
            momentum_score += 8
            reasons.append(f"RSI 15M ({rsi_15m})")
        if 30.0 <= rsi_1h <= 55.0:
            momentum_score += 6
        if vol_ratio >= 1.2:
            momentum_score += 6
            reasons.append(f"Volume fechado {vol_ratio}x")
        elif vol_ratio >= 0.85:
            momentum_score += 3
        if last_red:
            momentum_score += 5
            reasons.append("Candle 15M vendedor")
    momentum_score = min(25, momentum_score)

    # 3. Fluxo (20 pts)
    flow_score = 5 if spread_pct <= 0.02 else (2 if spread_pct <= 0.05 else 0)
    if direction == "LONG":
        if imbalance_top5_pct >= 10.0:
            flow_score += 8
            reasons.append(f"Book top-5 (+{imbalance_top5_pct:.1f}%)")
        elif imbalance_top5_pct > 0.0:
            flow_score += 4
        if funding_pct <= 0.01:
            flow_score += 7
    elif direction == "SHORT":
        if imbalance_top5_pct <= -10.0:
            flow_score += 8
            reasons.append(f"Book top-5 ({imbalance_top5_pct:.1f}%)")
        elif imbalance_top5_pct < 0.0:
            flow_score += 4
        if funding_pct >= -0.01:
            flow_score += 7
    flow_score = min(20, flow_score)

    # 4. Risco (20 pts)
    atr_15m = max(calc_atr(high_15m, low_15m, close_15m, 14), price * 0.001)
    recent_low = min(low_15m[-16:]) if len(low_15m) >= 16 else min(low_15m)
    recent_high = max(high_15m[-16:]) if len(high_15m) >= 16 else max(high_15m)

    entry = price
    stop = target1 = target2 = rr1 = rr2 = None
    risk_score = 0

    if direction == "LONG":
        raw_stop = min(entry - 1.5 * atr_15m, recent_low - 0.25 * atr_15m)
        if raw_stop >= entry:
            raw_stop = entry - 1.5 * atr_15m
        risk_dist = max(entry - raw_stop, price * 0.0005)
        stop = round(raw_stop, 2)
        target1 = round(entry + MIN_RR * risk_dist, 2)
        target2 = round(entry + (MIN_RR * 2.0) * risk_dist, 2)
        rr1 = round((target1 - entry) / risk_dist, 2)
        rr2 = round((target2 - entry) / risk_dist, 2)
        risk_score = 20 if rr1 >= MIN_RR else 0
    elif direction == "SHORT":
        raw_stop = max(entry + 1.5 * atr_15m, recent_high + 0.25 * atr_15m)
        if raw_stop <= entry:
            raw_stop = entry + 1.5 * atr_15m
        risk_dist = max(raw_stop - entry, price * 0.0005)
        stop = round(raw_stop, 2)
        target1 = round(entry - MIN_RR * risk_dist, 2)
        target2 = round(entry - (MIN_RR * 2.0) * risk_dist, 2)
        rr1 = round((entry - target1) / risk_dist, 2)
        rr2 = round((entry - target2) / risk_dist, 2)
        risk_score = 20 if rr1 >= MIN_RR else 0

    total_score = int(trend_score + momentum_score + flow_score + risk_score)
    rr_ok = (rr1 is not None) and (rr1 >= MIN_RR)
    score_ok = (total_score >= MIN_SCORE) and (direction in ("LONG", "SHORT"))
    decision = "ALERTA" if (score_ok and rr_ok) else "IGNORA"

    if decision == "IGNORA":
        if direction == "NEUTRO":
            reasons.append("Sem direção clara (NEUTRO)")
        if total_score < MIN_SCORE:
            reasons.append(f"Score {total_score} < {MIN_SCORE}")

    return {
        "timestamp_utc": now_iso,
        "coin": coin,
        "price": price,
        "direction": direction,
        "decision": decision,
        "score": total_score,
        "entry": entry if direction in ("LONG", "SHORT") else None,
        "stop": stop,
        "target1": target1,
        "target2": target2,
        "rr1": rr1,
        "rr2": rr2,
        "leverage": f"{int(LEVERAGE_X)}x (Isolada)",
        "reasons": reasons,
        "metrics": {
            "bias_1h": bias_1h,
            "bias_15m": bias_15m,
            "struct_1h": struct_1h,
            "struct_15m": struct_15m,
            "rsi_1h": rsi_1h,
            "rsi_15m": rsi_15m,
            "vol_ratio_15m": vol_ratio,
            "imbalance_top5_pct": round(imbalance_top5_pct, 2),
            "spread_pct": round(spread_pct, 4),
            "funding_pct": round(funding_pct, 6),
        },
    }


# ---------------- LOOP PRINCIPAL ----------------
async def scanner_loop() -> None:
    init_db()
    active_coin: Optional[str] = None

    while True:
        try:
            async with httpx.AsyncClient() as client:
                if not active_coin:
                    active_coin = await resolve_gold_coin(client)

                dex_name = active_coin.split(":", 1)[0] if ":" in active_coin else ""
                meta_payload: Dict[str, Any] = {"type": "metaAndAssetCtxs"}
                if dex_name:
                    meta_payload["dex"] = dex_name

                meta_res, book_res, c1h, c15m = await asyncio.gather(
                    hl_post(client, meta_payload),
                    hl_post(client, {"type": "l2Book", "coin": active_coin}),
                    fetch_candles(client, active_coin, "1h", lookback_hours=240),
                    fetch_candles(client, active_coin, "15m", lookback_hours=48),
                )

                asset_ctx = None
                if isinstance(meta_res, list) and len(meta_res) >= 2:
                    universe = meta_res[0].get("universe", [])
                    ctxs = meta_res[1]
                    for idx, asset in enumerate(universe):
                        name = asset.get("name", "")
                        if name == active_coin or name.upper().endswith("GOLD"):
                            if idx < len(ctxs):
                                asset_ctx = ctxs[idx]
                                break

                snap = evaluate_gold_setup(active_coin, c1h, c15m, book_res, asset_ctx)

                # 1. Verifica se posição virtual aberta bateu Stop ou Alvo 1
                closed_or_open = update_open_paper_trade(snap["price"], snap["timestamp_utc"])

                # 2. Se estiver livre e der ALERTA, abre 1 entrada simulada
                allocated_usd, trade_status, bankroll_now = open_paper_trade_if_free(snap)
                pnl_now = None
                if closed_or_open and closed_or_open.get("status") in ("WIN", "LOSS"):
                    pnl_now = closed_or_open.get("pnl_usd")

                save_log(snap, allocated_usd, trade_status, pnl_now, bankroll_now)

                LATEST_STATE["status"] = "running"
                LATEST_STATE["last_update"] = snap["timestamp_utc"]
                LATEST_STATE["active_coin"] = active_coin
                LATEST_STATE["error"] = None
                LATEST_STATE["snapshot"] = snap
        except Exception as exc:
            active_coin = None
            LATEST_STATE["status"] = "error"
            LATEST_STATE["error"] = str(exc)

        await asyncio.sleep(SCAN_INTERVAL_SECONDS)


@app.on_event("startup")
async def on_startup() -> None:
    asyncio.create_task(scanner_loop())


# ---------------- ROTAS API + PAINEL WEB ----------------
@app.get("/api/status")
def api_status() -> JSONResponse:
    return JSONResponse(
        {
            "state": LATEST_STATE,
            "paper": get_paper_summary(),
            "logs": fetch_recent_logs(limit=60),
        }
    )


@app.get("/", response_class=HTMLResponse)
def dashboard() -> str:
    return """
<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Gold Perp Scanner V3 — Simulação Realista</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #111317; color: #f2f4f8; margin: 0; padding: 16px; }
    .card { background: #1a1e26; border: 1px solid #2b313e; border-radius: 12px; padding: 16px; margin-bottom: 14px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 10px; }
    .pill { display: inline-block; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 12px; }
    .long { background: #133826; color: #4ade80; }
    .short { background: #3b171d; color: #f87171; }
    .neutro { background: #2c313d; color: #cbd5e1; }
    .win { color: #4ade80; font-weight: 700; }
    .loss { color: #f87171; font-weight: 700; }
    .warn { background: #3b2f13; color: #fbbf24; font-size: 12px; padding: 8px 12px; border-radius: 8px; }
    table { width: 100%; border-collapse: collapse; font-size: 12px; }
    th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid #262c38; white-space: nowrap; }
    td.wrap { white-space: normal; }
    .muted { color: #94a3b8; font-size: 12px; }
  </style>
</head>
<body>
  <div class="card">
    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
      <div>
        <h2 style="margin:0;">GOLD PERP — SCANNER & SIMULAÇÃO ($65)</h2>
        <div id="meta-line" class="muted">Carregando...</div>
      </div>
      <div class="warn">⚠️ PAPER TRADING — Nenhuma ordem real enviada</div>
    </div>
  </div>

  <div class="card" id="paper-box">Carregando banca simulada...</div>
  <div class="card" id="main-signal">Aguardando leitura...</div>

  <div class="card">
    <h3 style="margin-top:0;">Histórico de Sinais, Investimento e Lucro/Perda</h3>
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr>
            <th>Hora (UTC)</th>
            <th>Dir</th>
            <th>Score</th>
            <th>Preço</th>
            <th>Stop</th>
            <th>Alvo 1</th>
            <th>R/R</th>
            <th>Investido</th>
            <th>Status</th>
            <th>Lucro/Perda</th>
            <th>Banca</th>
            <th>Motivos</th>
          </tr>
        </thead>
        <tbody id="logs-body"></tbody>
      </table>
    </div>
  </div>

  <script>
    function fmtPnl(val) {
      if (val === null || val === undefined) return '-';
      const n = Number(val);
      const cls = n > 0 ? 'win' : (n < 0 ? 'loss' : '');
      const sign = n > 0 ? '+' : '';
      return `<span class="${cls}">${sign}$${n.toFixed(2)}</span>`;
    }

    async function refresh() {
      try {
        const res = await fetch('/api/status');
        const data = await res.json();
        const st = data.state;
        const s = st.snapshot;
        const p = data.paper || {};

        document.getElementById('meta-line').textContent =
          `Ativo: ${st.active_coin || '-'} | Status: ${st.status} | Atualizado: ${st.last_update || '-'}` +
          (st.error ? ` | Erro: ${st.error}` : '');

        const ot = p.open_trade;
        document.getElementById('paper-box').innerHTML = `
          <div class="grid">
            <div><div class="muted">Banca Inicial</div><strong>$${Number(p.initial_bankroll || 65).toFixed(2)}</strong></div>
            <div><div class="muted">Banca Atual</div><strong>$${Number(p.current_bankroll || 65).toFixed(2)}</strong></div>
            <div><div class="muted">Lucro/Perda Realizado</div><strong>${fmtPnl(p.realized_pnl || 0)}</strong></div>
            <div><div class="muted">Placar (Win / Loss)</div><strong>${p.wins || 0}W / ${p.losses || 0}L</strong></div>
            <div><div class="muted">Posição Aberta</div><strong>${ot ? `${ot.direction} ($${Number(ot.allocated_usd).toFixed(2)})` : 'Nenhuma'}</strong></div>
            <div><div class="muted">PnL Flutuante</div><strong>${ot ? fmtPnl(ot.floating_pnl || 0) : '-'}</strong></div>
          </div>
        `;

        if (s) {
          const dirClass = s.direction === 'LONG' ? 'long' : (s.direction === 'SHORT' ? 'short' : 'neutro');
          const icon = s.direction === 'LONG' ? '🟢' : (s.direction === 'SHORT' ? '🔴' : '⚪');
          const m = s.metrics || {};
          document.getElementById('main-signal').innerHTML = `
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px;">
              <div>
                <span class="pill ${dirClass}">${icon} ${s.direction}</span>
                <strong style="font-size:20px; margin-left:8px;">$${Number(s.price).toFixed(2)}</strong>
              </div>
              <div><strong>Score: ${s.score}/100</strong> (${s.decision})</div>
            </div>
            <div class="grid" style="margin-bottom:8px;">
              <div><div class="muted">Entrada</div><strong>${s.entry ? '$' + Number(s.entry).toFixed(2) : '-'}</strong></div>
              <div><div class="muted">Stop</div><strong>${s.stop ? '$' + Number(s.stop).toFixed(2) : '-'}</strong></div>
              <div><div class="muted">Alvo 1 / Alvo 2</div><strong>${s.target1 ? '$' + Number(s.target1).toFixed(2) + ' / $' + Number(s.target2).toFixed(2) : '-'}</strong></div>
              <div><div class="muted">Risco/Retorno</div><strong>${s.rr1 ? '1:' + s.rr1 + ' / 1:' + s.rr2 : '-'}</strong></div>
              <div><div class="muted">Alavancagem</div><strong>${s.leverage}</strong></div>
            </div>
            <div class="muted">
              1H: ${m.bias_1h} (RSI ${m.rsi_1h}) | 15M: ${m.bias_15m} (RSI ${m.rsi_15m}, Vol fechado ${m.vol_ratio_15m}x) | Book Top5: ${m.imbalance_top5_pct}%
            </div>
          `;
        }

        const tbody = document.getElementById('logs-body');
        tbody.innerHTML = (data.logs || []).map(r => `
          <tr>
            <td>${r.timestamp_utc.slice(11, 19)}</td>
            <td>${r.direction}</td>
            <td>${r.score}</td>
            <td>$${Number(r.price).toFixed(2)}</td>
            <td>${r.stop_price ? '$' + Number(r.stop_price).toFixed(2) : '-'}</td>
            <td>${r.target1_price ? '$' + Number(r.target1_price).toFixed(2) : '-'}</td>
            <td>${r.rr_1 ? '1:' + r.rr_1 : '-'}</td>
            <td>${r.allocated_usd ? '$' + Number(r.allocated_usd).toFixed(2) : '-'}</td>
            <td><strong>${r.trade_status || '-'}</strong></td>
            <td>${fmtPnl(r.pnl_usd)}</td>
            <td>${r.bankroll_after ? '$' + Number(r.bankroll_after).toFixed(2) : '-'}</td>
            <td class="muted wrap">${(r.reasons || []).join('; ')}</td>
          </tr>
        `).join('');
      } catch (e) {
        console.error(e);
      }
    }
    refresh();
    setInterval(refresh, 10000);
  </script>
</body>
</html>
"""
