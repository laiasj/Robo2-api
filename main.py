import asyncio
import json
import math
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
import numpy as np
from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse

HL_INFO_URL = "https://api.hyperliquid.xyz/info"

SCAN_INTERVAL_SECONDS = int(os.getenv("SCAN_INTERVAL_SECONDS", "60"))
MIN_SCORE = int(os.getenv("MIN_SCORE", "70"))
MIN_RR = float(os.getenv("MIN_RR", "2.0"))
DB_PATH = os.getenv("DB_PATH", "/tmp/gold_scanner.db")
COIN_CANDIDATES = [
    c.strip()
    for c in os.getenv("GOLD_COIN_CANDIDATES", "xyz:GOLD,GOLD").split(",")
    if c.strip()
]
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()

app = FastAPI(title="Gold Perp Scanner V2 (Read-Only)")

LATEST_STATE: Dict[str, Any] = {
    "status": "starting",
    "last_update": None,
    "active_coin": None,
    "error": None,
    "snapshot": None,
}


# ---------------- BANCO DE DADOS (LOG DE TODOS OS SINAIS) ----------------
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
                trend_score INTEGER NOT NULL,
                momentum_score INTEGER NOT NULL,
                flow_score INTEGER NOT NULL,
                risk_score INTEGER NOT NULL,
                entry_price REAL,
                stop_price REAL,
                target1_price REAL,
                target2_price REAL,
                rr_1 REAL,
                rr_2 REAL,
                suggested_leverage TEXT,
                reasons_json TEXT NOT NULL,
                metrics_json TEXT NOT NULL
            )
            """
        )
        conn.commit()


def save_log(record: Dict[str, Any]) -> None:
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO signal_logs (
                timestamp_utc, coin, price, direction, decision, score,
                trend_score, momentum_score, flow_score, risk_score,
                entry_price, stop_price, target1_price, target2_price,
                rr_1, rr_2, suggested_leverage, reasons_json, metrics_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                record["timestamp_utc"],
                record["coin"],
                record["price"],
                record["direction"],
                record["decision"],
                record["score"],
                record["breakdown"]["trend"],
                record["breakdown"]["momentum"],
                record["breakdown"]["flow"],
                record["breakdown"]["risk"],
                record.get("entry"),
                record.get("stop"),
                record.get("target1"),
                record.get("target2"),
                record.get("rr1"),
                record.get("rr2"),
                record.get("leverage"),
                json.dumps(record.get("reasons", []), ensure_ascii=False),
                json.dumps(record.get("metrics", {}), ensure_ascii=False),
            ),
        )
        conn.commit()


def fetch_recent_logs(limit: int = 80, only_alerts: bool = False) -> List[Dict[str, Any]]:
    query = "SELECT * FROM signal_logs"
    params: Tuple[Any, ...] = ()
    if only_alerts:
        query += " WHERE decision = ?"
        params = ("ALERTA",)
    query += " ORDER BY id DESC LIMIT ?"
    params = params + (limit,)

    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(query, params).fetchall()

    out = []
    for r in rows:
        item = dict(r)
        item["reasons"] = json.loads(item.pop("reasons_json"))
        item["metrics"] = json.loads(item.pop("metrics_json"))
        out.append(item)
    return out


# ---------------- INDICADORES TÉCNICOS ----------------
def ema(values: np.ndarray, period: int) -> np.ndarray:
    if len(values) < period:
        return np.full(len(values), np.nan)
    alpha = 2.0 / (period + 1.0)
    result = np.empty(len(values), dtype=float)
    result[:period] = np.nan
    result[period - 1] = float(np.mean(values[:period]))
    for i in range(period, len(values)):
        result[i] = alpha * float(values[i]) + (1.0 - alpha) * result[i - 1]
    return result


def rsi(values: np.ndarray, period: int = 14) -> float:
    if len(values) <= period:
        return 50.0
    deltas = np.diff(values)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)

    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + float(gains[i])) / period
        avg_loss = (avg_loss * (period - 1) + float(losses[i])) / period

    if avg_loss == 0.0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)


def atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14) -> float:
    if len(closes) < period + 1:
        return float(np.mean(highs - lows)) if len(highs) else 1.0
    prev_close = closes[:-1]
    tr = np.maximum(
        highs[1:] - lows[1:],
        np.maximum(np.abs(highs[1:] - prev_close), np.abs(lows[1:] - prev_close)),
    )
    return float(np.mean(tr[-period:]))


def market_structure(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray) -> Tuple[str, bool]:
    """Retorna (descricao_estrutura, houve_rompimento_recente)."""
    if len(closes) < 12:
        return "INDEFINIDA", False
    h1, h2 = float(np.max(highs[-10:-5])), float(np.max(highs[-5:]))
    l1, l2 = float(np.min(lows[-10:-5])), float(np.min(lows[-5:]))
    last_close = float(closes[-1])
    prev_high = float(np.max(highs[-6:-1]))
    prev_low = float(np.min(lows[-6:-1]))

    breakout = last_close > prev_high or last_close < prev_low
    if h2 > h1 and l2 > l1:
        return "HIGHER HIGH / HIGHER LOW", breakout
    if h2 < h1 and l2 < l1:
        return "LOWER HIGH / LOWER LOW", breakout
    return "CONSOLIDACAO / MISTA", breakout


def parse_candles(raw: List[Dict[str, Any]]) -> Dict[str, np.ndarray]:
    if not raw:
        return {
            "open": np.array([]),
            "high": np.array([]),
            "low": np.array([]),
            "close": np.array([]),
            "volume": np.array([]),
        }
    return {
        "open": np.array([float(c["o"]) for c in raw], dtype=float),
        "high": np.array([float(c["h"]) for c in raw], dtype=float),
        "low": np.array([float(c["l"]) for c in raw], dtype=float),
        "close": np.array([float(c["c"]) for c in raw], dtype=float),
        "volume": np.array([float(c["v"]) for c in raw], dtype=float),
    }


# ---------------- COLETA HYPERLIQUID PUBLIC INFO ----------------
async def hl_post(client: httpx.AsyncClient, payload: Dict[str, Any]) -> Any:
    resp = await client.post(HL_INFO_URL, json=payload, timeout=15.0)
    resp.raise_for_status()
    return resp.json()


async def resolve_gold_coin(client: httpx.AsyncClient) -> Tuple[str, Optional[Dict[str, Any]]]:
    """Testa candidatos (ex: xyz:GOLD, GOLD) e retorna o identificador ativo e contexto de perp."""
    for candidate in COIN_CANDIDATES:
        dex_name = candidate.split(":", 1)[0] if ":" in candidate else ""
        meta_payload: Dict[str, Any] = {"type": "metaAndAssetCtxs"}
        if dex_name:
            meta_payload["dex"] = dex_name

        try:
            meta_res = await hl_post(client, meta_payload)
        except Exception:
            meta_res = None

        ctx_match = None
        if isinstance(meta_res, list) and len(meta_res) >= 2:
            universe = meta_res[0].get("universe", [])
            ctxs = meta_res[1]
            for idx, asset in enumerate(universe):
                name = asset.get("name", "")
                full_name = f"{dex_name}:{name}" if dex_name and not name.startswith(f"{dex_name}:") else name
                if name == candidate or full_name == candidate or name.upper().endswith("GOLD"):
                    if idx < len(ctxs):
                        ctx_match = ctxs[idx]
                        break

        book_res = await hl_post(client, {"type": "l2Book", "coin": candidate})
        levels = book_res.get("levels", []) if isinstance(book_res, dict) else []
        bids = levels[0] if len(levels) > 0 else []
        asks = levels[1] if len(levels) > 1 else []
        if bids or asks or ctx_match is not None:
            return candidate, ctx_match

    raise RuntimeError(f"Nenhum identificador de Gold encontrado em {COIN_CANDIDATES}")


async def fetch_candles(client: httpx.AsyncClient, coin: str, interval: str, lookback_hours: int) -> Dict[str, np.ndarray]:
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


# ---------------- MOTOR DE AVALIAÇÃO (SCORE 0–100) ----------------
def evaluate_gold_setup(
    coin: str,
    c1h: Dict[str, np.ndarray],
    c15m: Dict[str, np.ndarray],
    book: Dict[str, Any],
    asset_ctx: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    levels = book.get("levels", []) if isinstance(book, dict) else []
    bids = levels[0][:20] if len(levels) > 0 else []
    asks = levels[1][:20] if len(levels) > 1 else []

    best_bid = float(bids[0]["px"]) if bids else float(c15m["close"][-1])
    best_ask = float(asks[0]["px"]) if asks else float(c15m["close"][-1])
    mid_price = (best_bid + best_ask) / 2.0 if (bids and asks) else float(c15m["close"][-1])
    price = round(mid_price, 2)

    spread_abs = max(0.0, best_ask - best_bid)
    spread_pct = (spread_abs / price * 100.0) if price > 0 else 0.0

    # Book dinâmico: 5 primeiros níveis + profundidade até 20 níveis
    bid_top5 = sum(float(x["px"]) * float(x["sz"]) for x in bids[:5])
    ask_top5 = sum(float(x["px"]) * float(x["sz"]) for x in asks[:5])
    tot_top5 = bid_top5 + ask_top5
    imbalance_top5_pct = ((bid_top5 - ask_top5) / tot_top5 * 100.0) if tot_top5 > 0 else 0.0

    bid_l20 = sum(float(x["px"]) * float(x["sz"]) for x in bids)
    ask_l20 = sum(float(x["px"]) * float(x["sz"]) for x in asks)
    tot_l20 = bid_l20 + ask_l20
    imbalance_l20_pct = ((bid_l20 - ask_l20) / tot_l20 * 100.0) if tot_l20 > 0 else 0.0

    funding_rate = float(asset_ctx.get("funding", 0.0)) if isinstance(asset_ctx, dict) else 0.0
    funding_pct = funding_rate * 100.0
    open_interest = float(asset_ctx.get("openInterest", 0.0)) if isinstance(asset_ctx, dict) else 0.0

    # 1. TENDÊNCIA (35 pts): 1H (EMA 21/50/200) + 15M (EMA 9/21/50) + estrutura
    close_1h = c1h["close"]
    ema21_1h = ema(close_1h, 21)[-1]
    ema50_1h = ema(close_1h, 50)[-1]
    ema200_1h = ema(close_1h, 200)[-1]

    bull_1h = (
        not math.isnan(ema21_1h)
        and not math.isnan(ema50_1h)
        and price > ema21_1h
        and ema21_1h >= ema50_1h
        and (math.isnan(ema200_1h) or price >= ema200_1h * 0.995)
    )
    bear_1h = (
        not math.isnan(ema21_1h)
        and not math.isnan(ema50_1h)
        and price < ema21_1h
        and ema21_1h <= ema50_1h
        and (math.isnan(ema200_1h) or price <= ema200_1h * 1.005)
    )
    bias_1h = "BULLISH" if bull_1h else ("BEARISH" if bear_1h else "NEUTRO")

    close_15m = c15m["close"]
    open_15m = c15m["open"]
    high_15m = c15m["high"]
    low_15m = c15m["low"]
    vol_15m = c15m["volume"]

    ema9_15m = ema(close_15m, 9)[-1]
    ema21_15m = ema(close_15m, 21)[-1]
    ema50_15m = ema(close_15m, 50)[-1]

    bull_15m = (
        not math.isnan(ema9_15m)
        and not math.isnan(ema21_15m)
        and price > ema9_15m
        and ema9_15m >= ema21_15m
        and (math.isnan(ema50_15m) or ema21_15m >= ema50_15m * 0.998)
    )
    bear_15m = (
        not math.isnan(ema9_15m)
        and not math.isnan(ema21_15m)
        and price < ema9_15m
        and ema9_15m <= ema21_15m
        and (math.isnan(ema50_15m) or ema21_15m <= ema50_15m * 1.002)
    )
    bias_15m = "BULLISH" if bull_15m else ("BEARISH" if bear_15m else "NEUTRO")

    struct_1h, _ = market_structure(c1h["high"], c1h["low"], close_1h)
    struct_15m, breakout_15m = market_structure(high_15m, low_15m, close_15m)

    # Direção candidata
    bull_votes = int(bull_1h) + int(bull_15m) + int("HIGHER HIGH" in struct_1h) + int("HIGHER HIGH" in struct_15m) + int(imbalance_top5_pct > 5)
    bear_votes = int(bear_1h) + int(bear_15m) + int("LOWER HIGH" in struct_1h) + int("LOWER HIGH" in struct_15m) + int(imbalance_top5_pct < -5)

    if bull_votes > bear_votes and bull_votes >= 2:
        direction = "LONG"
    elif bear_votes > bull_votes and bear_votes >= 2:
        direction = "SHORT"
    else:
        direction = "NEUTRO"

    # Pontuação Tendência (0..35)
    trend_score = 0
    reasons: List[str] = []
    if direction == "LONG":
        if bias_1h == "BULLISH":
            trend_score += 14
            reasons.append("1H alinhado em alta (EMAs 21/50/200)")
        if bias_15m == "BULLISH":
            trend_score += 11
            reasons.append("15M em alta (EMAs 9/21/50)")
        if "HIGHER HIGH" in struct_15m or "HIGHER HIGH" in struct_1h:
            trend_score += 6
            reasons.append(f"Estrutura {struct_15m}")
        if breakout_15m:
            trend_score += 4
            reasons.append("Rompimento de estrutura recente no 15M")
    elif direction == "SHORT":
        if bias_1h == "BEARISH":
            trend_score += 14
            reasons.append("1H alinhado em baixa (EMAs 21/50/200)")
        if bias_15m == "BEARISH":
            trend_score += 11
            reasons.append("15M em baixa (EMAs 9/21/50)")
        if "LOWER HIGH" in struct_15m or "LOWER HIGH" in struct_1h:
            trend_score += 6
            reasons.append(f"Estrutura {struct_15m}")
        if breakout_15m:
            trend_score += 4
            reasons.append("Rompimento de estrutura recente no 15M")
    trend_score = min(35, trend_score)

    # 2. MOMENTUM (25 pts): RSI 15m, RSI 1h, volume vs média, confirmação candle
    rsi_1h = rsi(close_1h, 14)
    rsi_15m = rsi(close_15m, 14)
    vol_avg = float(np.mean(vol_15m[-21:-1])) if len(vol_15m) > 21 else float(np.mean(vol_15m))
    vol_curr = float(vol_15m[-1]) if len(vol_15m) > 0 else 0.0
    vol_ratio = round(vol_curr / vol_avg, 2) if vol_avg > 0 else 1.0

    last_green = bool(close_15m[-1] > open_15m[-1]) if len(close_15m) > 0 else False
    last_red = bool(close_15m[-1] < open_15m[-1]) if len(close_15m) > 0 else False

    momentum_score = 0
    if direction == "LONG":
        if 45.0 <= rsi_15m <= 68.0:
            momentum_score += 8
            reasons.append(f"RSI 15M saudável ({rsi_15m})")
        elif rsi_15m > 75.0:
            reasons.append(f"RSI 15M esticado ({rsi_15m})")
        if 45.0 <= rsi_1h <= 70.0:
            momentum_score += 6
        if vol_ratio >= 1.2:
            momentum_score += 6
            reasons.append(f"Volume 15M {vol_ratio}x acima da média")
        elif vol_ratio >= 0.9:
            momentum_score += 3
        if last_green:
            momentum_score += 5
            reasons.append("Candle 15M comprador")
    elif direction == "SHORT":
        if 32.0 <= rsi_15m <= 55.0:
            momentum_score += 8
            reasons.append(f"RSI 15M saudável para queda ({rsi_15m})")
        elif rsi_15m < 25.0:
            reasons.append(f"RSI 15M sobrevendido ({rsi_15m})")
        if 30.0 <= rsi_1h <= 55.0:
            momentum_score += 6
        if vol_ratio >= 1.2:
            momentum_score += 6
            reasons.append(f"Volume 15M {vol_ratio}x acima da média")
        elif vol_ratio >= 0.9:
            momentum_score += 3
        if last_red:
            momentum_score += 5
            reasons.append("Candle 15M vendedor")
    momentum_score = min(25, momentum_score)

    # 3. FLUXO (20 pts): L2 book top 5, spread, funding, OI
    flow_score = 0
    if spread_pct <= 0.02:
        flow_score += 5
    elif spread_pct <= 0.05:
        flow_score += 2

    if direction == "LONG":
        if imbalance_top5_pct >= 10.0:
            flow_score += 8
            reasons.append(f"Book top-5 comprador (+{imbalance_top5_pct:.1f}%)")
        elif imbalance_top5_pct > 0.0:
            flow_score += 4
        if funding_pct <= 0.01:
            flow_score += 7
    elif direction == "SHORT":
        if imbalance_top5_pct <= -10.0:
            flow_score += 8
            reasons.append(f"Book top-5 vendedor ({imbalance_top5_pct:.1f}%)")
        elif imbalance_top5_pct < 0.0:
            flow_score += 4
        if funding_pct >= -0.01:
            flow_score += 7
    flow_score = min(20, flow_score)

    # 4. RISCO (20 pts): ATR 15m, suporte/resistência, stop técnico, alvos, R/R >= 2
    atr_15m = max(atr(high_15m, low_15m, close_15m, 14), price * 0.001)
    recent_low = float(np.min(low_15m[-16:])) if len(low_15m) >= 16 else float(np.min(low_15m))
    recent_high = float(np.max(high_15m[-16:])) if len(high_15m) >= 16 else float(np.max(high_15m))

    entry = price
    stop: Optional[float] = None
    target1: Optional[float] = None
    target2: Optional[float] = None
    rr1: Optional[float] = None
    rr2: Optional[float] = None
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

        # Verifica resistência próxima antes do Alvo 1
        clear_path = recent_high <= target1 or (recent_high - entry) >= (target1 - entry) * 0.9
        if rr1 >= MIN_RR:
            risk_score += 12
        if clear_path:
            risk_score += 5
        if spread_pct <= 0.02:
            risk_score += 3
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

        clear_path = recent_low >= target1 or (entry - recent_low) >= (entry - target1) * 0.9
        if rr1 >= MIN_RR:
            risk_score += 12
        if clear_path:
            risk_score += 5
        if spread_pct <= 0.02:
            risk_score += 3

    risk_score = min(20, risk_score)
    total_score = int(trend_score + momentum_score + flow_score + risk_score)

    rr_ok = (rr1 is not None) and (rr1 >= MIN_RR)
    score_ok = (total_score >= MIN_SCORE) and (direction in ("LONG", "SHORT"))

    if score_ok and rr_ok:
        decision = "ALERTA"
    else:
        decision = "IGNORA"
        if direction not in ("LONG", "SHORT"):
            reasons.append("Sem direção clara (NEUTRO)")
        if total_score < MIN_SCORE:
            reasons.append(f"Score {total_score} abaixo do mínimo ({MIN_SCORE})")
        if not rr_ok:
            reasons.append(f"R/R abaixo de 1:{MIN_RR:.1f}")

    leverage = "1x–2x (Isolada)" if total_score >= 85 else ("1x (Isolada)" if total_score >= 70 else "N/A")

    return {
        "timestamp_utc": now_iso,
        "coin": coin,
        "price": price,
        "direction": direction,
        "decision": decision,
        "score": total_score,
        "breakdown": {
            "trend": trend_score,
            "momentum": momentum_score,
            "flow": flow_score,
            "risk": risk_score,
        },
        "entry": entry if direction in ("LONG", "SHORT") else None,
        "stop": stop,
        "target1": target1,
        "target2": target2,
        "rr1": rr1,
        "rr2": rr2,
        "leverage": leverage,
        "mode": "SOMENTE SINAL — Nenhuma ordem enviada",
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
            "imbalance_l20_pct": round(imbalance_l20_pct, 2),
            "spread_pct": round(spread_pct, 4),
            "funding_pct": round(funding_pct, 6),
            "open_interest": round(open_interest, 2),
            "atr_15m": round(atr_15m, 2),
            "support_15m": round(recent_low, 2),
            "resistance_15m": round(recent_high, 2),
        },
    }


async def send_telegram_if_configured(snap: Dict[str, Any]) -> None:
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        return
    if snap.get("decision") != "ALERTA":
        return

    icon = "🟢" if snap["direction"] == "LONG" else "🔴"
    text = (
        f"══════════════════════════════\n"
        f"GOLD PERP ({snap['coin']}) — SCANNER V2\n"
        f"══════════════════════════════\n"
        f"{icon} {snap['direction']} | Score: {snap['score']}/100\n"
        f"Preço: ${snap['price']:.2f}\n"
        f"Entrada: ${snap['entry']:.2f}\n"
        f"Stop: ${snap['stop']:.2f}\n"
        f"Alvo 1: ${snap['target1']:.2f} (1:{snap['rr1']})\n"
        f"Alvo 2: ${snap['target2']:.2f} (1:{snap['rr2']})\n"
        f"Alavancagem sugerida: {snap['leverage']}\n"
        f"Motivos: {', '.join(snap['reasons'][:4])}\n"
        f"⚠️ SOMENTE SINAL — Nenhuma ordem enviada."
    )
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        async with httpx.AsyncClient() as client:
            await client.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": text}, timeout=10.0)
    except Exception:
        pass


# ---------------- LOOP DE VARREDURA NO RENDER ----------------
async def scanner_loop() -> None:
    init_db()
    active_coin: Optional[str] = None

    while True:
        try:
            async with httpx.AsyncClient() as client:
                if not active_coin:
                    active_coin, _ = await resolve_gold_coin(client)

                # Busca contexto atualizado do ativo
                dex_name = active_coin.split(":", 1)[0] if ":" in active_coin else ""
                meta_payload: Dict[str, Any] = {"type": "metaAndAssetCtxs"}
                if dex_name:
                    meta_payload["dex"] = dex_name

                meta_task = hl_post(client, meta_payload)
                book_task = hl_post(client, {"type": "l2Book", "coin": active_coin})
                c1h_task = fetch_candles(client, active_coin, "1h", lookback_hours=240)
                c15m_task = fetch_candles(client, active_coin, "15m", lookback_hours=48)

                meta_res, book_res, c1h, c15m = await asyncio.gather(
                    meta_task, book_task, c1h_task, c15m_task
                )

                asset_ctx = None
                if isinstance(meta_res, list) and len(meta_res) >= 2:
                    universe = meta_res[0].get("universe", [])
                    ctxs = meta_res[1]
                    for idx, asset in enumerate(universe):
                        name = asset.get("name", "")
                        full_name = f"{dex_name}:{name}" if dex_name and not name.startswith(f"{dex_name}:") else name
                        if name == active_coin or full_name == active_coin or name.upper().endswith("GOLD"):
                            if idx < len(ctxs):
                                asset_ctx = ctxs[idx]
                                break

                snap = evaluate_gold_setup(active_coin, c1h, c15m, book_res, asset_ctx)
                save_log(snap)
                await send_telegram_if_configured(snap)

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


# ---------------- ROTAS API + PAINEL WEB (IPAD / IPHONE) ----------------
@app.get("/api/status")
def api_status() -> JSONResponse:
    return JSONResponse(
        {
            "state": LATEST_STATE,
            "logs": fetch_recent_logs(limit=60, only_alerts=False),
            "alerts": fetch_recent_logs(limit=30, only_alerts=True),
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
  <title>Gold Perp Scanner V2</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #111317; color: #f2f4f8; margin: 0; padding: 16px; }
    .card { background: #1a1e26; border: 1px solid #2b313e; border-radius: 12px; padding: 16px; margin-bottom: 14px; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; }
    .pill { display: inline-block; padding: 4px 10px; border-radius: 999px; font-weight: 700; font-size: 12px; }
    .long { background: #133826; color: #4ade80; }
    .short { background: #3b171d; color: #f87171; }
    .neutro { background: #2c313d; color: #cbd5e1; }
    .warn { background: #3b2f13; color: #fbbf24; font-size: 12px; padding: 8px 12px; border-radius: 8px; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid #262c38; }
    .muted { color: #94a3b8; font-size: 12px; }
  </style>
</head>
<body>
  <div class="card">
    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">
      <div>
        <h2 style="margin:0;">GOLD PERP — SCANNER V2</h2>
        <div id="meta-line" class="muted">Carregando...</div>
      </div>
      <div class="warn">⚠️ SOMENTE SINAL — Nenhuma ordem enviada</div>
    </div>
  </div>

  <div class="card" id="main-signal">Aguardando primeira leitura...</div>

  <div class="card">
    <h3 style="margin-top:0;">Histórico de Sinais & Leituras (Todos os registros)</h3>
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
            <th>Decisão / Motivos</th>
          </tr>
        </thead>
        <tbody id="logs-body"></tbody>
      </table>
    </div>
  </div>

  <script>
    async function refresh() {
      try {
        const res = await fetch('/api/status');
        const data = await res.json();
        const st = data.state;
        const s = st.snapshot;

        document.getElementById('meta-line').textContent =
          `Ativo: ${st.active_coin || '-'} | Status: ${st.status} | Atualizado: ${st.last_update || '-'}` +
          (st.error ? ` | Erro: ${st.error}` : '');

        if (s) {
          const dirClass = s.direction === 'LONG' ? 'long' : (s.direction === 'SHORT' ? 'short' : 'neutro');
          const icon = s.direction === 'LONG' ? '🟢' : (s.direction === 'SHORT' ? '🔴' : '⚪');
          const m = s.metrics || {};
          document.getElementById('main-signal').innerHTML = `
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:12px;">
              <div>
                <span class="pill ${dirClass}">${icon} ${s.direction}</span>
                <strong style="font-size:20px; margin-left:8px;">$${Number(s.price).toFixed(2)}</strong>
              </div>
              <div><strong>Score: ${s.score}/100</strong> (${s.decision})</div>
            </div>
            <div class="grid" style="margin-bottom:12px;">
              <div><div class="muted">Entrada</div><strong>${s.entry ? '$' + Number(s.entry).toFixed(2) : '-'}</strong></div>
              <div><div class="muted">Stop</div><strong>${s.stop ? '$' + Number(s.stop).toFixed(2) : '-'}</strong></div>
              <div><div class="muted">Alvo 1 / Alvo 2</div><strong>${s.target1 ? '$' + Number(s.target1).toFixed(2) + ' / $' + Number(s.target2).toFixed(2) : '-'}</strong></div>
              <div><div class="muted">Risco/Retorno</div><strong>${s.rr1 ? '1:' + s.rr1 + ' / 1:' + s.rr2 : '-'}</strong></div>
              <div><div class="muted">Alavancagem</div><strong>${s.leverage}</strong></div>
            </div>
            <div class="muted" style="margin-bottom:8px;">
              1H: ${m.bias_1h} (${m.struct_1h}, RSI ${m.rsi_1h}) |
              15M: ${m.bias_15m} (${m.struct_15m}, RSI ${m.rsi_15m}, Vol ${m.vol_ratio_15m}x) |
              Book Top5: ${m.imbalance_top5_pct}% | Spread: ${m.spread_pct}% | Funding: ${m.funding_pct}%
            </div>
            <div class="muted">Motivos: ${(s.reasons || []).join(' • ')}</div>
          `;
        }

        const tbody = document.getElementById('logs-body');
        tbody.innerHTML = (data.logs || []).map(r => `
          <tr>
            <td>${r.timestamp_utc.slice(11, 19)}</td>
            <td>${r.direction}</td>
            <td>${r.score}</td>
            <td>$${Number(r.price).toFixed(2)}</td>
            <td>${r.stop ? '$' + Number(r.stop).toFixed(2) : '-'}</td>
            <td>${r.target1 ? '$' + Number(r.target1).toFixed(2) : '-'}</td>
            <td>${r.rr1 ? '1:' + r.rr1 : '-'}</td>
            <td class="muted"><strong>${r.decision}</strong>: ${(r.reasons || []).join('; ')}</td>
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
