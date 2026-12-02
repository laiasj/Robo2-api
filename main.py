import os
import threading
import time
from typing import Any, Dict

from fastapi import FastAPI

from gold_dca_grid_bot import BotConfig, GoldDCAGridEngine

app = FastAPI(
    title="Gold DCA + Grid Bot API",
    version="1.0.0",
    description="API de monitorização e execução em segundo plano para o robô DCA/Grid de xyz:GOLD.",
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


config = _create_bot_config()
engine = GoldDCAGridEngine(config)

_worker_lock = threading.Lock()
_worker_thread: threading.Thread | None = None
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
