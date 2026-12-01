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

# ---------------- CONFIGURAÇÃO CENTRAL ----------------
SIMULACAO_APENAS: bool = True  # Sempre True: execução real desligada
SCAN_INTERVAL_SECONDS: int = int(os.getenv("SCAN_INTERVAL_SECONDS", "90"))
MIN_SCORE: int = int(os.getenv("MIN_SCORE", "80"))
MIN_RR: float = float(os.getenv("MIN_RR", "2.0"))
DB_PATH: str = os.getenv("DB_PATH", "/tmp/gold_scanner_v4_3.db")
COIN_CANDIDATES: List[str] = [
    c.strip()
    for c in os.getenv("GOLD_COIN_CANDIDATES", "xyz:GOLD,GOLD").split(",")
    if c.strip()
]

# Banca e Rebalanceamento Controlado (Quarta: $65 | Sábado: $200)
INITIAL_BANKROLL_USD: float = float(os.getenv("TEST_BANKROLL_USD", "65.0"))
SLICE_MARGIN_PCT: float = float(os.getenv("SLICE_MARGIN_PCT", "15.0"))
MAX_TOTAL_MARGIN_PCT: float = float(os.getenv("MAX_TOTAL_MARGIN_PCT", "85.0"))
LEVERAGE_X: float = float(os.getenv("LEVERAGE_X", "1.0"))
DAILY_MAX_LOSS_PCT: float = float(os.getenv("DAILY_MAX_LOSS_PCT", "6.0"))

# Regras anti-empilhamento por ciclo
MAX_CYCLE_ENTRIES: int = int(os.getenv("MAX_CYCLE_ENTRIES", "3"))
MIN_REBALANCE_COOLDOWN_SEC: int = int(os.getenv("MIN_REBALANCE_COOLDOWN_SEC", "600"))
MIN_REBALANCE_MOVE_USD: float = float(os.getenv("MIN_REBALANCE_MOVE_USD", "2.50"))

# BB %b (apoio sem trava)
BB_PERIOD: int = int(os.getenv("BB_PERIOD", "20"))
BB_STD_DEV: float = float(os.getenv("BB_STD_DEV", "2.0"))
BB_LONG_MIN: float = float(os.getenv("BB_LONG_MIN", "0.96"))
BB_SHORT_MAX: float = float(os.getenv("BB_SHORT_MAX", "0.03"))

app = FastAPI(title="Gold Perp Scanner V4.3 — Simulação Estruturada")

LATEST_STATE: Dict[str, Any] = {
    "status": "starting",
    "last_update": None,
    "active_coin": None,
    "error": None,
    "snapshot": None,
    "last_action_label": "SEM POSIÇÃO",
}


def parse_utc_ts(ts_str: Optional[str]) -> float:
    if not ts_str:
        return 0.0
    clean = ts_str.replace(" UTC", "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(clean, fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            continue
    return 0.0


# ---------------- BANCO DE DADOS ----------------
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
                signal_label TEXT NOT NULL,
                position_state TEXT NOT NULL,
                entry_price REAL,
                stop_price REAL,
                target1_price REAL,
                target2_price REAL,
                rr_1 REAL,
                allocated_usd REAL,
                event_label TEXT NOT NULL,
                pnl_usd REAL,
                bankroll_after REAL,
                reasons_json TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS paper_positions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                opened_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                closed_at TEXT,
                coin TEXT NOT NULL,
                direction TEXT NOT NULL,
                avg_entry_price REAL NOT NULL,
                last_layer_price REAL NOT NULL,
                stop_price REAL NOT NULL,
                target1_price REAL NOT NULL,
                target2_price REAL NOT NULL,
                allocated_usd REAL NOT NULL,
                position_size_usd REAL NOT NULL,
                layer_count INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL,
                exit_price REAL,
                pnl_usd REAL DEFAULT 0.0
            )
            """
        )
        conn.commit()


def get_position_state_and_summary(current_price: Optional[float] = None) -> Dict[str, Any]:
    today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        open_row = conn.execute(
            "SELECT * FROM paper_positions WHERE status = 'ABERTA' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        closed_rows = conn.execute(
            "SELECT * FROM paper_positions WHERE status != 'ABERTA' ORDER BY id DESC"
        ).fetchall()
        last_pos_row = conn.execute(
            "SELECT * FROM paper_positions ORDER BY id DESC LIMIT 1"
        ).fetchone()

    realized_pnl = round(sum(float(r["pnl_usd"] or 0.0) for r in closed_rows), 2)
    daily_pnl = round(
        sum(
            float(r["pnl_usd"] or 0.0)
            for r in closed_rows
            if str(r["closed_at"] or "").startswith(today_prefix)
        ),
        2,
    )
    wins = sum(1 for r in closed_rows if r["status"] == "WIN")
    losses = sum(1 for r in closed_rows if r["status"] == "LOSS")
    current_bankroll = round(INITIAL_BANKROLL_USD + realized_pnl, 2)

    open_pos: Optional[Dict[str, Any]] = None
    allocated_total = 0.0
    floating_pnl = 0.0
    position_state = "SEM POSIÇÃO"

    if open_row:
        position_state = "SIMULADA ABERTA"
        open_pos = dict(open_row)
        allocated_total = float(open_pos["allocated_usd"] or 0.0)
        if current_price and current_price > 0:
            entry = float(open_pos["avg_entry_price"])
            pos_usd = float(open_pos["position_size_usd"])
            pct = (
                ((current_price - entry) / entry)
                if open_pos["direction"] == "LONG"
                else ((entry - current_price) / entry)
            )
            floating_pnl = round(pos_usd * pct, 2)
        open_pos["floating_pnl"] = floating_pnl
        open_pos["label"] = (
            "SIMULADA COMPRA" if open_pos["direction"] == "LONG" else "SIMULADA VENDA"
        )
    elif last_pos_row:
        position_state = "ENCERRADA"

    daily_loss_limit = round(INITIAL_BANKROLL_USD * (DAILY_MAX_LOSS_PCT / 100.0), 2)
    daily_halted = daily_pnl <= -daily_loss_limit

    last_event = "Nenhuma posição simulada registrada"
    if last_pos_row:
        lp = dict(last_pos_row)
        side_txt = "COMPRA (LONG)" if lp["direction"] == "LONG" else "VENDA (SHORT)"
        layers = int(lp["layer_count"] or 1)
        if lp["status"] == "ABERTA":
            tipo = f"CAMADA #{layers}/{MAX_CYCLE_ENTRIES}"
            last_event = (
                f"SIMULADA ABERTA — {side_txt} ({tipo}) | Médio ${float(lp['avg_entry_price']):.2f} "
                f"| Alocado ${float(lp['allocated_usd']):.2f}"
            )
        else:
            last_event = (
                f"ENCERRADA ({lp['status']}) — {side_txt} @ ${float(lp['exit_price']):.2f} "
                f"({float(lp['pnl_usd']):+.2f})"
            )

    return {
        "simulacao_apenas": SIMULACAO_APENAS,
        "position_state": position_state,
        "initial_bankroll": round(INITIAL_BANKROLL_USD, 2),
        "current_bankroll": current_bankroll,
        "free_margin": round(max(0.0, current_bankroll - allocated_total), 2),
        "allocated_total": round(allocated_total, 2),
        "realized_pnl": realized_pnl,
        "daily_pnl": daily_pnl,
        "daily_loss_limit": daily_loss_limit,
        "daily_halted": daily_halted,
        "floating_pnl": floating_pnl,
        "wins": wins,
        "losses": losses,
        "max_cycle_entries": MAX_CYCLE_ENTRIES,
        "open_position": open_pos,
        "last_event": last_event,
    }


def check_exit_open_position(current_price: float, now_iso: str) -> Optional[Dict[str, Any]]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM paper_positions WHERE status = 'ABERTA' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not row:
            return None

        pos = dict(row)
        direction = pos["direction"]
        entry = float(pos["avg_entry_price"])
        stop = float(pos["stop_price"])
        target1 = float(pos["target1_price"])
        pos_usd = float(pos["position_size_usd"])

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
            pct_move = (
                ((exit_px - entry) / entry)
                if direction == "LONG"
                else ((entry - exit_px) / entry)
            )
            pnl = round(pos_usd * pct_move, 2)
            conn.execute(
                """
                UPDATE paper_positions
                SET status = ?, updated_at = ?, closed_at = ?, exit_price = ?, pnl_usd = ?
                WHERE id = ?
                """,
                (new_status, now_iso, now_iso, exit_px, pnl, pos["id"]),
            )
            conn.commit()
            pos["status"] = new_status
            pos["exit_price"] = exit_px
            pos["pnl_usd"] = pnl
            return pos

    return None


def process_simulated_position(
    snap: Dict[str, Any], closed_pos: Optional[Dict[str, Any]]
) -> Tuple[Optional[float], str, str, Optional[float], float]:
    summary = get_position_state_and_summary(snap["price"])
    bankroll = summary["current_bankroll"]
    open_pos = summary["open_position"]

    if closed_pos:
        pnl_val = float(closed_pos["pnl_usd"] or 0.0)
        return (
            None,
            "ENCERRADA",
            f"ENCERRADA {closed_pos['status']} @ ${float(closed_pos['exit_price']):.2f}",
            pnl_val,
            bankroll,
        )

    if summary["daily_halted"]:
        state_now = "SIMULADA ABERTA" if open_pos else "SEM POSIÇÃO"
        return None, state_now, f"TRAVA DIÁRIA (-{DAILY_MAX_LOSS_PCT:.0f}%)", None, bankroll

    if snap["decision"] != "ALERTA" or snap["score"] < MIN_SCORE or not snap.get("entry") or not snap.get("stop"):
        if open_pos:
            layers = int(open_pos["layer_count"] or 1)
            return (
                None,
                "SIMULADA ABERTA",
                f"MANTIDA ({layers}/{MAX_CYCLE_ENTRIES} camadas | Médio ${float(open_pos['avg_entry_price']):.2f})",
                None,
                bankroll,
            )
        return None, summary["position_state"], "SEM NOVA ENTRADA", None, bankroll

    new_price = float(snap["entry"])

    if open_pos:
        if open_pos["direction"] != snap["direction"]:
            return (
                None,
                "SIMULADA ABERTA",
                f"AGUARDANDO FECHAR {open_pos['direction']}",
                None,
                bankroll,
            )

        current_layers = int(open_pos["layer_count"] or 1)
        if current_layers >= MAX_CYCLE_ENTRIES:
            return (
                None,
                "SIMULADA ABERTA",
                f"LIMITE DE CAMADAS ({current_layers}/{MAX_CYCLE_ENTRIES})",
                None,
                bankroll,
            )

        last_upd_ts = parse_utc_ts(open_pos.get("updated_at"))
        now_ts = parse_utc_ts(snap.get("timestamp_utc"))
        elapsed_sec = now_ts - last_upd_ts if (last_upd_ts and now_ts) else MIN_REBALANCE_COOLDOWN_SEC
        if elapsed_sec < MIN_REBALANCE_COOLDOWN_SEC:
            rem = int(MIN_REBALANCE_COOLDOWN_SEC - elapsed_sec)
            return (
                None,
                "SIMULADA ABERTA",
                f"COOLDOWN REBALANCE ({rem}s)",
                None,
                bankroll,
            )

        last_layer_px = float(open_pos.get("last_layer_price") or open_pos["avg_entry_price"])
        price_delta_usd = abs(new_price - last_layer_px)
        if price_delta_usd < MIN_REBALANCE_MOVE_USD:
            return (
                None,
                "SIMULADA ABERTA",
                f"DISTÂNCIA MÍNIMA (${price_delta_usd:.2f} < ${MIN_REBALANCE_MOVE_USD:.2f})",
                None,
                bankroll,
            )

    max_alloc_allowed = round(bankroll * (MAX_TOTAL_MARGIN_PCT / 100.0), 2)
    current_alloc = float(open_pos["allocated_usd"]) if open_pos else 0.0
    remaining_capacity = round(max(0.0, max_alloc_allowed - current_alloc), 2)
    slice_usd = round(bankroll * (SLICE_MARGIN_PCT / 100.0), 2)
    add_alloc = round(min(slice_usd, remaining_capacity, summary["free_margin"]), 2)

    if add_alloc < 1.0:
        state_now = "SIMULADA ABERTA" if open_pos else "SEM POSIÇÃO"
        return None, state_now, "MARGEM INSUFICIENTE", None, bankroll

    add_size_usd = round(add_alloc * LEVERAGE_X, 2)

    with sqlite3.connect(DB_PATH) as conn:
        if not open_pos:
            conn.execute(
                """
                INSERT INTO paper_positions (
                    opened_at, updated_at, coin, direction, avg_entry_price,
                    last_layer_price, stop_price, target1_price, target2_price,
                    allocated_usd, position_size_usd, layer_count, status, pnl_usd
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, 'ABERTA', 0.0)
                """,
                (
                    snap["timestamp_utc"],
                    snap["timestamp_utc"],
                    snap["coin"],
                    snap["direction"],
                    new_price,
                    new_price,
                    float(snap["stop"]),
                    float(snap["target1"]),
                    float(snap["target2"]),
                    add_alloc,
                    add_size_usd,
                ),
            )
            conn.commit()
            side_lbl = "COMPRA" if snap["direction"] == "LONG" else "VENDA"
            return add_alloc, "SIMULADA ABERTA", f"SIMULADA {side_lbl} #1/{MAX_CYCLE_ENTRIES}", None, bankroll

        old_entry = float(open_pos["avg_entry_price"])
        old_size = float(open_pos["position_size_usd"])
        old_alloc = float(open_pos["allocated_usd"])
        new_layer = int(open_pos["layer_count"] or 1) + 1

        total_size = round(old_size + add_size_usd, 2)
        total_alloc = round(old_alloc + add_alloc, 2)
        new_avg_entry = round(((old_entry * old_size) + (new_price * add_size_usd)) / total_size, 2)

        stop_dist = abs(float(snap["entry"]) - float(snap["stop"]))
        if snap["direction"] == "LONG":
            new_stop = round(new_avg_entry - stop_dist, 2)
            new_target1 = round(new_avg_entry + MIN_RR * stop_dist, 2)
            new_target2 = round(new_avg_entry + (MIN_RR * 2.0) * stop_dist, 2)
        else:
            new_stop = round(new_avg_entry + stop_dist, 2)
            new_target1 = round(new_avg_entry - MIN_RR * stop_dist, 2)
            new_target2 = round(new_avg_entry - (MIN_RR * 2.0) * stop_dist, 2)

        conn.execute(
            """
            UPDATE paper_positions
            SET updated_at = ?, avg_entry_price = ?, last_layer_price = ?,
                stop_price = ?, target1_price = ?, target2_price = ?,
                allocated_usd = ?, position_size_usd = ?, layer_count = ?
            WHERE id = ?
            """,
            (
                snap["timestamp_utc"],
                new_avg_entry,
                new_price,
                new_stop,
                new_target1,
                new_target2,
                total_alloc,
                total_size,
                new_layer,
                open_pos["id"],
            ),
        )
        conn.commit()

    side_lbl = "COMPRA" if snap["direction"] == "LONG" else "VENDA"
    return (
        add_alloc,
        "SIMULADA ABERTA",
        f"REBALANCE #{new_layer}/{MAX_CYCLE_ENTRIES} ({side_lbl} | Médio ${new_avg_entry:.2f})",
        None,
        bankroll,
    )


def save_log(
    snap: Dict[str, Any],
    allocated_usd: Optional[float],
    position_state: str,
    event_label: str,
    pnl_usd: Optional[float],
    bankroll_after: float,
) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO signal_logs (
                timestamp_utc, coin, price, direction, decision, score,
                signal_label, position_state, entry_price, stop_price,
                target1_price, target2_price, rr_1, allocated_usd,
                event_label, pnl_usd, bankroll_after, reasons_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                snap["timestamp_utc"],
                snap["coin"],
                snap["price"],
                snap["direction"],
                snap["decision"],
                snap["score"],
                snap["signal_label"],
                position_state,
                snap.get("entry"),
                snap.get("stop"),
                snap.get("target1"),
                snap.get("target2"),
                snap.get("rr1"),
                allocated_usd,
                event_label,
                pnl_usd,
                bankroll_after,
                json.dumps(snap.get("reasons", []), ensure_ascii=False),
            ),
        )
        conn.commit()


def fetch_ordered_logs(limit: int = 60) -> List[Dict[str, Any]]:
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM signal_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()

    items: List[Dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["reasons"] = json.loads(item.pop("reasons_json"))
        item["_ts"] = parse_utc_ts(item.get("timestamp_utc"))
        items.append(item)

    items.sort(key=lambda x: (x["_ts"], x["id"]), reverse=True)
    for it in items:
        it.pop("_ts", None)
    return items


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


def calc_bb_pct_b(
    values: List[float], period: int = BB_PERIOD, std_mult: float = BB_STD_DEV
) -> Optional[float]:
    if len(values) < period:
        return None
    window = values[-period:]
    mid = sum(window) / period
    variance = sum((x - mid) ** 2 for x in window) / period
    std = math.sqrt(variance)
    if std == 0.0:
        return 0.5
    upper = mid + std_mult * std
    lower = mid - std_mult * std
    band_width = upper - lower
    if band_width == 0.0:
        return 0.5
    return round((values[-1] - lower) / band_width, 2)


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
async def hl_post(client: httpx.AsyncClient, payload: Dict[str, Any], retries: int = 3) -> Any:
    backoff = 5.0
    for attempt in range(retries):
        resp = await client.post(HL_INFO_URL, json=payload, timeout=15.0)
        if resp.status_code == 429:
            if attempt == retries - 1:
                resp.raise_for_status()
            await asyncio.sleep(backoff)
            backoff *= 2.0
            continue
        resp.raise_for_status()
        return resp.json()
    raise RuntimeError("Falha ao consultar API da Hyperliquid")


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
    bb_pct_b_15m = calc_bb_pct_b(close_15m, BB_PERIOD, BB_STD_DEV)
    bb_pct_b_1h = calc_bb_pct_b(close_1h, BB_PERIOD, BB_STD_DEV)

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
    bb_bonus = 0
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
        if bb_pct_b_15m is not None:
            if bb_pct_b_15m >= BB_LONG_MIN:
                bb_bonus += 4
                reasons.append(f"BB %b {bb_pct_b_15m:.2f} (impulso alta)")
            else:
                reasons.append(f"BB %b {bb_pct_b_15m:.2f}")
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
        if bb_pct_b_15m is not None:
            if bb_pct_b_15m <= BB_SHORT_MAX:
                bb_bonus += 4
                reasons.append(f"BB %b {bb_pct_b_15m:.2f} (pressão queda)")
            else:
                reasons.append(f"BB %b {bb_pct_b_15m:.2f}")
    else:
        if bb_pct_b_15m is not None:
            reasons.append(f"BB %b {bb_pct_b_15m:.2f}")

    momentum_score = min(25, momentum_score)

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

    total_score = min(100, int(trend_score + momentum_score + flow_score + risk_score + bb_bonus))
    rr_ok = (rr1 is not None) and (rr1 >= MIN_RR)
    score_ok = (total_score >= MIN_SCORE) and (direction in ("LONG", "SHORT"))
    decision = "ALERTA" if (score_ok and rr_ok) else "IGNORA"

    if decision == "IGNORA":
        if direction == "NEUTRO":
            reasons.append("Sem força direcional (NEUTRO)")
        if total_score < MIN_SCORE:
            reasons.append(f"Score {total_score} < {MIN_SCORE}")

    signal_label = f"{direction} {total_score}"

    return {
        "timestamp_utc": now_iso,
        "coin": coin,
        "price": price,
        "direction": direction,
        "decision": decision,
        "score": total_score,
        "signal_label": signal_label,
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
            "bb_pct_b_15m": bb_pct_b_15m,
            "bb_pct_b_1h": bb_pct_b_1h,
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
    scan_delay = float(os.getenv("SCAN_INTERVAL_SECONDS", "90"))

    while True:
        sleep_for = scan_delay
        try:
            async with httpx.AsyncClient() as client:
                if not active_coin:
                    active_coin = await resolve_gold_coin(client)
                    await asyncio.sleep(0.5)

                dex_name = active_coin.split(":", 1)[0] if ":" in active_coin else ""
                meta_payload: Dict[str, Any] = {"type": "metaAndAssetCtxs"}
                if dex_name:
                    meta_payload["dex"] = dex_name

                meta_res = await hl_post(client, meta_payload)
                await asyncio.sleep(0.5)
                book_res = await hl_post(client, {"type": "l2Book", "coin": active_coin})
                await asyncio.sleep(0.5)
                c1h = await fetch_candles(client, active_coin, "1h", lookback_hours=180)
                await asyncio.sleep(0.5)
                c15m = await fetch_candles(client, active_coin, "15m", lookback_hours=36)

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
                closed_pos = check_exit_open_position(snap["price"], snap["timestamp_utc"])
                allocated_usd, pos_state, event_label, pnl_now, bankroll_now = process_simulated_position(
                    snap, closed_pos
                )
                save_log(snap, allocated_usd, pos_state, event_label, pnl_now, bankroll_now)

                LATEST_STATE["status"] = "running"
                LATEST_STATE["last_update"] = snap["timestamp_utc"]
                LATEST_STATE["active_coin"] = active_coin
                LATEST_STATE["error"] = None
                LATEST_STATE["snapshot"] = snap
                LATEST_STATE["last_action_label"] = event_label
        except httpx.HTTPStatusError as exc:
            LATEST_STATE["status"] = "error"
            LATEST_STATE["error"] = str(exc)
            if exc.response is not None and exc.response.status_code == 429:
                sleep_for = 90.0
            else:
                active_coin = None
        except Exception as exc:
            active_coin = None
            LATEST_STATE["status"] = "error"
            LATEST_STATE["error"] = str(exc)

        await asyncio.sleep(sleep_for)


@app.on_event("startup")
async def on_startup() -> None:
    asyncio.create_task(scanner_loop())


# ---------------- ROTAS API + PAINEL WEB ----------------
@app.get("/api/status")
def api_status() -> JSONResponse:
    snap = LATEST_STATE.get("snapshot") or {}
    current_px = snap.get("price")
    return JSONResponse(
        {
            "state": LATEST_STATE,
            "paper": get_position_state_and_summary(current_px),
            "logs": fetch_ordered_logs(limit=60),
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
  <title>Gold Perp Scanner V4.3 — Simulação Estruturada</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #111317; color: #f2f4f8; margin: 0; padding: 16px; }
    .card { background: #1a1e26; border: 1px solid #2b313e; border-radius: 12px; padding: 16px; margin-bottom: 14px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(145px, 1fr)); gap: 10px; }
    .pill { display: inline-block; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 12px; }
    .long { background: #133826; color: #4ade80; }
    .short { background: #3b171d; color: #f87171; }
    .neutro { background: #2c313d; color: #cbd5e1; }
    .state-open { background: #16324f; color: #7dd3fc; }
    .state-closed { background: #292d36; color: #e2e8f0; }
    .win { color: #4ade80; font-weight: 700; }
    .loss { color: #f87171; font-weight: 700; }
    .warn { background: #3b2f13; color: #fbbf24; font-size: 12px; padding: 8px 12px; border-radius: 8px; }
    .event-bar { background: #142236; border: 1px solid #28466e; color: #93c5fd; font-size: 12px; padding: 8px 12px; border-radius: 8px; margin-top: 10px; }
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
        <h2 style="margin:0;">GOLD PERP — SCANNER V4.3 (SIMULAÇÃO ESTRUTURADA)</h2>
        <div id="meta-line" class="muted">Carregando...</div>
      </div>
      <div class="warn">SIMULACAO_APENAS = True — Nenhuma ordem real enviada</div>
    </div>
  </div>

  <div class="card" id="paper-box">Carregando estado da posição simulada...</div>
  <div class="card" id="main-signal">Aguardando sinal atual...</div>

  <div class="card">
    <h3 style="margin-top:0;">Histórico Ordenado (Sinal Atual vs. Estado da Posição Simulada)</h3>
    <div style="overflow-x:auto;">
      <table>
        <thead>
          <tr>
            <th>Hora (UTC)</th>
            <th>Sinal Atual</th>
            <th>Estado Posição</th>
            <th>Preço</th>
            <th>Stop</th>
            <th>Alvo 1</th>
            <th>R/R</th>
            <th>Alocado</th>
            <th>Evento / Camada</th>
            <th>PnL</th>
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

        const op = p.open_position;
        const posState = p.position_state || 'SEM POSIÇÃO';
        const posBadgeClass = posState === 'SIMULADA ABERTA' ? 'state-open' : 'state-closed';
        const opTxt = op
          ? `${op.label} | Camadas: ${op.layer_count}/${p.max_cycle_entries || 3} | Médio $${Number(op.avg_entry_price).toFixed(2)} | Stop $${Number(op.stop_price).toFixed(2)} | Alvo 1 $${Number(op.target1_price).toFixed(2)}`
          : 'Nenhuma posição simulada aberta';

        document.getElementById('paper-box').innerHTML = `
          <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; flex-wrap:wrap; gap:8px;">
            <div><strong>Estado da Posição Simulada:</strong> <span class="pill ${posBadgeClass}">${posState}</span></div>
            <div class="muted">Camadas máx/ciclo: ${p.max_cycle_entries || 3} | Execução real: DESLIGADA</div>
          </div>
          <div class="grid">
            <div><div class="muted">Banca Inicial</div><strong>$${Number(p.initial_bankroll || 65).toFixed(2)}</strong></div>
            <div><div class="muted">Banca Atual</div><strong>$${Number(p.current_bankroll || 65).toFixed(2)}</strong></div>
            <div><div class="muted">Alocado / Livre</div><strong>$${Number(p.allocated_total || 0).toFixed(2)} / $${Number(p.free_margin || 65).toFixed(2)}</strong></div>
            <div><div class="muted">Lucro/Perda Realizado</div><strong>${fmtPnl(p.realized_pnl || 0)}</strong></div>
            <div><div class="muted">Placar (Win / Loss)</div><strong>${p.wins || 0}W / ${p.losses || 0}L</strong></div>
            <div><div class="muted">PnL Flutuante</div><strong>${fmtPnl(p.floating_pnl || 0)}</strong></div>
          </div>
          <div class="event-bar">
            <strong>Detalhe da Posição:</strong> ${opTxt}<br/>
            <strong>Último Evento:</strong> ${p.last_event || '-'}
          </div>
        `;

        if (s) {
          const dirClass = s.direction === 'LONG' ? 'long' : (s.direction === 'SHORT' ? 'short' : 'neutro');
          const icon = s.direction === 'LONG' ? '🟢' : (s.direction === 'SHORT' ? '🔴' : '⚪');
          const m = s.metrics || {};
          const bbStr = (m.bb_pct_b_15m !== null && m.bb_pct_b_15m !== undefined)
            ? Number(m.bb_pct_b_15m).toFixed(2)
            : '-';
          document.getElementById('main-signal').innerHTML = `
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:10px; flex-wrap:wrap; gap:8px;">
              <div>
                <span class="muted" style="margin-right:6px;">Sinal Atual:</span>
                <span class="pill ${dirClass}">${icon} ${s.signal_label || (s.direction + ' ' + s.score)}</span>
                <strong style="font-size:20px; margin-left:8px;">$${Number(s.price).toFixed(2)}</strong>
              </div>
              <div><strong>Score: ${s.score}/100</strong> (${s.decision})</div>
            </div>
            <div class="grid" style="margin-bottom:8px;">
              <div><div class="muted">Entrada Ref.</div><strong>${s.entry ? '$' + Number(s.entry).toFixed(2) : '-'}</strong></div>
              <div><div class="muted">Stop (1x)</div><strong>${s.stop ? '$' + Number(s.stop).toFixed(2) : '-'}</strong></div>
              <div><div class="muted">Alvo 1 (2x) / Alvo 2 (4x)</div><strong>${s.target1 ? '$' + Number(s.target1).toFixed(2) + ' / $' + Number(s.target2).toFixed(2) : '-'}</strong></div>
              <div><div class="muted">Risco/Retorno</div><strong>${s.rr1 ? '1:' + s.rr1 + ' / 1:' + s.rr2 : '-'}</strong></div>
              <div><div class="muted">BB %b (15M)</div><strong>${bbStr}</strong></div>
              <div><div class="muted">Alavancagem</div><strong>${s.leverage}</strong></div>
            </div>
            <div class="muted">
              1H: ${m.bias_1h} (RSI ${m.rsi_1h}) | 15M: ${m.bias_15m} (RSI ${m.rsi_15m}, BB %b ${bbStr}, Vol fechado ${m.vol_ratio_15m}x) | Book Top5: ${m.imbalance_top5_pct}%
            </div>
          `;
        }

        const tbody = document.getElementById('logs-body');
        tbody.innerHTML = (data.logs || []).map(r => `
          <tr>
            <td>${(r.timestamp_utc || '').slice(11, 19)}</td>
            <td><strong>${r.signal_label || (r.direction + ' ' + r.score)}</strong></td>
            <td>${r.position_state || '-'}</td>
            <td>$${Number(r.price).toFixed(2)}</td>
            <td>${r.stop_price ? '$' + Number(r.stop_price).toFixed(2) : '-'}</td>
            <td>${r.target1_price ? '$' + Number(r.target1_price).toFixed(2) : '-'}</td>
            <td>${r.rr_1 ? '1:' + r.rr_1 : '-'}</td>
            <td>${r.allocated_usd ? '$' + Number(r.allocated_usd).toFixed(2) : '-'}</td>
            <td><strong>${r.event_label || '-'}</strong></td>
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
