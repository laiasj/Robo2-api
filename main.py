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

    fee_rate_per_side: float = 0.0009
    min_net_profit_per_slice_usd: float = 0.03

    cooldown_seconds: int = 20
    max_cycle_drawdown_usd: float = 4.50
    loop_sleep_seconds: int = 5
    max_history_items: int = 200
    max_price_history: int = 200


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
    slices: List[GridSlice] = field(default_factory=list)
    price_history: List[float] = field(default_factory=list)
    recent_events: List[str] = field(default_factory=list)

    def record_price(self, price: float, max_prices: int = 200) -> None:
        self.price_history.append(price)
        if len(self.price_history) > max_prices:
            del self.price_history[:-max_prices]

    def record_event(self, msg: str, max_items: int = 200) -> None:
        self.recent_events.append(msg)
        if len(self.recent_events) > max_items:
            del self.recent_events[:-max_items]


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

    def fetch_hyperliquid_mid_price(self) -> Optional[float]:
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
            return round((best_bid + best_ask) / 2.0, 4)
        except Exception as exc:
            logger.debug("Falha ao consultar l2Book (%s): %s", self.cfg.symbol, exc)
            return None

    def fetch_simulated_price(self) -> float:
        self._sim_step += 1
        base_price = 3615.0
        wave = math.sin(self._sim_step * 0.12) * 38.0
        ripple = math.cos(self._sim_step * 0.45) * 6.0
        return round(base_price + wave + ripple, 4)

    def _detect_momentum_turning_down(self) -> bool:
        hist = self.state.price_history
        if len(hist) < 6:
            return False
        recent_avg = sum(hist[-3:]) / 3.0
        prev_avg = sum(hist[-6:-3]) / 3.0
        return recent_avg < prev_avg

    def get_market_state(self) -> Dict[str, Any]:
        price: Optional[float] = None
        source = "simulado"

        if self.cfg.use_live_price_feed:
            live_px = self.fetch_hyperliquid_mid_price()
            if live_px is not None:
                price = live_px
                source = "hyperliquid_l2"

        if price is None:
            price = self.fetch_simulated_price()
            source = "simulado"

        self.state.record_price(price, self.cfg.max_price_history)
        turning_down = self._detect_momentum_turning_down()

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
        max_price_history=int(os.getenv("MAX_PRICE_HISTORY", "200")),
    )


app = FastAPI(
    title="Gold DCA + Grid Bot API",
    version="1.0.0",
)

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


@app.get("/")
async def home() -> Dict[str, Any]:
    ensure_engine_started()
    last_price = engine.state.price_history[-1] if engine.state.price_history else None
    return {
        "service": "online",
        "worker_alive": bool(_worker_thread and _worker_thread.is_alive()),
        "uptime_seconds": int(time.time() - _started_at),
        "symbol": config.symbol,
        "dry_run": config.dry_run,
        "last_price": last_price,
        "bankroll_usd": config.bankroll_usd,
        "max_leverage": config.max_leverage,
        "current_notional_usd": round(engine.current_notional, 2),
        "max_notional_usd": round(engine.max_notional_allowed, 2),
        "open_slices": len(engine.state.slices),
        "max_open_slices": config.max_open_slices,
        "total_buys": engine.state.total_buys,
        "total_sells": engine.state.total_sells,
        "realized_fees_usd": round(engine.state.realized_fees_usd, 4),
        "cash_pnl_usd": round(engine.state.cash_pnl_usd, 4),
    }


@app.get("/health")
async def health() -> Dict[str, Any]:
    ensure_engine_started()
    return {
        "ok": True,
        "worker_alive": bool(_worker_thread and _worker_thread.is_alive()),
    }


@app.get("/status")
async def status() -> Dict[str, Any]:
    ensure_engine_started()
    slices_snapshot = [
        {
            "slice_id": s.slice_id,
            "entry_price": s.entry_price,
            "notional_usd": s.notional_usd,
            "peak_pnl_pct": round(s.peak_pnl_pct * 100, 3),
        }
        for s in engine.state.slices
    ]
    return {
        "symbol": config.symbol,
        "dry_run": config.dry_run,
        "last_anchor_price": engine.state.last_anchor_price,
        "open_slices_count": len(slices_snapshot),
        "open_slices": slices_snapshot,
        "total_buys": engine.state.total_buys,
        "total_sells": engine.state.total_sells,
        "realized_fees_usd": round(engine.state.realized_fees_usd, 4),
        "cash_pnl_usd": round(engine.state.cash_pnl_usd, 4),
        "recent_events": engine.state.recent_events[-30:],
    }
