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

                # Chamadas sequenciais leves para não estourar rate limit da Hyperliquid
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
                # Aguarda 90s para o rate limit da Hyperliquid liberar
                sleep_for = 90.0
            else:
                active_coin = None
        except Exception as exc:
            active_coin = None
            LATEST_STATE["status"] = "error"
            LATEST_STATE["error"] = str(exc)

        await asyncio.sleep(sleep_for)
