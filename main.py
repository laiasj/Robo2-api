import os
import time
import json
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone, timedelta

import requests
from web3 import Web3

# ============================================================
# BASE M2M ARENA — VERSÃO BLINDADA COMPLETA
# ============================================================

CHAIN_ID = 8453
NOME_REDE = "Base"

# ------------------------------------------------------------
# MODO
# ------------------------------------------------------------
MODO_REAL = os.getenv("MODO_REAL", "false").strip().lower() == "true"
CONFIRMAR_REAL = os.getenv("CONFIRMAR_REAL", "false").strip().lower() == "true"
PRIVATE_KEY = os.getenv("PRIVATE_KEY", "").strip()

MODO_ATIVO_ONCHAIN = bool(MODO_REAL and CONFIRMAR_REAL and PRIVATE_KEY)

# ------------------------------------------------------------
# PARÂMETROS FINANCEIROS
# ------------------------------------------------------------
COTACAO_BRL = float(os.getenv("COTACAO_BRL", "5.80"))
MARGEM_MINIMA_LUCRO_USD = float(os.getenv("MARGEM_MINIMA_LUCRO_USD", "0.03"))

# IMPORTANTE: 0 ou <= 0 libera o teto fixo de custo por operação
# (continua exigindo lucro_estimado >= MARGEM_MINIMA_LUCRO_USD)
MAX_CUSTO_OPERACAO_USD = float(os.getenv("MAX_CUSTO_OPERACAO_USD", "0.0"))

TETO_ATAQUE_LUCRO_USD = float(os.getenv("TETO_ATAQUE_LUCRO_USD", "1.50"))
DESCONTO_SLIPPAGE_REAL = float(os.getenv("DESCONTO_SLIPPAGE_REAL", "0.85"))
MAX_PERDA_DIARIA_USD = float(os.getenv("MAX_PERDA_DIARIA_USD", "0.50"))
RESERVA_MINIMA_ETH_USD = float(os.getenv("RESERVA_MINIMA_ETH_USD", "2.00"))
MAX_REVERTS_CONSECUTIVOS = int(os.getenv("MAX_REVERTS_CONSECUTIVOS", "4"))

# ------------------------------------------------------------
# GORJETA
# ------------------------------------------------------------
PERCENTUAL_GORJETA_MICRO = 0.075
LIMIAR_GORJETA_MICRO_USD = 0.10
PERCENTUAL_GORJETA_BASE = 0.15
PERCENTUAL_GORJETA_ALTA = 0.22
LIMIAR_GORJETA_ALTA_USD = 0.60

MIN_PRIORITY_GWEI = float(os.getenv("MIN_PRIORITY_GWEI", "0.002"))
MAX_PRIORITY_GWEI = float(os.getenv("MAX_PRIORITY_GWEI", "0.01"))
BASE_FEE_MULTIPLIER = float(os.getenv("BASE_FEE_MULTIPLIER", "2.0"))

# ------------------------------------------------------------
# RATEIO CONTÁBIL
# ------------------------------------------------------------
PERCENTUAL_FUNDO_INFRA = 0.30
PERCENTUAL_LUCRO_LIVRE = 0.70

# ------------------------------------------------------------
# VELOCIDADE / RPC
# ------------------------------------------------------------
PORTA = int(os.getenv("PORT", "10000"))
INTERVALO_ENTRE_OPS_SEG = float(os.getenv("INTERVALO_ENTRE_OPS_SEG", "1.0"))
PAUSA_ENTRE_CICLOS_SEG = float(os.getenv("PAUSA_ENTRE_CICLOS_SEG", "0.50"))
INTERVALO_VARREDURA_SEG = float(os.getenv("INTERVALO_VARREDURA_SEG", "0.0"))
LIMITE_COFRES_POR_CICLO = int(os.getenv("LIMITE_COFRES_POR_CICLO", "134"))
LIMITE_COFRES = int(os.getenv("LIMITE_COFRES", "500"))
TIMEOUT_RPC_SEG = float(os.getenv("TIMEOUT_RPC_SEG", "6.0"))
TIMEOUT_TX_SEG = int(os.getenv("TIMEOUT_TX_SEG", "45"))

RPC_BASE = os.getenv("RPC_BASE", "https://mainnet.base.org").strip()
BEEFY_URL = os.getenv("BEEFY_URL", "https://api.beefy.finance/vaults/base").strip()

# ------------------------------------------------------------
# PREÇO ETH
# ------------------------------------------------------------
PRICE_SOURCE = os.getenv("PRICE_SOURCE", "coinbase").strip().lower()
PRECO_ETH_USD = float(os.getenv("PRECO_ETH_USD", "1666.89"))
INTERVALO_PRECO_SEG = int(os.getenv("INTERVALO_PRECO_SEG", "60"))

# ------------------------------------------------------------
# ENDEREÇOS / RESERVA
# ------------------------------------------------------------
WETH_BASE_ADDR = Web3.to_checksum_address("0x4200000000000000000000000000000000000006")
ENDERECO_SIMULADOR = Web3.to_checksum_address("0x000000000000000000000000000000000000dEaD")

_SALDO_MINIMO_ETH_ENV = os.getenv("SALDO_MINIMO_ETH", "").strip()
SALDO_MINIMO_ETH_FIXO_WEI = (
    Web3.to_wei(float(_SALDO_MINIMO_ETH_ENV), "ether")
    if _SALDO_MINIMO_ETH_ENV
    else None
)

# ============================================================
# TIMEZONE
# ============================================================
FUSO_BRASILIA = timezone(timedelta(hours=-3))


def agora_brasilia():
    return datetime.now(FUSO_BRASILIA)


def hora_brasilia_str(formato="%H:%M:%S"):
    return agora_brasilia().strftime(formato)


# ============================================================
# ABI
# ============================================================
ABI_ESTRATEGIA = [
    {
        "inputs": [],
        "name": "callReward",
        "outputs": [{"internalType": "uint256", "name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    },
    {
        "inputs": [],
        "name": "lastHarvest",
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

ABI_WETH = [
    {
        "inputs": [{"internalType": "address", "name": "account", "type": "address"}],
        "name": "balanceOf",
        "outputs": [{"internalType": "uint256", "name": "", "type": "uint256"}],
        "stateMutability": "view",
        "type": "function",
    }
]

# ============================================================
# PAINEL / ESTADO
# ============================================================
painel_dados = {
    "status": "Inicializando modo protegido...",
    "conexao_base": False,
    "modo_operacao": "REAL BLINDADO" if MODO_ATIVO_ONCHAIN else "DRY-RUN BLINDADO",
    "cofres_monitorados": 0,
    "bloco_atual": 0,
    "ciclo_atual": 0,
    "tempo_ultimo_ciclo": 0.0,
    "total_tentativas": 0,
    "vitorias": 0,
    "derrotas": 0,
    "sem_lucro": 0,
    "lucro_acumulado_usd": 0.0,
    "lucro_acumulado_brl": 0.0,
    "fundo_30_usd": 0.0,
    "fundo_30_brl": 0.0,
    "livre_70_usd": 0.0,
    "livre_70_brl": 0.0,
    "gas_total_usd": 0.0,
    "perda_dia_usd": 0.0,
    "operacoes_dia": 0,
    "reverts_consecutivos": 0,
    "circuit_breaker": False,
    "preco_eth_usd": PRECO_ETH_USD,
    "ultima_atualizacao": "--:--:--",
    "operacoes": [],
    "cofres_auditados_estado": {},
}

lock_dados = threading.Lock()
lock_nonce = threading.Lock()
lock_execucao = threading.Lock()

_preco_eth_cache = {"valor": PRECO_ETH_USD, "timestamp": 0.0}
_dia_ativo_brt = hora_brasilia_str("%Y-%m-%d")


# ============================================================
# UTILITÁRIOS
# ============================================================
def registrar_status(texto):
    with lock_dados:
        painel_dados["status"] = texto
        painel_dados["ultima_atualizacao"] = hora_brasilia_str()


def registrar_log_operacao(nome, resultado, lucro_usd=0.0, detalhes=""):
    item = {
        "hora": hora_brasilia_str(),
        "cofre": nome,
        "resultado": resultado,
        "lucro_usd": round(float(lucro_usd), 6),
        "detalhes": detalhes,
    }
    with lock_dados:
        painel_dados["operacoes"].insert(0, item)
        painel_dados["operacoes"] = painel_dados["operacoes"][:100]
        painel_dados["ultima_atualizacao"] = hora_brasilia_str()


def resetar_dia_se_necessario():
    global _dia_ativo_brt
    hoje = hora_brasilia_str("%Y-%m-%d")
    if hoje != _dia_ativo_brt:
        with lock_dados:
            painel_dados["perda_dia_usd"] = 0.0
            painel_dados["operacoes_dia"] = 0
            painel_dados["reverts_consecutivos"] = 0
            painel_dados["circuit_breaker"] = False
            painel_dados["cofres_auditados_estado"] = {}
        _dia_ativo_brt = hoje
        print("🌅 Novo dia: limites diários resetados.", flush=True)


def acionar_circuit_breaker(motivo):
    with lock_dados:
        painel_dados["circuit_breaker"] = True
        painel_dados["status"] = f"🛑 CIRCUIT BREAKER: {motivo}"
        painel_dados["ultima_atualizacao"] = hora_brasilia_str()
    print(f"🛑 CIRCUIT BREAKER ATIVADO: {motivo}", flush=True)


def breaker_ativo():
    with lock_dados:
        return bool(painel_dados["circuit_breaker"])


# ============================================================
# RPC / PREÇO / COFRES
# ============================================================
def criar_web3():
    provider = Web3.HTTPProvider(
        RPC_BASE,
        request_kwargs={"timeout": TIMEOUT_RPC_SEG},
    )
    w3 = Web3(provider)
    if not w3.is_connected():
        raise RuntimeError(f"Não foi possível conectar ao RPC: {RPC_BASE}")

    chain_id = int(w3.eth.chain_id)
    if chain_id != CHAIN_ID:
        raise RuntimeError(f"Chain ID incorreto: {chain_id} (esperado {CHAIN_ID})")

    with lock_dados:
        painel_dados["conexao_base"] = True
    return w3


def obter_preco_eth_usd():
    agora = time.time()
    if (
        agora - _preco_eth_cache["timestamp"] < INTERVALO_PRECO_SEG
        and _preco_eth_cache["valor"] > 0
    ):
        return _preco_eth_cache["valor"]

    try:
        if PRICE_SOURCE == "coinbase":
            r = requests.get(
                "https://api.coinbase.com/v2/prices/ETH-USD/spot",
                timeout=5,
            )
            r.raise_for_status()
            valor = float(r.json()["data"]["amount"])
            if valor > 0:
                _preco_eth_cache["valor"] = valor
                _preco_eth_cache["timestamp"] = agora
                with lock_dados:
                    painel_dados["preco_eth_usd"] = valor
                return valor
    except Exception:
        pass

    if _preco_eth_cache["valor"] > 0:
        return _preco_eth_cache["valor"]
    return PRECO_ETH_USD


def carregar_cofres_base():
    for tentativa in range(1, 4):
        try:
            r = requests.get(BEEFY_URL, timeout=12)
            r.raise_for_status()
            dados = r.json()
            cofres = []
            for item in dados:
                status = str(item.get("status", "")).strip().lower()
                if status in {"eol", "paused", "closed", "inactive"}:
                    continue
                if item.get("active") is False:
                    continue
                if not item.get("strategy"):
                    continue
                cofres.append(item)
                if len(cofres) >= LIMITE_COFRES:
                    break
            return cofres
        except Exception as e:
            print(f"⚠️ Erro carregando cofres (tentativa {tentativa}/3): {e}", flush=True)
            time.sleep(1.5)
    return []


# ============================================================
# CÁLCULOS DE GÁS E SALDO
# ============================================================
def obter_base_fee(w3):
    try:
        bloco = w3.eth.get_block("latest")
        base_fee = bloco.get("baseFeePerGas")
        if base_fee is not None:
            return int(base_fee)
    except Exception:
        pass
    return int(w3.eth.gas_price)


def obter_prioridade_gwei(lucro_antes_gorjeta_usd):
    g_min = max(0.0, MIN_PRIORITY_GWEI)
    g_max = max(g_min, MAX_PRIORITY_GWEI)

    if lucro_antes_gorjeta_usd >= LIMIAR_GORJETA_ALTA_USD:
        fator = 1.0
    elif lucro_antes_gorjeta_usd > LIMIAR_GORJETA_MICRO_USD:
        fator = 0.65
    else:
        fator = 0.25

    gwei = g_min + ((g_max - g_min) * fator)
    return Web3.to_wei(gwei, "gwei"), gwei


def saldo_minimo_eth_wei(preco_eth):
    if SALDO_MINIMO_ETH_FIXO_WEI is not None:
        return SALDO_MINIMO_ETH_FIXO_WEI
    preco = max(float(preco_eth or 0.0), 1.0)
    return Web3.to_wei(RESERVA_MINIMA_ETH_USD / preco, "ether")


def ler_saldos_eth_weth_wei(w3, endereco, contrato_weth):
    eth_wei = int(w3.eth.get_balance(endereco))
    try:
        weth_wei = int(contrato_weth.functions.balanceOf(endereco).call())
    except Exception:
        weth_wei = 0
    return eth_wei, weth_wei


# ============================================================
# PRÉ-CHECAGEM / DRY-RUN / EXECUÇÃO REAL
# ============================================================
def precheck_operacao(w3, contrato, executor, preco_eth):
    if breaker_ativo():
        return False, "CIRCUIT_BREAKER_ATIVO"

    if contrato.functions.paused().call():
        return False, "PAUSADO"

    recompensa_wei = int(contrato.functions.callReward().call({"from": executor}))
    if recompensa_wei <= 0:
        return False, "SEM_RECOMPENSA"

    recompensa_bruta_usd = (recompensa_wei / 1e18) * preco_eth
    if recompensa_bruta_usd > (TETO_ATAQUE_LUCRO_USD * 1.15):
        return False, f"RECOMPENSA_ACIMA_TETO (${recompensa_bruta_usd:.4f})"

    recompensa_ajustada_usd = recompensa_bruta_usd * DESCONTO_SLIPPAGE_REAL

    try:
        contrato.functions.harvest().call({"from": executor})
    except Exception as e:
        return False, f"HARVEST_NAO_SIMULA: {str(e)[:90]}"

    try:
        gas_bruto = int(contrato.functions.harvest().estimate_gas({"from": executor}))
        gas_estimado = int(gas_bruto * 1.10)
    except Exception as e:
        return False, f"ESTIMATIVA_GAS_FALHOU: {str(e)[:90]}"

    base_fee = obter_base_fee(w3)
    prioridade_wei, gwei_usado = obter_prioridade_gwei(recompensa_ajustada_usd)
    max_fee = int(base_fee * BASE_FEE_MULTIPLIER) + int(prioridade_wei)

    custo_gas_usd = ((gas_estimado * max_fee) / 1e18) * preco_eth

    if MAX_CUSTO_OPERACAO_USD > 0 and custo_gas_usd > MAX_CUSTO_OPERACAO_USD:
        return (
            False,
            f"GAS_ACIMA_LIMITE (${custo_gas_usd:.4f} > ${MAX_CUSTO_OPERACAO_USD:.4f})",
        )

    lucro_estimado = recompensa_ajustada_usd - custo_gas_usd
    if lucro_estimado < MARGEM_MINIMA_LUCRO_USD:
        return False, f"MARGEM_INSUFICIENTE (${lucro_estimado:.4f})"

    if lucro_estimado > TETO_ATAQUE_LUCRO_USD:
        return False, f"LUCRO_ACIMA_TETO (${lucro_estimado:.4f})"

    if MODO_ATIVO_ONCHAIN:
        saldo_eth_wei = int(w3.eth.get_balance(executor))
        reserva_wei = saldo_minimo_eth_wei(preco_eth)
        custo_max_wei = int(gas_estimado * max_fee)
        if saldo_eth_wei < (reserva_wei + custo_max_wei):
            return False, "RESERVA_ETH_INSUFICIENTE"

    return True, {
        "recompensa_usd": recompensa_ajustada_usd,
        "gas_estimado": gas_estimado,
        "custo_gas_usd": custo_gas_usd,
        "lucro_estimado": lucro_estimado,
        "max_fee": max_fee,
        "priority_fee": prioridade_wei,
        "gwei_usado": gwei_usado,
    }


def executar_dry_run(contrato, executor):
    try:
        contrato.functions.harvest().call({"from": executor})
        return {"status": "SIMULADA"}
    except Exception as e:
        return {"status": "ERRO", "motivo": str(e)}


def executar_harvest_real(w3, contrato, contrato_weth, executor, dados_precheck, preco_eth):
    if breaker_ativo():
        return {"status": "BLOQUEADA", "motivo": "CIRCUIT_BREAKER_ATIVO"}

    if not lock_execucao.acquire(blocking=False):
        return {"status": "BLOQUEADA", "motivo": "OUTRA_TX_EM_ANDAMENTO"}

    try:
        gas_estimado = int(dados_precheck["gas_estimado"])
        max_fee = int(dados_precheck["max_fee"])
        prioridade_wei = int(dados_precheck["priority_fee"])

        # Revalida simulação imediatamente antes de assinar
        try:
            contrato.functions.harvest().call({"from": executor})
        except Exception as e:
            return {"status": "BLOQUEADA", "motivo": f"RECHECK_CALL: {str(e)[:90]}"}

        eth_antes_wei, weth_antes_wei = ler_saldos_eth_weth_wei(w3, executor, contrato_weth)
        reserva_wei = saldo_minimo_eth_wei(preco_eth)
        custo_max_wei = gas_estimado * max_fee

        if eth_antes_wei < (reserva_wei + custo_max_wei):
            return {"status": "BLOQUEADA", "motivo": "SALDO_ETH_INSUFICIENTE"}

        conta = w3.eth.account.from_key(PRIVATE_KEY)
        if conta.address.lower() != executor.lower():
            return {"status": "BLOQUEADA", "motivo": "PRIVATE_KEY_DIFERENTE_DO_EXECUTOR"}

        with lock_nonce:
            nonce = w3.eth.get_transaction_count(executor, "pending")
            tx = contrato.functions.harvest().build_transaction(
                {
                    "from": executor,
                    "nonce": nonce,
                    "chainId": CHAIN_ID,
                    "gas": gas_estimado,
                    "maxFeePerGas": max_fee,
                    "maxPriorityFeePerGas": prioridade_wei,
                }
            )
            assinada = conta.sign_transaction(tx)
            tx_hash = w3.eth.send_raw_transaction(assinada.raw_transaction)

        tx_hash_hex = tx_hash.hex()

        try:
            receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=TIMEOUT_TX_SEG)
        except Exception as e:
            return {"status": "PENDENTE", "tx": tx_hash_hex, "motivo": str(e)}

        if int(receipt.status) != 1:
            return {"status": "REVERTIDA", "tx": tx_hash_hex}

        eth_depois_wei, weth_depois_wei = ler_saldos_eth_weth_wei(w3, executor, contrato_weth)

        delta_eth_usd = ((eth_depois_wei - eth_antes_wei) / 1e18) * preco_eth
        delta_weth_usd = ((weth_depois_wei - weth_antes_wei) / 1e18) * preco_eth
        lucro_real_usd = delta_eth_usd + delta_weth_usd

        gas_used = int(getattr(receipt, "gasUsed", gas_estimado))
        eff_price = int(getattr(receipt, "effectiveGasPrice", max_fee))
        gas_real_usd = ((gas_used * eff_price) / 1e18) * preco_eth

        return {
            "status": "CONFIRMADA",
            "tx": tx_hash_hex,
            "gas_real_usd": gas_real_usd,
            "delta_weth_usd": delta_weth_usd,
            "lucro_real_usd": lucro_real_usd,
        }
    except Exception as e:
        return {"status": "ERRO", "motivo": repr(e)}
    finally:
        lock_execucao.release()


# ============================================================
# MOTOR
# ============================================================
def executar_motor():
    print("=" * 60, flush=True)
    print("🚀 BASE M2M ARENA", flush=True)
    if MODO_ATIVO_ONCHAIN:
        print("🔴 MODO REAL ON-CHAIN BLINDADO", flush=True)
    else:
        print("🟢 DRY-RUN BLINDADO", flush=True)
    print("=" * 60, flush=True)

    try:
        w3 = criar_web3()
        preco_inicial = obter_preco_eth_usd()
        print(f"🌐 RPC: {RPC_BASE}", flush=True)
        print(f"🔗 Conectado à Base: {w3.is_connected()} | Chain ID: {w3.eth.chain_id}", flush=True)
        print(f"💲 ETH: US${preco_inicial:.2f}", flush=True)
    except Exception as e:
        registrar_status(f"ERRO RPC: {e}")
        print(f"❌ {e}", flush=True)
        return

    contrato_weth = w3.eth.contract(address=WETH_BASE_ADDR, abi=ABI_WETH)

    if MODO_ATIVO_ONCHAIN:
        try:
            conta = w3.eth.account.from_key(PRIVATE_KEY)
            executor = conta.address
            saldo = int(w3.eth.get_balance(executor))
            print(f"🔐 Carteira: {executor}", flush=True)
            print(f"💰 Saldo ETH: {saldo / 1e18:.8f}", flush=True)
        except Exception as e:
            print(f"❌ Erro carteira: {e}", flush=True)
            return
    else:
        executor = ENDERECO_SIMULADOR

    while True:
        try:
            resetar_dia_se_necessario()
            preco_eth = obter_preco_eth_usd()

            if breaker_ativo():
                print("🛑 Motor parado pelo circuit breaker.", flush=True)
                time.sleep(10)
                continue

            cofres = carregar_cofres_base()
            with lock_dados:
                painel_dados["cofres_monitorados"] = len(cofres)

            if not cofres:
                registrar_status("Nenhum cofre disponível.")
                time.sleep(10)
                continue

            ciclo_inicio = time.time()
            agora_ts = int(ciclo_inicio)

            with lock_dados:
                painel_dados["ciclo_atual"] += 1
                ciclo = painel_dados["ciclo_atual"]
                painel_dados["status"] = f"Varrendo ciclo {ciclo}..."

            print(f"🔄 CICLO {ciclo} | {len(cofres)} cofres", flush=True)

            for cofre in cofres[:LIMITE_COFRES_POR_CICLO]:
                resetar_dia_se_necessario()
                if breaker_ativo():
                    break

                nome = cofre.get("name") or cofre.get("id") or "SEM_NOME"
                strategy_raw = cofre.get("strategy")
                if not strategy_raw:
                    continue

                try:
                    strategy_address = Web3.to_checksum_address(strategy_raw)
                except Exception:
                    print(f"⚠️ Endereço inválido {nome}", flush=True)
                    continue

                try:
                    contrato = w3.eth.contract(address=strategy_address, abi=ABI_ESTRATEGIA)

                    last_harvest_atual = int(contrato.functions.lastHarvest().call())
                    with lock_dados:
                        ultimo_auditado = painel_dados["cofres_auditados_estado"].get(strategy_address)
                    if ultimo_auditado == last_harvest_atual:
                        continue
                    if agora_ts - last_harvest_atual < 600:
                        continue

                    ok, dados = precheck_operacao(w3, contrato, executor, preco_eth)
                    if not ok:
                        continue

                    recompensa_usd = dados["recompensa_usd"]
                    lucro_estimado = dados["lucro_estimado"]
                    custo_estimado = dados["custo_gas_usd"]

                    print(
                        f"🎯 CANDIDATO {nome} | Reward ${recompensa_usd:.4f} | "
                        f"Gas est. ${custo_estimado:.4f} | Net est. ${lucro_estimado:.4f}",
                        flush=True,
                    )

                    if not MODO_ATIVO_ONCHAIN:
                        resultado = executar_dry_run(contrato, executor)
                        if resultado["status"] == "SIMULADA":
                            with lock_dados:
                                painel_dados["total_tentativas"] += 1
                                painel_dados["operacoes_dia"] += 1
                                painel_dados["cofres_auditados_estado"][strategy_address] = last_harvest_atual
                            registrar_log_operacao(
                                nome,
                                "SIMULADA",
                                lucro_estimado,
                                f"Reward ${recompensa_usd:.4f} | Gas ${custo_estimado:.4f}",
                            )
                        time.sleep(INTERVALO_ENTRE_OPS_SEG)
                        continue

                    resultado = executar_harvest_real(
                        w3, contrato, contrato_weth, executor, dados, preco_eth
                    )
                    status = resultado["status"]

                    if status == "BLOQUEADA":
                        print(f"🛡️ {nome} bloqueada: {resultado.get('motivo')}", flush=True)
                        continue

                    if status == "PENDENTE":
                        registrar_log_operacao(nome, "PENDENTE", 0.0, resultado.get("tx", ""))
                        acionar_circuit_breaker("TX ficou pendente sem confirmação")
                        break

                    if status == "REVERTIDA":
                        with lock_dados:
                            painel_dados["derrotas"] += 1
                            painel_dados["reverts_consecutivos"] += 1
                            painel_dados["operacoes_dia"] += 1
                            reverts_seq = painel_dados["reverts_consecutivos"]

                        registrar_log_operacao(nome, "REVERTIDA", 0.0, resultado.get("tx", ""))
                        if reverts_seq >= MAX_REVERTS_CONSECUTIVOS:
                            acionar_circuit_breaker(f"{MAX_REVERTS_CONSECUTIVOS} reverts consecutivos")
                            break
                        continue

                    if status != "CONFIRMADA":
                        print(f"⚠️ Falha {nome}: {resultado.get('motivo')}", flush=True)
                        continue

                    gas_real_usd = float(resultado["gas_real_usd"])
                    delta_weth_usd = float(resultado["delta_weth_usd"])
                    lucro_real_usd = float(resultado["lucro_real_usd"])
                    tx = resultado["tx"]

                    with lock_dados:
                        painel_dados["total_tentativas"] += 1
                        painel_dados["operacoes_dia"] += 1
                        painel_dados["gas_total_usd"] += gas_real_usd
                        painel_dados["reverts_consecutivos"] = 0
                        painel_dados["cofres_auditados_estado"][strategy_address] = last_harvest_atual

                    if lucro_real_usd > 0:
                        with lock_dados:
                            painel_dados["vitorias"] += 1
                            painel_dados["lucro_acumulado_usd"] += lucro_real_usd
                            painel_dados["lucro_acumulado_brl"] = round(
                                painel_dados["lucro_acumulado_usd"] * COTACAO_BRL, 2
                            )
                            painel_dados["fundo_30_usd"] = (
                                painel_dados["lucro_acumulado_usd"] * PERCENTUAL_FUNDO_INFRA
                            )
                            painel_dados["fundo_30_brl"] = round(
                                painel_dados["fundo_30_usd"] * COTACAO_BRL, 2
                            )
                            painel_dados["livre_70_usd"] = (
                                painel_dados["lucro_acumulado_usd"] * PERCENTUAL_LUCRO_LIVRE
                            )
                            painel_dados["livre_70_brl"] = round(
                                painel_dados["livre_70_usd"] * COTACAO_BRL, 2
                            )

                        registrar_log_operacao(
                            nome,
                            "VITÓRIA REAL",
                            lucro_real_usd,
                            f"TX {tx} | WETH +${delta_weth_usd:.4f} | Gas ${gas_real_usd:.4f}",
                        )
                    else:
                        perda_real_usd = abs(lucro_real_usd)
                        with lock_dados:
                            painel_dados["sem_lucro"] += 1
                            painel_dados["perda_dia_usd"] += perda_real_usd
                            perda_atual = painel_dados["perda_dia_usd"]

                        registrar_log_operacao(
                            nome,
                            "SEM LUCRO COMPROVADO",
                            lucro_real_usd,
                            f"TX {tx} | Gas ${gas_real_usd:.4f}",
                        )

                        if perda_atual >= MAX_PERDA_DIARIA_USD:
                            acionar_circuit_breaker("perda diária atingida após TX")
                            break

                    time.sleep(INTERVALO_ENTRE_OPS_SEG)

                except Exception as e:
                    print(f"⚠️ Cofre ignorado {nome}: {repr(e)}", flush=True)

                if INTERVALO_VARREDURA_SEG > 0:
                    time.sleep(INTERVALO_VARREDURA_SEG)

            tempo_ciclo = time.time() - ciclo_inicio
            try:
                bloco_atual = int(w3.eth.block_number)
            except Exception:
                with lock_dados:
                    bloco_atual = painel_dados["bloco_atual"]

            with lock_dados:
                painel_dados["tempo_ultimo_ciclo"] = round(tempo_ciclo, 2)
                painel_dados["bloco_atual"] = bloco_atual
                painel_dados["ultima_atualizacao"] = hora_brasilia_str()
                if not painel_dados["circuit_breaker"]:
                    painel_dados["status"] = f"Ciclo {ciclo} concluído em {tempo_ciclo:.2f}s"

            print(f"🏁 CICLO {ciclo} concluído em {tempo_ciclo:.2f}s", flush=True)
            time.sleep(PAUSA_ENTRE_CICLOS_SEG)

        except Exception as e:
            acionar_circuit_breaker(f"falha inesperada do motor: {repr(e)}")
            time.sleep(10)


# ============================================================
# PAINEL WEB
# ============================================================
HTML_PAINEL = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Base M2M Arena</title>
<style>
body { margin:0; background:#080b12; color:#fff; font-family:Arial,sans-serif; }
.container { max-width:1200px; margin:auto; padding:24px; }
.sub { color:#8f98a8; margin-bottom:20px; }
.grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(170px,1fr)); gap:14px; }
.card { background:#111722; border:1px solid #242c3b; border-radius:14px; padding:16px; }
.label { color:#8f98a8; font-size:12px; }
.value { font-size:24px; font-weight:bold; margin-top:8px; }
.status { margin:18px 0; padding:14px; border-radius:12px; background:#111722; border:1px solid #242c3b; }
table { width:100%; border-collapse:collapse; margin-top:18px; }
th,td { padding:10px; border-bottom:1px solid #242c3b; text-align:left; font-size:12px; }
th { color:#8f98a8; }
.good { color:#4ade80; }
.bad { color:#fb7185; }
.warn { color:#fbbf24; }
</style>
</head>
<body>
<div class="container">
<h1>🚀 BASE M2M ARENA</h1>
<div class="sub" id="modo">Modo</div>
<div class="status" id="status">Carregando...</div>
<div class="grid">
  <div class="card"><div class="label">ETH (USD)</div><div class="value" id="eth_usd">$0.00</div></div>
  <div class="card"><div class="label">Vitórias reais</div><div class="value good" id="vitorias">0</div></div>
  <div class="card"><div class="label">Sem lucro</div><div class="value warn" id="sem_lucro">0</div></div>
  <div class="card"><div class="label">Lucro líquido (USD)</div><div class="value good" id="lucro_usd">$0.0000</div></div>
  <div class="card"><div class="label">Gas total</div><div class="value" id="gas">$0.0000</div></div>
  <div class="card"><div class="label">Perda do dia</div><div class="value bad" id="perda">$0.0000</div></div>
  <div class="card"><div class="label">Circuit Breaker</div><div class="value" id="breaker">OFF</div></div>
  <div class="card"><div class="label">Cofres monitorados</div><div class="value" id="cofres">0</div></div>
</div>
<h3>Operações</h3>
<table>
  <thead>
    <tr><th>Hora</th><th>Cofre</th><th>Resultado</th><th>Lucro (USD)</th><th>Detalhes</th></tr>
  </thead>
  <tbody id="tabela"></tbody>
</table>
</div>
<script>
async function atualizar() {
  try {
    const r = await fetch("/api/status", { cache: "no-store" });
    const d = await r.json();
    document.getElementById("modo").innerText = "Modo: " + (d.modo_operacao || "");
    document.getElementById("status").innerText =
      d.status + " | Bloco: " + d.bloco_atual + " | Atualizado: " + d.ultima_atualizacao;
    document.getElementById("eth_usd").innerText = "$" + Number(d.preco_eth_usd || 0).toFixed(2);
    document.getElementById("vitorias").innerText = d.vitorias;
    document.getElementById("sem_lucro").innerText = d.sem_lucro;
    document.getElementById("lucro_usd").innerText = "$" + Number(d.lucro_acumulado_usd || 0).toFixed(4);
    document.getElementById("gas").innerText = "$" + Number(d.gas_total_usd || 0).toFixed(4);
    document.getElementById("perda").innerText = "$" + Number(d.perda_dia_usd || 0).toFixed(4);
    document.getElementById("cofres").innerText = d.cofres_monitorados;
    const breaker = document.getElementById("breaker");
    breaker.innerText = d.circuit_breaker ? "ATIVO" : "OFF";
    breaker.className = "value " + (d.circuit_breaker ? "bad" : "good");
    const tabela = document.getElementById("tabela");
    tabela.innerHTML = "";
    for (const op of (d.operacoes || [])) {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${op.hora}</td>
        <td>${op.cofre}</td>
        <td>${op.resultado}</td>
        <td>$${Number(op.lucro_usd || 0).toFixed(4)}</td>
        <td>${op.detalhes}</td>
      `;
      tabela.appendChild(tr);
    }
  } catch (e) {
    document.getElementById("status").innerText = "⚠️ Reconectando ao motor...";
  }
}
setInterval(atualizar, 2000);
atualizar();
</script>
</body>
</html>
"""


class ArenaHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"OK")
            return

        if self.path == "/api/status":
            with lock_dados:
                dados = {k: v for k, v in painel_dados.items() if k != "cofres_auditados_estado"}
            corpo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)
            return

        corpo = HTML_PAINEL.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(corpo)


def iniciar_servidor_web():
    server = ThreadingHTTPServer(("0.0.0.0", PORTA), ArenaHandler)
    print("=" * 46, flush=True)
    print("🌐 PAINEL WEB ATIVO", flush=True)
    print(f"🌐 Porta: {PORTA} | HEALTH: /health", flush=True)
    print("=" * 46, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    threading.Thread(target=iniciar_servidor_web, daemon=True).start()
    executar_motor()
