import json
import os
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import requests
from web3 import Web3

# ==============================================================================
# CONFIGURACOES E VARIAVEIS DE AMBIENTE (BASE MAINNET - BEEFY)
# ==============================================================================
RPC_URL = os.getenv("RPC_URL", "https://mainnet.base.org").strip()
BEEFY_VAULTS_URL = os.getenv("BEEFY_VAULTS_URL", "https://api.beefy.finance/vaults").strip()
BEEFY_APYS_URL = os.getenv("BEEFY_APYS_URL", "https://api.beefy.finance/apy").strip()
COINGECKO_ETH_URL = os.getenv(
    "COINGECKO_ETH_URL",
    "https://api.coingecko.com/api/v3/simple/price?ids=ethereum&vs_currencies=usd",
).strip()

PRIVATE_KEY = os.getenv("PRIVATE_KEY", "").strip()
PAY_TO_ADDRESS = os.getenv("PAY_TO_ADDRESS", "").strip()

MODO_REAL = os.getenv("MODO_REAL", "false").strip().lower() == "true"
CONFIRMAR_REAL = os.getenv("CONFIRMAR_REAL", "false").strip().lower() == "true"
EXECUCAO_REAL_ATIVA = MODO_REAL and CONFIRMAR_REAL

RESERVA_MINIMA_ETH_USD = Decimal(os.getenv("RESERVA_MINIMA_ETH_USD", "2.00"))
MARGEM_MINIMA_LUCRO_USD = Decimal(os.getenv("MARGEM_MINIMA_LUCRO_USD", "0.15"))
DESCONTO_SLIPPAGE_REAL = Decimal(os.getenv("DESCONTO_SLIPPAGE_REAL", "0.50"))
MAX_CUSTO_OPERACAO_USD = Decimal(os.getenv("MAX_CUSTO_OPERACAO_USD", "0.25"))
LIMITE_PERDA_DIARIA_USD = Decimal(os.getenv("LIMITE_PERDA_DIARIA_USD", "0.50"))

GORJETA_GWEI = Decimal(os.getenv("GORJETA_GWEI", "0.002"))
GORJETA_MAX_GWEI = Decimal(os.getenv("GORJETA_MAX_GWEI", "0.01"))

# Detector / triagem rapida de recompensa antes de rodar harvest().call() e estimate_gas()
MIN_RECOMPENSA_BRUTA_USD = Decimal(os.getenv("MIN_RECOMPENSA_BRUTA_USD", "0.35"))
MAX_RECOMPENSA_TETO_USD = Decimal(os.getenv("MAX_RECOMPENSA_TETO_USD", "500.00"))

# Regra numerica de bloqueio por falta de lucro real comprovado na carteira
MAX_FALHAS_SEM_LUCRO_COFRE = int(os.getenv("MAX_FALHAS_SEM_LUCRO_COFRE", "2"))
BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS = int(os.getenv("BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS", "180"))
BLOQUEAR_COFRE_SEM_LUCRO_O_DIA_TODO = (
    os.getenv("BLOQUEAR_COFRE_SEM_LUCRO_O_DIA_TODO", "false").strip().lower() == "true"
)

INTERVALO_CICLO_SEGUNDOS = int(os.getenv("INTERVALO_CICLO_SEGUNDOS", "45"))
MAX_REVERTS_SEGUIDOS = int(os.getenv("MAX_REVERTS_SEGUIDOS", "4"))
PORT = int(os.getenv("PORT", "10000"))

ARQUIVO_QUARENTENA = os.getenv("ARQUIVO_QUARENTENA", "quarentena_cofres.json").strip()

WETH_BASE = Web3.to_checksum_address("0x4200000000000000000000000000000000000006")

STRATEGY_ABI = [
    {
        "inputs": [],
        "name": "callReward",
        "outputs": [{"internalType": "uint256", "name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [],
        "name": "paused",
        "outputs": [{"internalType": "bool", "name": "", "type": "bool"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [],
        "name": "harvest",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function",
    },
]

ERC20_ABI = [
    {
        "inputs": [{"internalType": "address", "name": "account", "type": "address"}],
        "name": "balanceOf",
        "outputs": [{"internalType": "uint256", "name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    }
]


def hoje_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def agora_ts() -> float:
    return time.time()


def log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"{ts} [BASE-BOT] {msg}", flush=True)


# ==============================================================================
# PERSISTENCIA EM DISCO (QUARENTENA NUMERICA + FALHAS SEM LUCRO COMPROVADO)
# ==============================================================================
estado_lock = threading.Lock()
estado_runtime = {
    "dia_utc": hoje_utc(),
    "perda_liquida_dia_usd": Decimal("0.00"),
    "lucro_liquido_dia_usd": Decimal("0.00"),
    "reverts_seguidos": 0,
    "circuit_breaker_ativo": False,
    "ultimo_ciclo": None,
    "ultimo_status": "INICIANDO",
}


def carregar_quarentena() -> dict:
    padrao = {
        "dia_utc": hoje_utc(),
        "falhas_sem_lucro": {},
        "bloqueados": {},
    }
    if not os.path.exists(ARQUIVO_QUARENTENA):
        return padrao
    try:
        with open(ARQUIVO_QUARENTENA, "r", encoding="utf-8") as f:
            dados = json.load(f)
        if not isinstance(dados, dict):
            return padrao
        if dados.get("dia_utc") != hoje_utc():
            return padrao
        dados.setdefault("falhas_sem_lucro", {})
        dados.setdefault("bloqueados", {})
        return dados
    except Exception as exc:
        log(f"Aviso ao ler {ARQUIVO_QUARENTENA}: {exc}")
        return padrao


def salvar_quarentena(dados: dict) -> None:
    dados["dia_utc"] = hoje_utc()
    tmp_path = f"{ARQUIVO_QUARENTENA}.tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(dados, f, indent=2)
    os.replace(tmp_path, ARQUIVO_QUARENTENA)


def cofre_esta_bloqueado(cofre_id: str) -> tuple[bool, str]:
    with estado_lock:
        dados = carregar_quarentena()
        bloqueados = dados.get("bloqueados", {})
        info = bloqueados.get(cofre_id)
        if not info:
            return False, ""

        if info.get("dia_todo"):
            return True, "BLOQUEADO_DIA_TODO_SEM_LUCRO"

        expira_em = float(info.get("expira_em", 0.0))
        restante = expira_em - agora_ts()
        if restante > 0:
            mins = int(restante // 60) + 1
            return True, f"QUARENTENA_NUMERICA ({mins} min restantes)"

        del bloqueados[cofre_id]
        dados.get("falhas_sem_lucro", {}).pop(cofre_id, None)
        salvar_quarentena(dados)
        return False, ""


def registrar_sem_lucro_comprovado(cofre_id: str) -> str:
    with estado_lock:
        dados = carregar_quarentena()
        falhas_map = dados.setdefault("falhas_sem_lucro", {})
        bloqueados = dados.setdefault("bloqueados", {})

        falhas_atuais = int(falhas_map.get(cofre_id, 0)) + 1
        falhas_map[cofre_id] = falhas_atuais

        limite = max(1, MAX_FALHAS_SEM_LUCRO_COFRE)
        if falhas_atuais >= limite:
            if BLOQUEAR_COFRE_SEM_LUCRO_O_DIA_TODO:
                bloqueados[cofre_id] = {
                    "dia_todo": True,
                    "falhas": falhas_atuais,
                    "registrado_em": agora_ts(),
                }
                salvar_quarentena(dados)
                return f"BLOQUEADO_DIA_TODO apos {falhas_atuais} falhas sem lucro"

            duracao_seg = max(1, BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS) * 60
            bloqueados[cofre_id] = {
                "dia_todo": False,
                "falhas": falhas_atuais,
                "expira_em": agora_ts() + duracao_seg,
                "registrado_em": agora_ts(),
            }
            salvar_quarentena(dados)
            return (
                f"BLOQUEADO por {BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS} min "
                f"apos {falhas_atuais}/{limite} falhas sem lucro"
            )

        salvar_quarentena(dados)
        return f"FALHA_SEM_LUCRO {falhas_atuais}/{limite} (aguardando limite para bloquear)"


def resetar_falhas_cofre(cofre_id: str) -> None:
    with estado_lock:
        dados = carregar_quarentena()
        mudou = False
        if cofre_id in dados.get("falhas_sem_lucro", {}):
            del dados["falhas_sem_lucro"][cofre_id]
            mudou = True
        if cofre_id in dados.get("bloqueados", {}):
            del dados["bloqueados"][cofre_id]
            mudou = True
        if mudou:
            salvar_quarentena(dados)


def atualizar_metricas_diarias(delta_liquido_usd: Decimal, revert: bool = False) -> None:
    with estado_lock:
        if estado_runtime["dia_utc"] != hoje_utc():
            estado_runtime["dia_utc"] = hoje_utc()
            estado_runtime["perda_liquida_dia_usd"] = Decimal("0.00")
            estado_runtime["lucro_liquido_dia_usd"] = Decimal("0.00")
            estado_runtime["reverts_seguidos"] = 0
            estado_runtime["circuit_breaker_ativo"] = False

        if delta_liquido_usd >= 0:
            estado_runtime["lucro_liquido_dia_usd"] += delta_liquido_usd
            estado_runtime["reverts_seguidos"] = 0
        else:
            perda = abs(delta_liquido_usd)
            estado_runtime["perda_liquida_dia_usd"] += perda

        if revert:
            estado_runtime["reverts_seguidos"] += 1
        elif delta_liquido_usd >= 0:
            estado_runtime["reverts_seguidos"] = 0

        if (
            estado_runtime["perda_liquida_dia_usd"] >= LIMITE_PERDA_DIARIA_USD
            or estado_runtime["reverts_seguidos"] >= MAX_REVERTS_SEGUIDOS
        ):
            estado_runtime["circuit_breaker_ativo"] = True


# ==============================================================================
# CONSULTAS DE MERCADO E ON-CHAIN (BASE)
# ==============================================================================
def obter_preco_eth_usd() -> Decimal:
    try:
        resp = requests.get(COINGECKO_ETH_URL, timeout=10)
        resp.raise_for_status()
        preco = resp.json().get("ethereum", {}).get("usd")
        if preco and Decimal(str(preco)) > 0:
            return Decimal(str(preco))
    except Exception as exc:
        log(f"Aviso preco ETH: {exc}")
    return Decimal("3000.00")


def buscar_cofres_base() -> list[dict]:
    resp = requests.get(BEEFY_VAULTS_URL, timeout=15)
    resp.raise_for_status()
    dados = resp.json()
    cofres = []
    for item in dados:
        if item.get("chain") != "base":
            continue
        if item.get("status") != "active":
            continue
        strategy_addr = item.get("strategy")
        vault_addr = item.get("earnedTokenAddress") or item.get("oracleId")
        if not strategy_addr:
            continue
        try:
            strategy_cs = Web3.to_checksum_address(strategy_addr)
        except Exception:
            continue
        cofres.append(
            {
                "id": item.get("id") or strategy_cs,
                "symbol": item.get("symbol") or item.get("id") or "COFRE",
                "strategy": strategy_cs,
                "vault": vault_addr,
            }
        )
    return cofres


def detector_tem_recompensa(
    w3: Web3, strategy_contract, eth_price_usd: Decimal
) -> tuple[bool, Decimal, str]:
    """
    Detector/triagem rapida antes de rodar harvest().call() e estimate_gas().
    """
    try:
        is_paused = strategy_contract.functions.paused().call()
        if is_paused:
            return False, Decimal("0"), "ESTRATEGIA_PAUSADA"
    except Exception:
        pass

    try:
        reward_wei = strategy_contract.functions.callReward().call()
    except Exception as exc:
        return False, Decimal("0"), f"SEM_CALL_REWARD ({exc})"

    if not reward_wei or int(reward_wei) <= 0:
        return False, Decimal("0"), "SEM_RECOMPENSA"

    reward_eth = Decimal(str(reward_wei)) / Decimal("1000000000000000000")
    reward_usd_bruto = reward_eth * eth_price_usd

    if reward_usd_bruto < MIN_RECOMPENSA_BRUTA_USD:
        return False, reward_usd_bruto, f"RECOMPENSA_BAIXA (${reward_usd_bruto:.4f})"

    if reward_usd_bruto > MAX_RECOMPENSA_TETO_USD:
        return False, reward_usd_bruto, f"RECOMPENSA_ACIMA_TETO (${reward_usd_bruto:.2f})"

    return True, reward_usd_bruto, "RECOMPENSA_DETECTADA"


def saldo_carteira_eth_weth_usd(w3: Web3, wallet: str, eth_price_usd: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    eth_wei = w3.eth.get_balance(wallet)
    eth_bal = Decimal(str(eth_wei)) / Decimal("1000000000000000000")

    weth_contract = w3.eth.contract(address=WETH_BASE, abi=ERC20_ABI)
    try:
        weth_wei = weth_contract.functions.balanceOf(wallet).call()
        weth_bal = Decimal(str(weth_wei)) / Decimal("1000000000000000000")
    except Exception:
        weth_bal = Decimal("0")

    total_usd = (eth_bal + weth_bal) * eth_price_usd
    return eth_bal, weth_bal, total_usd


def calcular_gorjeta_wei(w3: Web3) -> int:
    gorjeta_efetiva = min(GORJETA_GWEI, GORJETA_MAX_GWEI)
    if gorjeta_efetiva <= 0:
        gorjeta_efetiva = Decimal("0.001")
    return int(gorjeta_efetiva * Decimal("1000000000"))


# ==============================================================================
# CICLO PRINCIPAL DE AVALIACAO E EXECUCAO
# ==============================================================================
def rodar_ciclo(w3: Web3, conta) -> None:
    if estado_runtime["circuit_breaker_ativo"]:
        estado_runtime["ultimo_status"] = "CIRCUIT_BREAKER_ATIVO"
        log("Circuit breaker ativo no dia. Aguardando proximo dia ou ajuste.")
        return

    eth_price_usd = obter_preco_eth_usd()
    cofres = buscar_cofres_base()
    log(f"Cofres ativos na Base carregados: {len(cofres)} | ETH=${eth_price_usd:.2f}")

    for cofre in cofres:
        cofre_id = cofre["id"]
        simbolo = cofre["symbol"]
        strategy_addr = cofre["strategy"]

        bloqueado, _ = cofre_esta_bloqueado(cofre_id)
        if bloqueado:
            continue

        strategy_contract = w3.eth.contract(address=strategy_addr, abi=STRATEGY_ABI)

        tem_rec, reward_bruto_usd, motivo_det = detector_tem_recompensa(
            w3, strategy_contract, eth_price_usd
        )
        if not tem_rec:
            continue

        reward_ajustado_usd = reward_bruto_usd * DESCONTO_SLIPPAGE_REAL

        try:
            if conta:
                strategy_contract.functions.harvest().call({"from": conta.address})
                gas_est = strategy_contract.functions.harvest().estimate_gas(
                    {"from": conta.address}
                )
            else:
                strategy_contract.functions.harvest().call()
                gas_est = 350_000
        except Exception as exc:
            log(f"{simbolo}: HARVEST_NAO_SIMULA ({exc})")
            continue

        base_fee_wei = w3.eth.gas_price
        prioridade_wei = calcular_gorjeta_wei(w3)
        preco_gas_total_wei = base_fee_wei + prioridade_wei
        custo_gas_eth = (Decimal(str(gas_est)) * Decimal(str(preco_gas_total_wei))) / Decimal(
            "1000000000000000000"
        )
        custo_gas_usd = custo_gas_eth * eth_price_usd

        if custo_gas_usd > MAX_CUSTO_OPERACAO_USD:
            log(f"{simbolo}: CUSTO_GAS_ALTO (${custo_gas_usd:.4f})")
            continue

        lucro_liquido_estimado_usd = reward_ajustado_usd - custo_gas_usd
        if lucro_liquido_estimado_usd < MARGEM_MINIMA_LUCRO_USD:
            log(
                f"{simbolo}: CALCULO_PERDENDO_OU_SEM_MARGEM "
                f"liq=${lucro_liquido_estimado_usd:.4f} < min=${MARGEM_MINIMA_LUCRO_USD:.2f}"
            )
            continue

        log(
            f"{simbolo}: APROVADO | {motivo_det} | bruto=${reward_bruto_usd:.4f} | "
            f"liq_est=${lucro_liquido_estimado_usd:.4f} | gas_est=${custo_gas_usd:.4f}"
        )

        if not EXECUCAO_REAL_ATIVA or not conta:
            log(f"{simbolo}: DRY-RUN -> transacao real nao enviada.")
            continue

        eth_antes, weth_antes, total_antes_usd = saldo_carteira_eth_weth_usd(
            w3, conta.address, eth_price_usd
        )
        if total_antes_usd <= RESERVA_MINIMA_ETH_USD + custo_gas_usd:
            log(
                f"{simbolo}: BLOQUEADO_RESERVA_MINIMA "
                f"saldo=${total_antes_usd:.4f} <= reserva=${RESERVA_MINIMA_ETH_USD:.2f}"
            )
            continue

        try:
            nonce = w3.eth.get_transaction_count(conta.address, "pending")
            latest_block = w3.eth.get_block("latest")
            base_fee = Decimal(str(latest_block.get("baseFeePerGas", w3.eth.gas_price)))
            max_priority = prioridade_wei
            max_fee = int(base_fee * Decimal("1.2")) + max_priority

            tx = strategy_contract.functions.harvest().build_transaction(
                {
                    "from": conta.address,
                    "nonce": nonce,
                    "gas": int(Decimal(str(gas_est)) * Decimal("1.25")),
                    "maxFeePerGas": max_fee,
                    "maxPriorityFeePerGas": max_priority,
                    "chainId": w3.eth.chain_id,
                }
            )
            signed = conta.sign_transaction(tx)
            tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
            log(f"{simbolo}: TX ENVIADA -> {tx_hash.hex()}")
            receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=90)

            status_ok = receipt.get("status") == 1
            gas_usado = Decimal(str(receipt.get("gasUsed", gas_est)))
            eff_gas_price = Decimal(str(receipt.get("effectiveGasPrice", max_fee)))
            gas_real_eth = (gas_usado * eff_gas_price) / Decimal("1000000000000000000")
            gas_real_usd = gas_real_eth * eth_price_usd

            eth_depois, weth_depois, total_depois_usd = saldo_carteira_eth_weth_usd(
                w3, conta.address, eth_price_usd
            )
            delta_bruto_carteira_usd = ((eth_depois - eth_antes) + (weth_depois - weth_antes)) * eth_price_usd
            lucro_real_liquido_usd = total_depois_usd - total_antes_usd

            if not status_ok:
                atualizar_metricas_diarias(-gas_real_usd, revert=True)
                status_bloq = registrar_sem_lucro_comprovado(cofre_id)
                log(f"{simbolo}: TX REVERTIDA | gas=${gas_real_usd:.4f} | {status_bloq}")
                continue

            if lucro_real_liquido_usd > Decimal("0.00"):
                resetar_falhas_cofre(cofre_id)
                atualizar_metricas_diarias(lucro_real_liquido_usd, revert=False)
                log(
                    f"{simbolo}: LUCRO COMPROVADO +${lucro_real_liquido_usd:.4f} "
                    f"(delta_bruto=${delta_bruto_carteira_usd:.4f}, gas=${gas_real_usd:.4f})"
                )
            else:
                atualizar_metricas_diarias(lucro_real_liquido_usd, revert=False)
                status_bloq = registrar_sem_lucro_comprovado(cofre_id)
                log(
                    f"{simbolo}: SEM LUCRO COMPROVADO liq=${lucro_real_liquido_usd:.4f} "
                    f"(gas=${gas_real_usd:.4f}) | {status_bloq}"
                )

            if estado_runtime["circuit_breaker_ativo"]:
                log("Limite diario ou reverts atingido. Parando ciclo.")
                break

        except Exception as exc:
            atualizar_metricas_diarias(-custo_gas_usd, revert=True)
            status_bloq = registrar_sem_lucro_comprovado(cofre_id)
            log(f"{simbolo}: ERRO EXECUCAO ({exc}) | {status_bloq}")


# ==============================================================================
# SERVIDOR WEB /HEALTH + LOOP BACKGROUND
# ==============================================================================
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/", "/health"):
            payload = {
                "ok": True,
                "modo_real": MODO_REAL,
                "confirmar_real": CONFIRMAR_REAL,
                "execucao_real_ativa": EXECUCAO_REAL_ATIVA,
                "max_falhas_sem_lucro_cofre": MAX_FALHAS_SEM_LUCRO_COFRE,
                "bloqueio_minutos": BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS,
                "circuit_breaker": estado_runtime["circuit_breaker_ativo"],
            }
            body = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        return


def iniciar_servidor_web() -> None:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), HealthHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    log(f"PAINEL WEB ATIVO | Porta: {PORT} | HEALTH: /health")


def main() -> None:
    iniciar_servidor_web()

    w3 = Web3(Web3.HTTPProvider(RPC_URL))
    log(f"RPC: {RPC_URL} | Conectado: {w3.is_connected()} | Chain ID: {w3.eth.chain_id}")

    conta = None
    if PRIVATE_KEY:
        pk = PRIVATE_KEY if PRIVATE_KEY.startswith("0x") else f"0x{PRIVATE_KEY}"
        conta = w3.eth.account.from_key(pk)
        log(f"Carteira carregada: {conta.address}")
        if PAY_TO_ADDRESS and PAY_TO_ADDRESS.lower() != conta.address.lower():
            log(f"Aviso: PAY_TO_ADDRESS ({PAY_TO_ADDRESS}) difere da conta assinante.")
    else:
        log("PRIVATE_KEY nao definida (somente leitura/simulacao).")

    modo_label = "MODO REAL ON-CHAIN BLINDADO" if EXECUCAO_REAL_ATIVA else "DRY-RUN BLINDADO"
    log(
        f"INICIADO -> {modo_label} | Reserva=${RESERVA_MINIMA_ETH_USD:.2f} | "
        f"MargemMin=${MARGEM_MINIMA_LUCRO_USD:.2f} | SlippageDesc={DESCONTO_SLIPPAGE_REAL} | "
        f"TravaSemLucro={MAX_FALHAS_SEM_LUCRO_COFRE} falhas / {BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS} min"
    )

    while True:
        try:
            rodar_ciclo(w3, conta)
        except Exception as exc:
            log(f"Erro no ciclo principal: {exc}")
        time.sleep(max(5, INTERVALO_CICLO_SEGUNDOS))


if __name__ == "__main__":
    main()
