import json
import logging
import math
import os
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from fastapi import FastAPI
from fastapi.responses import HTMLResponse

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
logger = logging.getLogger("GoldDCAGridBot")

HYPERLIQUID_INFO_URL = "https://api.hyperliquid.xyz/info"


@dataclass
class BotConfig:
    symbol: str = "xyz:GOLD"
    dry_run: bool = True
    use_live_price_feed: bool = True
    bankroll_usd: float = 65.0
    max_leverage: float = 4.0
    min_order_notional: float = 10.0
    slice_notional: float = 10.50
    max_open_slices: int = 24

    grid_step_pct: float = 0.004
    take_profit_pct: float = 0.020
    early_exit_min_profit_pct: float = 0.005

    # Indicadores técnicos (sobre o histórico de amostras do robô)
    ema_fast_period: int = 9
    ema_mid_period: int = 21
    bb_period: int = 20
    bb_std_mult: float = 2.0
    atr_period: int = 14

    fee_rate_per_side: float = 0.0009
    min_net_profit_per_slice_usd: float = 0.03

    cooldown_seconds: int = 20
    max_cycle_drawdown_usd: float = 4.50
    loop_sleep_seconds: int = 5
    max_history_items: int = 200
    max_price_history: int = 250


@dataclass
class GridSlice:
    slice_id: int
    entry_price: float
    notional_usd: float
    opened_at: float
    peak_pnl_pct: float = 0.0


@dataclass
class BotState:
    cash_pnl_usd: float = 0.0
    realized_fees_usd: float = 0.0
    total_buys: int = 0
    total_sells: int = 0
    last_entry_ts: float = 0.0
    last_anchor_price: Optional[float] = None
    last_spread_pct: Optional[float] = None
    last_indicators: Dict[str, Optional[float]] = field(
        default_factory=lambda: {
            "ema_fast": None,
            "ema_mid": None,
            "bb_percent_b": None,
            "atr_pct": None,
            "spread_pct": None,
        }
    )
    slices: List[GridSlice] = field(default_factory=list)
    price_history: List[float] = field(default_factory=list)
    recent_events: List[str] = field(default_factory=list)

    def record_price(self, price: float, max_prices: int = 250) -> None:
        self.price_history.append(price)
        if len(self.price_history) > max_prices:
            del self.price_history[:-max_prices]

    def record_event(self, msg: str, max_items: int = 200) -> None:
        self.recent_events.append(msg)
        if len(self.recent_events) > max_items:
            del self.recent_events[:-max_items]


def calc_ema(values: List[float], period: int) -> Optional[float]:
    if not values or period <= 0:
        return None
    if len(values) < period:
        return round(sum(values) / len(values), 4)
    k = 2.0 / (period + 1.0)
    ema = values[0]
    for v in values[1:]:
        ema = v * k + ema * (1.0 - k)
    return round(ema, 4)


def calc_bollinger_percent_b(values: List[float], period: int, std_mult: float) -> Optional[float]:
    if len(values) < period:
        return None
    window = values[-period:]
    mean = sum(window) / period
    variance = sum((x - mean) ** 2 for x in window) / period
    std = math.sqrt(variance)
    if std == 0:
        return 0.5
    upper = mean + std_mult * std
    lower = mean - std_mult * std
    band_width = upper - lower
    if band_width == 0:
        return 0.5
    return round((values[-1] - lower) / band_width, 4)


def calc_atr_pct(values: List[float], period: int) -> Optional[float]:
    if len(values) < 2:
        return None
    diffs = [abs(values[i] - values[i - 1]) for i in range(1, len(values))]
    window = diffs[-period:] if len(diffs) >= period else diffs
    atr = sum(window) / len(window)
    last_px = values[-1]
    if last_px <= 0:
        return None
    return round((atr / last_px) * 100.0, 4)


class GoldDCAGridEngine:
    def __init__(self, config: BotConfig):
        self.cfg = config
        self.state = BotState()
        self._next_slice_id = 1
        self._sim_step = 0

    @property
    def max_notional_allowed(self) -> float:
        return self.cfg.bankroll_usd * self.cfg.max_leverage

    @property
    def current_notional(self) -> float:
        return sum(s.notional_usd for s in self.state.slices)

    def round_trip_fee_usd(self, notional_usd: float) -> float:
        return notional_usd * self.cfg.fee_rate_per_side * 2.0

    def _post_info(self, payload: Dict[str, Any], timeout: float = 6.0) -> Any:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            HYPERLIQUID_INFO_URL,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def fetch_hyperliquid_book_data(self) -> Optional[Dict[str, float]]:
        try:
            book = self._post_info({"type": "l2Book", "coin": self.cfg.symbol})
            if not isinstance(book, dict):
                return None
            levels = book.get("levels")
            if not levels or len(levels) < 2:
                return None
            bids = levels[0]
            asks = levels[1]
            if not bids or not asks:
                return None
            best_bid = float(bids[0]["px"])
            best_ask = float(asks[0]["px"])
            if best_bid <= 0 or best_ask <= 0:
                return None
            mid = (best_bid + best_ask) / 2.0
            spread_pct = ((best_ask - best_bid) / mid) * 100.0
            return {
                "price": round(mid, 4),
                "spread_pct": round(spread_pct, 4),
            }
        except Exception as exc:
            logger.debug("Falha ao consultar l2Book (%s): %s", self.cfg.symbol, exc)
            return None

    def fetch_simulated_price(self) -> float:
        self._sim_step += 1
        base_price = 3615.0
        wave = math.sin(self._sim_step * 0.12) * 38.0
        ripple = math.cos(self._sim_step * 0.45) * 6.0
        return round(base_price + wave + ripple, 4)

    def _update_indicators(self, spread_pct: Optional[float]) -> bool:
        hist = self.state.price_history
        ema_fast = calc_ema(hist, self.cfg.ema_fast_period)
        ema_mid = calc_ema(hist, self.cfg.ema_mid_period)
        bb_pct_b = calc_bollinger_percent_b(hist, self.cfg.bb_period, self.cfg.bb_std_mult)
        atr_pct = calc_atr_pct(hist, self.cfg.atr_period)

        self.state.last_indicators = {
            "ema_fast": ema_fast,
            "ema_mid": ema_mid,
            "bb_percent_b": bb_pct_b,
            "atr_pct": atr_pct,
            "spread_pct": spread_pct,
        }

        if len(hist) < 6:
            return False
        recent_avg = sum(hist[-3:]) / 3.0
        prev_avg = sum(hist[-6:-3]) / 3.0
        ema_bearish = (ema_fast is not None and ema_mid is not None and ema_fast < ema_mid)
        return (recent_avg < prev_avg) and ema_bearish

    def get_market_state(self) -> Dict[str, Any]:
        price: Optional[float] = None
        spread_pct: Optional[float] = None
        source = "simulado"

        if self.cfg.use_live_price_feed:
            live = self.fetch_hyperliquid_book_data()
            if live is not None:
                price = live["price"]
                spread_pct = live["spread_pct"]
                source = "hyperliquid_l2"

        if price is None:
            price = self.fetch_simulated_price()
            spread_pct = None
            source = "simulado"

        self.state.last_spread_pct = spread_pct
        self.state.record_price(price, self.cfg.max_price_history)
        turning_down = self._update_indicators(spread_pct)

        return {
            "price": price,
            "source": source,
            "momentum_turning_down": turning_down,
        }

    def sync_existing_positions(self) -> None:
        if self.cfg.dry_run:
            logger.info(
                "Modo DRY_RUN=True | Banca: $%.2f | Alavancagem máx: %.1fx ($%.2f) | Fatia: $%.2f | Máx fatias: %d",
                self.cfg.bankroll_usd,
                self.cfg.max_leverage,
                self.max_notional_allowed,
                self.cfg.slice_notional,
                self.cfg.max_open_slices,
            )
        else:
            logger.warning("DRY_RUN=False — execução real habilitada.")

    def _can_open_new_slice(self, price: float, now: float) -> bool:
        if self.state.cash_pnl_usd <= -abs(self.cfg.max_cycle_drawdown_usd):
            logger.warning(
                "Trava de perda global atingida (%.2f USD <= -%.2f USD). Novas entradas bloqueadas.",
                self.state.cash_pnl_usd,
                abs(self.cfg.max_cycle_drawdown_usd),
            )
            return False

        if len(self.state.slices) >= self.cfg.max_open_slices:
            return False

        if self.cfg.slice_notional < self.cfg.min_order_notional:
            logger.error(
                "Fatia $%.2f abaixo do mínimo de $%.2f da Hyperliquid.",
                self.cfg.slice_notional,
                self.cfg.min_order_notional,
            )
            return False

        if self.current_notional + self.cfg.slice_notional > self.max_notional_allowed + 1e-9:
            return False

        if (now - self.state.last_entry_ts) < self.cfg.cooldown_seconds:
            return False

        if self.state.last_anchor_price is None:
            return True

        drop_pct = (self.state.last_anchor_price - price) / self.state.last_anchor_price
        return drop_pct >= self.cfg.grid_step_pct

    def _open_slice(self, price: float, now: float, source: str) -> None:
        s = GridSlice(
            slice_id=self._next_slice_id,
            entry_price=price,
            notional_usd=self.cfg.slice_notional,
            opened_at=now,
        )
        self._next_slice_id += 1
        self.state.slices.append(s)
        self.state.total_buys += 1
        self.state.last_entry_ts = now
        self.state.last_anchor_price = price

        mode_tag = "SIM_BUY" if self.cfg.dry_run else "LIVE_BUY"
        msg = (
            f"{mode_tag} #{s.slice_id} ({source}) @ {price:.4f} | "
            f"Fatia: ${s.notional_usd:.2f} | Exposição: ${self.current_notional:.2f}/${self.max_notional_allowed:.2f} | "
            f"Abertas: {len(self.state.slices)}"
        )
        self.state.record_event(msg, self.cfg.max_history_items)
        logger.info(msg)

    def _evaluate_exits(self, price: float, momentum_turning_down: bool, source: str) -> None:
        remaining: List[GridSlice] = []
        for s in self.state.slices:
            gross_pct = (price - s.entry_price) / s.entry_price
            if gross_pct > s.peak_pnl_pct:
                s.peak_pnl_pct = gross_pct

            gross_usd = s.notional_usd * gross_pct
            fee_usd = self.round_trip_fee_usd(s.notional_usd)
            net_usd = gross_usd - fee_usd

            hit_full_tp = gross_pct >= self.cfg.take_profit_pct
            hit_early_exit = (
                gross_pct >= self.cfg.early_exit_min_profit_pct
                and momentum_turning_down
                and net_usd >= self.cfg.min_net_profit_per_slice_usd
            )

            if (hit_full_tp or hit_early_exit) and net_usd >= self.cfg.min_net_profit_per_slice_usd:
                self.state.cash_pnl_usd += net_usd
                self.state.realized_fees_usd += fee_usd
                self.state.total_sells += 1

                if self.state.last_anchor_price is None or price > self.state.last_anchor_price:
                    self.state.last_anchor_price = price

                reason = "TP" if hit_full_tp else "DEFESA_LUCRO"
                mode_tag = "SIM_SELL" if self.cfg.dry_run else "LIVE_SELL"
                msg = (
                    f"{mode_tag} ({reason}) #{s.slice_id} ({source}) @ {price:.4f} | "
                    f"Bruto: {gross_pct * 100:.2f}% (${gross_usd:+.4f}) | "
                    f"Taxa: -${fee_usd:.4f} | Líquido: ${net_usd:+.4f} | "
                    f"PnL Líquido Acum: ${self.state.cash_pnl_usd:+.2f}"
                )
                self.state.record_event(msg, self.cfg.max_history_items)
                logger.info(msg)
            else:
                remaining.append(s)

        self.state.slices = remaining

    def step(self) -> None:
        now = time.time()
        market = self.get_market_state()
        price = market["price"]
        source = market["source"]
        turning_down = bool(market["momentum_turning_down"])

        if self.state.last_anchor_price is None:
            self.state.last_anchor_price = price

        self._evaluate_exits(price=price, momentum_turning_down=turning_down, source=source)

        if self._can_open_new_slice(price=price, now=now):
            self._open_slice(price=price, now=now, source=source)

    def run(self, max_iterations: Optional[int] = None) -> None:
        self.sync_existing_positions()
        iters = 0
        try:
            while True:
                self.step()
                iters += 1
                if max_iterations is not None and iters >= max_iterations:
                    break
                time.sleep(self.cfg.loop_sleep_seconds)
        except KeyboardInterrupt:
            logger.info("Execução interrompida manualmente.")
        finally:
            logger.info(
                "Resumo | Compras: %d | Vendas/Ciclos fechados: %d | Fatias abertas: %d | "
                "Taxas pagas: -$%.4f | PnL Líquido: $%.2f",
                self.state.total_buys,
                self.state.total_sells,
                len(self.state.slices),
                self.state.realized_fees_usd,
                self.state.cash_pnl_usd,
            )


def _create_bot_config() -> BotConfig:
    fast_test = os.getenv("FAST_TEST") == "1"
    use_live_feed = os.getenv("USE_LIVE_FEED", "1") == "1"
    return BotConfig(
        symbol=os.getenv("BOT_SYMBOL", "xyz:GOLD"),
        dry_run=os.getenv("DRY_RUN", "true").strip().lower() in ("1", "true", "yes", "on"),
        use_live_price_feed=use_live_feed,
        bankroll_usd=float(os.getenv("BANKROLL_USD", "65.0")),
        max_leverage=float(os.getenv("MAX_LEVERAGE", "4.0")),
        min_order_notional=float(os.getenv("MIN_ORDER_NOTIONAL", "10.0")),
        slice_notional=float(os.getenv("SLICE_NOTIONAL", "10.50")),
        max_open_slices=int(os.getenv("MAX_OPEN_SLICES", "24")),
        grid_step_pct=float(os.getenv("GRID_STEP_PCT", "0.004")),
        take_profit_pct=float(os.getenv("TAKE_PROFIT_PCT", "0.020")),
        early_exit_min_profit_pct=float(os.getenv("EARLY_EXIT_MIN_PROFIT_PCT", "0.005")),
        fee_rate_per_side=float(os.getenv("FEE_RATE_PER_SIDE", "0.0009")),
        min_net_profit_per_slice_usd=float(os.getenv("MIN_NET_PROFIT_USD", "0.03")),
        cooldown_seconds=5 if fast_test else int(os.getenv("COOLDOWN_SECONDS", "20")),
        max_cycle_drawdown_usd=float(os.getenv("MAX_CYCLE_DRAWDOWN_USD", "4.50")),
        loop_sleep_seconds=1 if fast_test else int(os.getenv("LOOP_SLEEP_SECONDS", "5")),
        max_history_items=int(os.getenv("MAX_HISTORY_ITEMS", "200")),
        max_price_history=int(os.getenv("MAX_PRICE_HISTORY", "250")),
    )


app = FastAPI(title="Gold DCA + Grid Bot", version="1.2.0")

config = _create_bot_config()
engine = GoldDCAGridEngine(config)

_worker_lock = threading.Lock()
_worker_thread: Optional[threading.Thread] = None
_started_at: float = time.time()


def _background_loop() -> None:
    max_iters_env = os.getenv("MAX_ITERATIONS")
    max_iters = int(max_iters_env) if (max_iters_env and max_iters_env.isdigit()) else None
    engine.run(max_iterations=max_iters)


def ensure_engine_started() -> None:
    global _worker_thread
    with _worker_lock:
        if _worker_thread is None or not _worker_thread.is_alive():
            _worker_thread = threading.Thread(
                target=_background_loop,
                name="GoldDCAGridWorker",
                daemon=True,
            )
            _worker_thread.start()


@app.on_event("startup")
async def on_startup() -> None:
    ensure_engine_started()


@app.get("/health")
async def health() -> Dict[str, Any]:
    ensure_engine_started()
    return {"ok": True, "worker_alive": bool(_worker_thread and _worker_thread.is_alive())}


@app.get("/status")
@app.get("/api/status")
async def status() -> Dict[str, Any]:
    ensure_engine_started()
    last_price = engine.state.price_history[-1] if engine.state.price_history else None
    slices_snapshot = []
    unrealized_net_usd = 0.0

    for s in engine.state.slices:
        gross_pct = ((last_price - s.entry_price) / s.entry_price) if last_price else 0.0
        gross_usd = s.notional_usd * gross_pct
        fee_usd = engine.round_trip_fee_usd(s.notional_usd)
        net_usd = gross_usd - fee_usd
        unrealized_net_usd += net_usd
        slices_snapshot.append(
            {
                "slice_id": s.slice_id,
                "entry_price": s.entry_price,
                "notional_usd": s.notional_usd,
                "gross_pct": round(gross_pct * 100, 3),
                "net_usd": round(net_usd, 4),
            }
        )

    return {
        "service": "online",
        "worker_alive": bool(_worker_thread and _worker_thread.is_alive()),
        "uptime_seconds": int(time.time() - _started_at),
        "symbol": config.symbol,
        "dry_run": config.dry_run,
        "last_price": last_price,
        "last_anchor_price": engine.state.last_anchor_price,
        "indicators": engine.state.last_indicators,
        "bankroll_usd": config.bankroll_usd,
        "max_leverage": config.max_leverage,
        "current_notional_usd": round(engine.current_notional, 2),
        "max_notional_usd": round(engine.max_notional_allowed, 2),
        "open_slices_count": len(slices_snapshot),
        "max_open_slices": config.max_open_slices,
        "open_slices": slices_snapshot,
        "total_buys": engine.state.total_buys,
        "total_sells": engine.state.total_sells,
        "realized_fees_usd": round(engine.state.realized_fees_usd, 4),
        "cash_pnl_usd": round(engine.state.cash_pnl_usd, 4),
        "unrealized_net_usd": round(unrealized_net_usd, 4),
        "recent_events": list(reversed(engine.state.recent_events[-30:])),
    }


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Painel Robô Ouro — xyz:GOLD DCA/Grid</title>
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0b0f17;
      color: #e5e7eb;
      padding: 20px;
    }
    .container { max-width: 1120px; margin: 0 auto; }
    .header {
      display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
      gap: 12px; margin-bottom: 20px; padding-bottom: 14px; border-bottom: 1px solid #1f2937;
    }
    .title { font-size: 1.35rem; font-weight: 700; color: #f9fafb; }
    .badge {
      padding: 5px 12px; border-radius: 999px; font-size: 0.8rem; font-weight: 600;
      background: #064e3b; color: #6ee7b7; border: 1px solid #059669;
    }
    .badge.test { background: #1e3a8a; color: #93c5fd; border-color: #3b82f6; }
    .grid {
      display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
      gap: 14px; margin-bottom: 18px;
    }
    .card {
      background: #111827; border: 1px solid #1f2937; border-radius: 12px; padding: 15px;
    }
    .label { font-size: 0.78rem; color: #9ca3af; margin-bottom: 6px; }
    .value { font-size: 1.35rem; font-weight: 700; color: #f9fafb; }
    .sub { font-size: 0.76rem; color: #6b7280; margin-top: 4px; }
    .pos { color: #34d399; }
    .neg { color: #f87171; }
    .section {
      background: #111827; border: 1px solid #1f2937; border-radius: 12px;
      padding: 16px; margin-bottom: 18px;
    }
    .section h2 { font-size: 1rem; margin-bottom: 12px; color: #d1d5db; }
    table { width: 100%; border-collapse: collapse; font-size: 0.88rem; }
    th, td { text-align: left; padding: 9px 10px; border-bottom: 1px solid #1f2937; }
    th { color: #9ca3af; font-weight: 600; }
    .logs {
      font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
      font-size: 0.8rem; background: #090d14; border-radius: 8px; padding: 12px;
      max-height: 260px; overflow-y: auto; line-height: 1.55;
    }
    .log-line { padding: 3px 0; border-bottom: 1px solid #111827; }
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <div>
        <div class="title">Painel Robô Ouro — <span id="sym">xyz:GOLD</span> (DCA + Grid)</div>
        <div class="sub">Atualização automática a cada 5s • Banca $<span id="bankroll">65.00</span> • Máx <span id="lev">4.0</span>x</div>
      </div>
      <div>
        <span id="mode-badge" class="badge test">MODO TESTE (DRY_RUN)</span>
      </div>
    </div>

    <div class="grid">
      <div class="card">
        <div class="label">Preço Atual (Hyperliquid)</div>
        <div class="value" id="price">—</div>
        <div class="sub">Âncora grid: <span id="anchor">—</span></div>
      </div>
      <div class="card">
        <div class="label">PnL Líquido Realizado</div>
        <div class="value" id="pnl">$0.00</div>
        <div class="sub">Taxas descontadas: <span id="fees">$0.0000</span></div>
      </div>
      <div class="card">
        <div class="label">Exposição / Fatias Abertas</div>
        <div class="value" id="slices">0 / 24</div>
        <div class="sub">Alocado: <span id="notional">$0.00 / $260.00</span></div>
      </div>
      <div class="card">
        <div class="label">Ciclos Executados</div>
        <div class="value" id="cycles">0C / 0V</div>
        <div class="sub">PnL aberto líquido: <span id="unrealized">$0.00</span></div>
      </div>
    </div>

    <div class="grid">
      <div class="card">
        <div class="label">EMA Rápida (9) / Média (21)</div>
        <div class="value" id="emas">—</div>
        <div class="sub">Leitura de tendência curta</div>
      </div>
      <div class="card">
        <div class="label">Bollinger %B (20, 2.0)</div>
        <div class="value" id="bbb">—</div>
        <div class="sub">Posição nas bandas (0=inf, 1=sup)</div>
      </div>
      <div class="card">
        <div class="label">ATR % (14)</div>
        <div class="value" id="atr">—</div>
        <div class="sub">Volatilidade média recente</div>
      </div>
      <div class="card">
        <div class="label">Spread Livro L2</div>
        <div class="value" id="spread">—</div>
        <div class="sub">Diferença bid/ask na Hyperliquid</div>
      </div>
    </div>

    <div class="section">
      <h2>Fatias Abertas no Grid</h2>
      <table>
        <thead>
          <tr>
            <th># Fatia</th>
            <th>Preço Entrada</th>
            <th>Tamanho</th>
            <th>Variação Bruta</th>
            <th>Resultado Líquido (c/ taxa)</th>
          </tr>
        </thead>
        <tbody id="slices-body">
          <tr><td colspan="5" style="color:#6b7280;">Nenhuma fatia aberta no momento.</td></tr>
        </tbody>
      </table>
    </div>

    <div class="section">
      <h2>Histórico Recente de Execuções</h2>
      <div class="logs" id="logs">Carregando eventos...</div>
    </div>
  </div>

  <script>
    async function refreshDashboard() {
      try {
        const res = await fetch('/api/status');
        const d = await res.json();

        document.getElementById('sym').textContent = d.symbol;
        document.getElementById('bankroll').textContent = Number(d.bankroll_usd).toFixed(2);
        document.getElementById('lev').textContent = Number(d.max_leverage).toFixed(1);

        const badge = document.getElementById('mode-badge');
        if (d.dry_run) {
          badge.textContent = 'MODO TESTE (DRY_RUN)';
          badge.className = 'badge test';
        } else {
          badge.textContent = 'AO VIVO (REAL)';
          badge.className = 'badge';
        }

        document.getElementById('price').textContent = d.last_price ? '$' + Number(d.last_price).toFixed(2) : '—';
        document.getElementById('anchor').textContent = d.last_anchor_price ? '$' + Number(d.last_anchor_price).toFixed(2) : '—';

        const ind = d.indicators || {};
        const emaF = ind.ema_fast != null ? Number(ind.ema_fast).toFixed(2) : '—';
        const emaM = ind.ema_mid != null ? Number(ind.ema_mid).toFixed(2) : '—';
        document.getElementById('emas').textContent = `${emaF} / ${emaM}`;
        document.getElementById('bbb').textContent = ind.bb_percent_b != null ? Number(ind.bb_percent_b).toFixed(2) : '—';
        document.getElementById('atr').textContent = ind.atr_pct != null ? Number(ind.atr_pct).toFixed(4) + '%' : '—';
        document.getElementById('spread').textContent = ind.spread_pct != null ? Number(ind.spread_pct).toFixed(4) + '%' : '—';

        const pnlEl = document.getElementById('pnl');
        const pnlVal = Number(d.cash_pnl_usd);
        pnlEl.textContent = (pnlVal >= 0 ? '+$' : '-$') + Math.abs(pnlVal).toFixed(2);
        pnlEl.className = 'value ' + (pnlVal >= 0 ? 'pos' : 'neg');

        document.getElementById('fees').textContent = '-$' + Number(d.realized_fees_usd).toFixed(4);
        document.getElementById('slices').textContent = `${d.open_slices_count} / ${d.max_open_slices}`;
        document.getElementById('notional').textContent = `$${Number(d.current_notional_usd).toFixed(2)} / $${Number(d.max_notional_usd).toFixed(2)}`;
        document.getElementById('cycles').textContent = `${d.total_buys}C / ${d.total_sells}V`;

        const unEl = document.getElementById('unrealized');
        const unVal = Number(d.unrealized_net_usd);
        unEl.textContent = (unVal >= 0 ? '+$' : '-$') + Math.abs(unVal).toFixed(2);
        unEl.className = unVal >= 0 ? 'pos' : 'neg';

        const tbody = document.getElementById('slices-body');
        if (!d.open_slices || d.open_slices.length === 0) {
          tbody.innerHTML = '<tr><td colspan="5" style="color:#6b7280;">Nenhuma fatia aberta no momento.</td></tr>';
        } else {
          tbody.innerHTML = d.open_slices.map(s => {
            const cls = s.net_usd >= 0 ? 'pos' : 'neg';
            return `<tr>
              <td>#${s.slice_id}</td>
              <td>$${Number(s.entry_price).toFixed(2)}</td>
              <td>$${Number(s.notional_usd).toFixed(2)}</td>
              <td class="${cls}">${s.gross_pct >= 0 ? '+' : ''}${Number(s.gross_pct).toFixed(2)}%</td>
              <td class="${cls}">${s.net_usd >= 0 ? '+$' : '-$'}${Math.abs(s.net_usd).toFixed(4)}</td>
            </tr>`;
          }).join('');
        }

        const logsEl = document.getElementById('logs');
        if (!d.recent_events || d.recent_events.length === 0) {
          logsEl.innerHTML = '<div class="log-line">Aguardando primeira movimentação do grid...</div>';
        } else {
          logsEl.innerHTML = d.recent_events.map(e => `<div class="log-line">${e}</div>`).join('');
        }
      } catch (err) {
        console.error('Erro ao atualizar painel:', err);
      }
    }

    refreshDashboard();
    setInterval(refreshDashboard, 5000);
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard() -> HTMLResponse:
    ensure_engine_started()
    return HTMLResponse(content=DASHBOARD_HTML)
