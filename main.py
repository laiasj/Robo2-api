import os
import time
import json
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone, timedelta

import requests
from web3 import Web3


# ============================================================
# BASE M2M ARENA — CÓDIGO COMPLETO (COPIAR E COLAR)
# ============================================================

CHAIN_ID = 8453
NOME_REDE = "Base"
ARQUIVO_QUARENTENA = os.getenv("ARQUIVO_QUARENTENA", "quarentena_cofres.json").strip()

# ------------------------------------------------------------
# CHAVES DE MODO / EXECUÇÃO REAL
# ------------------------------------------------------------

MODO_REAL = os.getenv("MODO_REAL", "false").strip().lower() == "true"
CONFIRMAR_REAL = os.getenv("CONFIRMAR_REAL", "false").strip().lower() == "true"
PRIVATE_KEY = os.getenv("PRIVATE_KEY", "").strip()

EXECUCAO_REAL_ATIVA = bool(MODO_REAL and CONFIRMAR_REAL and PRIVATE_KEY)

# ------------------------------------------------------------
# PARÂMETROS FINANCEIROS, MÍNIMO, MÁXIMO E TRAVAS
# ------------------------------------------------------------

COTACAO_BRL = float(os.getenv("COTACAO_BRL", "5.80"))

MIN_RECOMPENSA_BRUTA_USD = float(os.getenv("MIN_RECOMPENSA_BRUTA_USD", "0.03"))
MAX_RECOMPENSA_TETO_USD = float(os.getenv("MAX_RECOMPENSA_TETO_USD", "1.50"))
MARGEM_MINIMA_LUCRO_USD = float(os.getenv("MARGEM_MINIMA_LUCRO_USD", "0.15"))
MAX_LUCRO_ESTIMADO_USD = float(os.getenv("MAX_LUCRO_ESTIMADO_USD", "25.00"))
MAX_CUSTO_OPERACAO_USD = float(os.getenv("MAX_CUSTO_OPERACAO_USD", "0.0"))
DESCONTO_SLIPPAGE_REAL = float(os.getenv("DESCONTO_SLIPPAGE_REAL", "0.50"))

MAX_FALHAS_SEM_LUCRO_COFRE = int(os.getenv("MAX_FALHAS_SEM_LUCRO_COFRE", "2"))
BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS = float(os.getenv("BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS", "180.0"))
BLOQUEAR_COFRE_SEM_LUCRO_O_DIA_TODO = (
    os.getenv("BLOQUEAR_COFRE_SEM_LUCRO_O_DIA_TODO", "false").strip().lower() == "true"
)

MAX_PERDA_DIARIA_USD = float(os.getenv("MAX_PERDA_DIARIA_USD", "0.50"))
MAX_REVERTS_CONSECUTIVOS = int(os.getenv("MAX_REVERTS_CONSECUTIVOS", "4"))
RESERVA_MINIMA_ETH_USD = float(os.getenv("RESERVA_MINIMA_ETH_USD", "2.00"))

GORJETA_GWEI = float(os.getenv("GORJETA_GWEI", "0.002"))
GORJETA_MAX_GWEI = float(os.getenv("GORJETA_MAX_GWEI", "0.01"))

PERCENTUAL_FUNDO_INFRA = 0.30
PERCENTUAL_LUCRO_LIVRE = 0.70

# ------------------------------------------------------------
# CADÊNCIA E RPC
# ------------------------------------------------------------

INTERVALO_ENTRE_OPS_SEG = float(os.getenv("INTERVALO_ENTRE_OPS_SEG", "1.5"))
PAUSA_ENTRE_CICLOS_SEG = float(os.getenv("PAUSA_ENTRE_CICLOS_SEG", "2.0"))
INTERVALO_VARREDURA_SEG = float(os.getenv("INTERVALO_VARREDURA_SEG", "0.25"))
TEMPO_MAXIMO_CICLO_SEG = float(os.getenv("TEMPO_MAXIMO_CICLO_SEG", "25.0"))
LIMITE_COFRES_POR_CICLO = int(os.getenv("LIMITE_COFRES_POR_CICLO", "80"))
LIMITE_COFRES = int(os.getenv("LIMITE_COFRES", "500"))

TIMEOUT_RPC_SEG = float(os.getenv("TIMEOUT_RPC_SEG", "10.0"))
TIMEOUT_TX_SEG = int(os.getenv("TIMEOUT_TX_SEG", "45"))
BASE_FEE_MULTIPLIER = float(os.getenv("BASE_FEE_MULTIPLIER", "2.0"))

RPC_BASE = os.getenv("RPC_BASE", "https://mainnet.base.org").strip()
RPC_FALLBACK = os.getenv("RPC_FALLBACK", "https://base.llamarpc.com").strip()

PRICE_SOURCE = os.getenv("PRICE_SOURCE", "coinbase").strip().lower()
PRECO_ETH_USD = float(os.getenv("PRECO_ETH_USD", "3200.00"))
INTERVALO_PRECO_SEG = int(os.getenv("INTERVALO_PRECO_SEG", "60"))

WETH_BASE_ADDR = Web3.to_checksum_address("0x4200000000000000000000000000000000000006")

_SALDO_MINIMO_ETH_ENV = os.getenv("SALDO_MINIMO_ETH", "").strip()
SALDO_MINIMO_ETH = (
    Web3.to_wei(float(_SALDO_MINIMO_ETH_ENV), "ether")
    if _SALDO_MINIMO_ETH_ENV
    else Web3.to_wei(RESERVA_MINIMA_ETH_USD / max(PRECO_ETH_USD, 1.0), "ether")
)

# ============================================================
# TIMEZONE & ABIs
# ============================================================

FUSO_BRASILIA = timezone(timedelta(hours=-3))


def agora_brasilia():
    return datetime.now(FUSO_BRASILIA)


def hora_brasilia_str(formato="%H:%M:%S"):
    return agora_brasilia().strftime(formato)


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
# ESTADO DO PAINEL E QUARENTENA EM DISCO
# ============================================================

painel_dados = {
    "status": "Inicializando modo protegido...",
    "conexao_base": False,
    "modo_operacao": "REAL ON-CHAIN ATIVO" if EXECUCAO_REAL_ATIVA else "SIMULAÇÃO / SEGURO",
    "modo_real": MODO_REAL,
    "confirmar_real": CONFIRMAR_REAL,
    "execucao_real_ativa": EXECUCAO_REAL_ATIVA,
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
    "ultima_atualizacao": "--:--:--",
    "operacoes": [],
    "cofres_auditados_estado": {},
}

lock_dados = threading.Lock()
lock_nonce = threading.Lock()
_dia_ativo_brt = hora_brasilia_str("%Y-%m-%d")
_indice_cofre = 0
_preco_eth_cache = {"valor": PRECO_ETH_USD, "timestamp": 0.0}


def _estado_quarentena_vazio(dia_str=None):
    return {"dia": dia_str or hora_brasilia_str("%Y-%m-%d"), "falhas": {}, "bloqueios": {}}


def _carregar_quarentena_disco():
    hoje = hora_brasilia_str("%Y-%m-%d")
    estado = _estado_quarentena_vazio(hoje)
    try:
        if os.path.exists(ARQUIVO_QUARENTENA):
            with open(ARQUIVO_QUARENTENA, "r", encoding="utf-8") as f:
                bruto = json.load(f)
            if isinstance(bruto, dict) and bruto.get("dia") == hoje:
                if isinstance(bruto.get("falhas"), dict):
                    estado["falhas"] = bruto["falhas"]
                if isinstance(bruto.get("bloqueios"), dict):
                    estado["bloqueios"] = bruto["bloqueios"]
                elif isinstance(bruto.get("cofres"), dict):
                    estado["bloqueios"] = bruto["cofres"]
    except Exception as e:
        print(f"⚠️ Aviso ao ler quarentena em disco: {e}", flush=True)
    return estado


def _salvar_quarentena_disco_sem_lock():
    try:
        with open(ARQUIVO_QUARENTENA, "w", encoding="utf-8") as f:
            json.dump(quarentena_estado, f, ensure_ascii=False)
    except Exception as e:
        print(f"⚠️ Aviso ao salvar quarentena em disco: {e}", flush=True)


quarentena_estado = _carregar_quarentena_disco()


def registrar_status(texto):
    with lock_dados:
        painel_dados["status"] = texto
        painel_dados["ultima_atualizacao"] = hora_brasilia_str()


def registrar_operacao(cofre, resultado, lucro_usd=0.0, detalhes="", gas_real_usd=0.0):
    item = {
        "hora": hora_brasilia_str(),
        "cofre": cofre,
        "resultado": resultado,
        "lucro_usd": round(float(lucro_usd), 6),
        "gas_usd": round(float(gas_real_usd), 6),
        "detalhes": detalhes,
    }
    with lock_dados:
        painel_dados["operacoes"].insert(0, item)
        painel_dados["operacoes"] = painel_dados["operacoes"][:100]
        painel_dados["ultima_atualizacao"] = hora_brasilia_str()


def chave_cofre(nome, strategy_address):
    return f"{str(strategy_address).lower()}:{nome}"


def registrar_falha_sem_lucro(nome, strategy_address):
    chave = chave_cofre(nome, strategy_address)
    hoje = hora_brasilia_str("%Y-%m-%d")
    limite_falhas = max(1, MAX_FALHAS_SEM_LUCRO_COFRE)
    with lock_dados:
        if quarentena_estado.get("dia") != hoje:
            quarentena_estado["dia"] = hoje
            quarentena_estado["falhas"] = {}
            quarentena_estado["bloqueios"] = {}

        falhas_atual = int(quarentena_estado["falhas"].get(chave, 0)) + 1
        quarentena_estado["falhas"][chave] = falhas_atual

        bloqueou = False
        if falhas_atual >= limite_falhas:
            bloqueou = True
            if BLOQUEAR_COFRE_SEM_LUCRO_O_DIA_TODO:
                quarentena_estado["bloqueios"][chave] = "DIA_TODO"
            else:
                quarentena_estado["bloqueios"][chave] = (
                    time.time() + max(1.0, BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS) * 60.0
                )
        _salvar_quarentena_disco_sem_lock()
        return falhas_atual, bloqueou


def cofre_em_quarentena(nome, strategy_address):
    chave = chave_cofre(nome, strategy_address)
    hoje = hora_brasilia_str("%Y-%m-%d")
    agora = time.time()
    with lock_dados:
        if quarentena_estado.get("dia") != hoje:
            quarentena_estado["dia"] = hoje
            quarentena_estado["falhas"] = {}
            quarentena_estado["bloqueios"] = {}
            _salvar_quarentena_disco_sem_lock()
            return False

        bloqueios = quarentena_estado.get("bloqueios", {})
        expira = bloqueios.get(chave)
        if expira is None:
            return False
        if expira == "DIA_TODO":
            return True
        if isinstance(expira, (int, float)) and agora < expira:
            return True
        del bloqueios[chave]
        quarentena_estado.get("falhas", {}).pop(chave, None)
        _salvar_quarentena_disco_sem_lock()
        return False


def resetar_dia_se_necessario():
    global _dia_ativo_brt
    hoje = hora_brasilia_str("%Y-%m-%d")
    if hoje != _dia_ativo_brt:
        with lock_dados:
            painel_dados["perda_dia_usd"] = 0.0
            painel_dados["operacoes_dia"] = 0
            painel_dados["reverts_consecutivos"] = 0
            painel_dados["circuit_breaker"] = False
            quarentena_estado["dia"] = hoje
            quarentena_estado["falhas"] = {}
            quarentena_estado["bloqueios"] = {}
            _salvar_quarentena_disco_sem_lock()
        _dia_ativo_brt = hoje
        print("🌅 Novo dia: limites diários e quarentena resetados.", flush=True)


def acionar_circuit_breaker(motivo):
    with lock_dados:
        painel_dados["circuit_breaker"] = True
        painel_dados["status"] = f"🛑 CIRCUIT BREAKER: {motivo}"
    print(f"🛑 CIRCUIT BREAKER ATIVADO: {motivo}", flush=True)


# ============================================================
# PREÇO ETH, RPC E COFRES
# ============================================================

def obter_preco_eth_usd():
    agora = time.time()
    if (agora - _preco_eth_cache["timestamp"]) < INTERVALO_PRECO_SEG:
        return _preco_eth_cache["valor"]
    try:
        if PRICE_SOURCE == "coinbase":
            r = requests.get("https://api.coinbase.com/v2/prices/ETH-USD/spot", timeout=5)
            r.raise_for_status()
            valor = float(r.json()["data"]["amount"])
        else:
            valor = PRECO_ETH_USD
        if valor > 0:
            _preco_eth_cache["valor"] = valor
            _preco_eth_cache["timestamp"] = agora
        return _preco_eth_cache["valor"]
    except Exception as e:
        print(f"⚠️ Falha preço ETH: {e}", flush=True)
        return _preco_eth_cache["valor"]


def criar_web3():
    urls = [RPC_BASE]
    if RPC_FALLBACK and RPC_FALLBACK != RPC_BASE:
        urls.append(RPC_FALLBACK)

    ultimo_erro = None
    for url in urls:
        try:
            w3 = Web3(Web3.HTTPProvider(url, request_kwargs={"timeout": TIMEOUT_RPC_SEG}))
            if not w3.is_connected():
                raise RuntimeError(f"Sem conexão em {url}")
            chain_id = int(w3.eth.chain_id)
            if chain_id != CHAIN_ID:
                raise RuntimeError(f"Chain ID incorreto em {url}: {chain_id}")
            return w3
        except Exception as e:
            ultimo_erro = e
            print(f"⚠️ Falha RPC {url}: {e}", flush=True)

    raise RuntimeError(f"Nenhum RPC disponível: {ultimo_erro}")


def carregar_cofres_base():
    url = "https://api.beefy.finance/vaults/base"
    for tentativa in range(1, 4):
        try:
            print(f"🔎 Beefy Base: consulta {tentativa}/3...", flush=True)
            r = requests.get(url, timeout=15)
            r.raise_for_status()
            dados = r.json()
            cofres = []
            for item in dados:
                if not isinstance(item, dict):
                    continue
                status_cofre = str(item.get("status", "")).strip().lower()
                flag_ativa = item.get("active")
                esta_inativo = flag_ativa is False or status_cofre in {"eol", "paused", "closed", "inactive"}
                esta_ativo = not esta_inativo and (
                    flag_ativa is True
                    or status_cofre == "active"
                    or (flag_ativa is None and not status_cofre)
                )
                if not esta_ativo or not item.get("strategy"):
                    continue
                cofres.append(item)
                if len(cofres) >= LIMITE_COFRES:
                    break
            print(f"📦 Cofres Base carregados: {len(cofres)}", flush=True)
            return cofres
        except Exception as e:
            print(f"⚠️ Erro carregando cofres: {e}", flush=True)
            time.sleep(2)
    return []


# ============================================================
# DETECTOR RÁPIDO DE RECOMPENSA & CÁLCULOS
# ============================================================

def obter_prioridade_gwei(lucro_antes_gorjeta_usd=0.0):
    gwei_min = max(0.0, GORJETA_GWEI)
    gwei_max = max(gwei_min, GORJETA_MAX_GWEI)
    if lucro_antes_gorjeta_usd >= 0.30:
        gwei_efetivo = gwei_max
    elif lucro_antes_gorjeta_usd >= 0.10:
        gwei_efetivo = round((gwei_min + gwei_max) / 2.0, 6)
    else:
        gwei_efetivo = gwei_min
    return Web3.to_wei(gwei_efetivo, "gwei"), gwei_efetivo


def obter_base_fee(w3):
    bloco = w3.eth.get_block("latest")
    base_fee = bloco.get("baseFeePerGas")
    return int(base_fee) if base_fee is not None else int(w3.eth.gas_price)


def calcular_custo_gas_usd(gas_estimado, max_fee_per_gas, preco_eth_usd):
    return ((gas_estimado * max_fee_per_gas) / 10**18) * preco_eth_usd


def obter_saldos_carteira(w3, endereco, contrato_weth):
    eth_wei = int(w3.eth.get_balance(endereco))
    try:
        weth_wei = int(contrato_weth.functions.balanceOf(endereco).call())
    except Exception:
        weth_wei = 0
    return eth_wei, weth_wei


def saldo_eth_usd(w3, endereco):
    return (float(w3.eth.get_balance(endereco)) / 10**18) * obter_preco_eth_usd()


def saldo_minimo_eth_wei():
    if _SALDO_MINIMO_ETH_ENV:
        return SALDO_MINIMO_ETH
    return Web3.to_wei(RESERVA_MINIMA_ETH_USD / max(obter_preco_eth_usd(), 1.0), "ether")


def obter_nonce_pendente(w3, endereco):
    with lock_nonce:
        return w3.eth.get_transaction_count(endereco, "pending")


def detector_tem_recompensa(contrato, executor):
    if contrato.functions.paused().call():
        return False, "PAUSADO", None

    recompensa_wei = int(contrato.functions.callReward().call({"from": executor}))
    if recompensa_wei <= 0:
        return False, "SEM_RECOMPENSA", None

    preco_eth = obter_preco_eth_usd()
    recompensa_bruta_usd = (recompensa_wei / 10**18) * preco_eth
    if recompensa_bruta_usd < MIN_RECOMPENSA_BRUTA_USD:
        return False, f"ABAIXO_MINIMO:${recompensa_bruta_usd:.4f}", None

    if recompensa_bruta_usd > MAX_RECOMPENSA_TETO_USD:
        return False, f"ACIMA_TETO:${recompensa_bruta_usd:.4f}", None

    recompensa_ajustada_usd = recompensa_bruta_usd * DESCONTO_SLIPPAGE_REAL
    return True, "OK", {
        "recompensa_bruta_usd": recompensa_bruta_usd,
        "recompensa_ajustada_usd": recompensa_ajustada_usd,
        "recompensa_wei": recompensa_wei,
        "preco_eth": preco_eth,
    }


def precheck_operacao(w3, contrato, executor, nome, strategy_address):
    try:
        if cofre_em_quarentena(nome, strategy_address):
            return False, "BLOQUEADO_QUARENTENA_SEM_LUCRO"

        ok_det, motivo_det, det = detector_tem_recompensa(contrato, executor)
        if not ok_det:
            return False, motivo_det

        try:
            contrato.functions.harvest().call({"from": executor})
        except Exception as e:
            return False, f"HARVEST_NAO_SIMULA: {e}"

        try:
            gas_estimado = int(contrato.functions.harvest().estimate_gas({"from": executor}) * 1.10)
        except Exception as e:
            return False, f"ESTIMATIVA_GAS_FALHOU: {e}"

        preco_eth = det["preco_eth"]
        recompensa_ajustada_usd = det["recompensa_ajustada_usd"]
        base_fee = obter_base_fee(w3)
        base_cap = int(base_fee * BASE_FEE_MULTIPLIER)

        custo_base_usd = calcular_custo_gas_usd(gas_estimado, base_cap, preco_eth)
        lucro_previo_usd = recompensa_ajustada_usd - custo_base_usd
        prioridade_wei, gwei_usado = obter_prioridade_gwei(lucro_previo_usd)
        max_fee = base_cap + prioridade_wei

        custo_total_operacao_usd = calcular_custo_gas_usd(gas_estimado, max_fee, preco_eth)
        if MAX_CUSTO_OPERACAO_USD > 0 and custo_total_operacao_usd > MAX_CUSTO_OPERACAO_USD:
            return False, f"GAS_ACIMA_LIMITE:${custo_total_operacao_usd:.4f}"

        lucro_estimado = recompensa_ajustada_usd - custo_total_operacao_usd
        if lucro_estimado < MARGEM_MINIMA_LUCRO_USD:
            return False, f"CALCULO_PERDENDO_OU_SEM_MARGEM:${lucro_estimado:.4f}"

        if lucro_estimado > MAX_LUCRO_ESTIMADO_USD:
            return False, f"LUCRO_ESTIMADO_ACIMA_MAX:${lucro_estimado:.4f}"

        if saldo_eth_usd(w3, executor) < (RESERVA_MINIMA_ETH_USD + custo_total_operacao_usd):
            return False, "RESERVA_ETH_INSUFICIENTE"

        return True, {
            "recompensa_usd": recompensa_ajustada_usd,
            "recompensa_bruta_usd": det["recompensa_bruta_usd"],
            "gas_estimado": gas_estimado,
            "custo_total_usd": custo_total_operacao_usd,
            "lucro_estimado": lucro_estimado,
            "gorjeta_gwei": gwei_usado,
            "max_fee": max_fee,
            "priority_fee": prioridade_wei,
            "preco_eth": preco_eth,
        }
    except Exception as e:
        return False, f"PRECHECK_ERRO: {e}"


# ============================================================
# EXECUÇÃO REAL & DRY-RUN
# ============================================================

def executar_harvest_real(w3, contrato, contrato_weth, executor):
    try:
        if contrato.functions.paused().call():
            return {"status": "BLOQUEADA", "motivo": "PAUSADO"}

        ok_det, motivo_det, det = detector_tem_recompensa(contrato, executor)
        if not ok_det:
            return {"status": "BLOQUEADA", "motivo": motivo_det}

        contrato.functions.harvest().call({"from": executor})
        gas_estimado = int(contrato.functions.harvest().estimate_gas({"from": executor}) * 1.10)

        preco_eth = det["preco_eth"]
        recompensa_ajustada_usd = det["recompensa_ajustada_usd"]
        base_fee = obter_base_fee(w3)
        base_cap = int(base_fee * BASE_FEE_MULTIPLIER)
        custo_base_usd = calcular_custo_gas_usd(gas_estimado, base_cap, preco_eth)
        prioridade_wei, gwei_usado = obter_prioridade_gwei(recompensa_ajustada_usd - custo_base_usd)
        max_fee = base_cap + prioridade_wei

        custo_total_usd = calcular_custo_gas_usd(gas_estimado, max_fee, preco_eth)
        lucro_liq_final = recompensa_ajustada_usd - custo_total_usd

        if (
            (MAX_CUSTO_OPERACAO_USD > 0 and custo_total_usd > MAX_CUSTO_OPERACAO_USD)
            or lucro_liq_final < MARGEM_MINIMA_LUCRO_USD
            or lucro_liq_final > MAX_LUCRO_ESTIMADO_USD
        ):
            return {"status": "BLOQUEADA", "motivo": f"TRAVA_CALCULO_NAO_EXECUTA:net=${lucro_liq_final:.4f}"}

        eth_antes_wei, weth_antes_wei = obter_saldos_carteira(w3, executor, contrato_weth)
        if eth_antes_wei < (gas_estimado * max_fee) + saldo_minimo_eth_wei():
            return {"status": "BLOQUEADA", "motivo": "SALDO_ETH_INSUFICIENTE"}

        nonce = obter_nonce_pendente(w3, executor)
        tx = contrato.functions.harvest().build_transaction({
            "from": executor,
            "nonce": nonce,
            "chainId": CHAIN_ID,
            "gas": gas_estimado,
            "maxFeePerGas": max_fee,
            "maxPriorityFeePerGas": prioridade_wei,
        })

        tx_hash = w3.eth.send_raw_transaction(
            w3.eth.account.sign_transaction(tx, PRIVATE_KEY).raw_transaction
        )
        tx_hash_hex = tx_hash.hex()
        print(f"🚀 TX ENVIADA: {tx_hash_hex} (gorjeta {gwei_usado} gwei)", flush=True)

        try:
            receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=TIMEOUT_TX_SEG)
        except Exception as e:
            return {"status": "PENDENTE", "tx": tx_hash_hex, "motivo": str(e)}

        if receipt.status != 1:
            return {"status": "REVERTIDA", "tx": tx_hash_hex}

        time.sleep(0.5)
        eth_depois_wei, weth_depois_wei = obter_saldos_carteira(w3, executor, contrato_weth)

        gas_used = int(receipt.gasUsed)
        effective_gas_price = int(getattr(receipt, "effectiveGasPrice", max_fee))
        gas_real_usd = ((gas_used * effective_gas_price) / 10**18) * preco_eth

        delta_eth_usd = ((eth_depois_wei - eth_antes_wei) / 10**18) * preco_eth
        delta_weth_usd = ((weth_depois_wei - weth_antes_wei) / 10**18) * preco_eth
        lucro_real_usd = delta_eth_usd + delta_weth_usd

        return {
            "status": "CONFIRMADA",
            "tx": tx_hash_hex,
            "gas_real_usd": gas_real_usd,
            "delta_weth_usd": delta_weth_usd,
            "lucro_real_usd": lucro_real_usd,
        }
    except Exception as e:
        return {"status": "ERRO", "motivo": str(e)}


def executar_dry_run(w3, contrato, executor):
    try:
        contrato.functions.harvest().call({"from": executor})
        return {"status": "SIMULADA"}
    except Exception as e:
        return {"status": "ERRO", "motivo": str(e)}


# ============================================================
# LOOP PRINCIPAL
# ============================================================

def executar_motor():
    global _indice_cofre

    print("==============================================", flush=True)
    print("🚀 BASE M2M ARENA", flush=True)
    print("🔴 EXECUÇÃO REAL ATIVA" if EXECUCAO_REAL_ATIVA else "🟢 MODO SIMULAÇÃO / SEGURO", flush=True)
    print("==============================================", flush=True)

    try:
        w3 = criar_web3()
        print(f"🔗 Conectado à Base | Chain ID: {w3.eth.chain_id}", flush=True)
    except Exception as e:
        registrar_status(f"ERRO RPC: {e}")
        print(f"❌ {e}", flush=True)
        return

    contrato_weth = w3.eth.contract(address=WETH_BASE_ADDR, abi=ABI_WETH)

    if EXECUCAO_REAL_ATIVA:
        try:
            conta = w3.eth.account.from_key(PRIVATE_KEY)
            executor = conta.address
            print(f"🔐 Carteira: {executor}", flush=True)
        except Exception as e:
            print(f"❌ Erro carteira: {e}", flush=True)
            return
    else:
        executor = Web3.to_checksum_address("0x000000000000000000000000000000000000dEaD")

    while True:
        resetar_dia_se_necessario()

        with lock_dados:
            if painel_dados["circuit_breaker"]:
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
        with lock_dados:
            painel_dados["ciclo_atual"] += 1
            ciclo = painel_dados["ciclo_atual"]
            painel_dados["status"] = f"Rodando ciclo {ciclo}..."

        total_cofres = len(cofres)
        inicio_idx = _indice_cofre % total_cofres
        cofres_ordenados = cofres[inicio_idx:] + cofres[:inicio_idx]
        lote_ciclo = cofres_ordenados[:LIMITE_COFRES_POR_CICLO]

        print(f"🔄 CICLO {ciclo} | Início idx {inicio_idx} | Lote {len(lote_ciclo)}/{total_cofres}", flush=True)

        for idx_lote, cofre in enumerate(lote_ciclo):
            resetar_dia_se_necessario()
            _indice_cofre = (inicio_idx + idx_lote + 1) % total_cofres

            with lock_dados:
                if painel_dados["circuit_breaker"]:
                    break

            if (time.time() - ciclo_inicio) >= TEMPO_MAXIMO_CICLO_SEG:
                print(f"⏱️ Tempo máximo de ciclo ({TEMPO_MAXIMO_CICLO_SEG}s) atingido; prosseguindo do idx {_indice_cofre}.", flush=True)
                break

            try:
                nome = cofre.get("name", "SEM_NOME")
                strategy_raw = cofre.get("strategy")
                if not strategy_raw:
                    continue

                strategy_address = Web3.to_checksum_address(strategy_raw)
                contrato = w3.eth.contract(address=strategy_address, abi=ABI_ESTRATEGIA)

                ok, dados = precheck_operacao(w3, contrato, executor, nome, strategy_address)
                if not ok:
                    continue

                recompensa_usd = dados["recompensa_usd"]
                lucro_estimado = dados["lucro_estimado"]
                custo_estimado = dados["custo_total_usd"]
                gwei_usado = dados["gorjeta_gwei"]

                print(
                    f"🎯 CANDIDATO {nome} | Reward aj. ${recompensa_usd:.4f} | "
                    f"Custo ${custo_estimado:.4f} ({gwei_usado} gwei) | Net est. ${lucro_estimado:.4f}",
                    flush=True,
                )

                with lock_dados:
                    perda_dia = painel_dados["perda_dia_usd"]

                if (perda_dia + custo_estimado) > MAX_PERDA_DIARIA_USD:
                    acionar_circuit_breaker("limite de perda diária atingido")
                    break

                if not EXECUCAO_REAL_ATIVA:
                    res_sim = executar_dry_run(w3, contrato, executor)
                    if res_sim["status"] == "SIMULADA":
                        with lock_dados:
                            painel_dados["total_tentativas"] += 1
                        registrar_operacao(
                            nome,
                            "SIMULADA",
                            lucro_estimado,
                            f"Reward aj. ${recompensa_usd:.4f} | Custo ${custo_estimado:.4f} ({gwei_usado} gwei)",
                            gas_real_usd=custo_estimado,
                        )
                    time.sleep(INTERVALO_ENTRE_OPS_SEG)
                    continue

                resultado = executar_harvest_real(w3, contrato, contrato_weth, executor)
                status = resultado["status"]

                if status == "PENDENTE":
                    registrar_operacao(nome, "PENDENTE", 0.0, resultado["tx"])
                    continue

                if status == "REVERTIDA":
                    with lock_dados:
                        painel_dados["derrotas"] += 1
                        painel_dados["reverts_consecutivos"] += 1
                        reverts_atuais = painel_dados["reverts_consecutivos"]
                    registrar_operacao(nome, "REVERTIDA", 0.0, resultado.get("tx", ""))
                    if reverts_atuais >= MAX_REVERTS_CONSECUTIVOS:
                        acionar_circuit_breaker(f"{reverts_atuais} reverts consecutivos")
                    continue

                if status != "CONFIRMADA":
                    continue

                gas_real_usd = resultado["gas_real_usd"]
                delta_weth_usd = resultado["delta_weth_usd"]
                lucro_real_usd = resultado["lucro_real_usd"]
                tx = resultado["tx"]

                if lucro_real_usd > 0:
                    with lock_dados:
                        painel_dados["total_tentativas"] += 1
                        painel_dados["gas_total_usd"] += gas_real_usd
                        painel_dados["reverts_consecutivos"] = 0
                        painel_dados["vitorias"] += 1
                        painel_dados["lucro_acumulado_usd"] += lucro_real_usd
                        painel_dados["lucro_acumulado_brl"] = painel_dados["lucro_acumulado_usd"] * COTACAO_BRL
                        painel_dados["fundo_30_usd"] = painel_dados["lucro_acumulado_usd"] * PERCENTUAL_FUNDO_INFRA
                        painel_dados["fundo_30_brl"] = painel_dados["fundo_30_usd"] * COTACAO_BRL
                        painel_dados["livre_70_usd"] = painel_dados["lucro_acumulado_usd"] * PERCENTUAL_LUCRO_LIVRE
                        painel_dados["livre_70_brl"] = painel_dados["livre_70_usd"] * COTACAO_BRL
                        perda_atual = painel_dados["perda_dia_usd"]

                    registrar_operacao(
                        nome,
                        "VITÓRIA REAL",
                        lucro_real_usd,
                        f"TX {tx} | WETH +${delta_weth_usd:.4f} | Gas ${gas_real_usd:.4f}",
                        gas_real_usd=gas_real_usd,
                    )
                else:
                    falhas_cnt, bloqueou_cofre = registrar_falha_sem_lucro(nome, strategy_address)
                    with lock_dados:
                        painel_dados["total_tentativas"] += 1
                        painel_dados["gas_total_usd"] += gas_real_usd
                        painel_dados["reverts_consecutivos"] = 0
                        painel_dados["sem_lucro"] += 1
                        painel_dados["perda_dia_usd"] += abs(lucro_real_usd)
                        perda_atual = painel_dados["perda_dia_usd"]

                    status_label = "BLOQUEADO_QUARENTENA" if bloqueou_cofre else "SEM LUCRO COMPROVADO"
                    registrar_operacao(
                        nome,
                        status_label,
                        lucro_real_usd,
                        f"TX {tx} | Falhas {falhas_cnt}/{MAX_FALHAS_SEM_LUCRO_COFRE} | WETH +${delta_weth_usd:.4f} | Gas ${gas_real_usd:.4f}",
                        gas_real_usd=gas_real_usd,
                    )

                if perda_atual >= MAX_PERDA_DIARIA_USD:
                    acionar_circuit_breaker("perda diária atingida após TX")
                    break

                time.sleep(INTERVALO_ENTRE_OPS_SEG)

            except Exception as e:
                print(f"⚠️ Cofre ignorado {cofre.get('name', 'SEM_NOME')}: {repr(e)}", flush=True)

            if INTERVALO_VARREDURA_SEG > 0:
                time.sleep(INTERVALO_VARREDURA_SEG)

        tempo_ciclo = time.time() - ciclo_inicio
        bloco_atual = w3.eth.block_number
        with lock_dados:
            painel_dados["tempo_ultimo_ciclo"] = round(tempo_ciclo, 2)
            painel_dados["bloco_atual"] = bloco_atual
            painel_dados["ultima_atualizacao"] = hora_brasilia_str()
            if not painel_dados["circuit_breaker"]:
                painel_dados["status"] = f"Ciclo {ciclo} concluído em {tempo_ciclo:.2f}s (Bloco #{bloco_atual})"

        print(f"🏁 CICLO {ciclo} concluído em {tempo_ciclo:.2f}s", flush=True)
        time.sleep(PAUSA_ENTRE_CICLOS_SEG)


# ============================================================
# PAINEL WEB & HTTP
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
.grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:14px; }
.card { background:#111722; border:1px solid #242c3b; border-radius:14px; padding:18px; }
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
<div class="sub" id="modo_sub">Carregando modo...</div>
<div class="status" id="status">Carregando...</div>
<div class="grid">
  <div class="card"><div class="label">Vitórias reais</div><div class="value good" id="vitorias">0</div></div>
  <div class="card"><div class="label">Sem lucro / Quarentena</div><div class="value warn" id="sem_lucro">0</div></div>
  <div class="card"><div class="label">Lucro líquido (USD)</div><div class="value good" id="lucro_usd">$0.0000</div></div>
  <div class="card"><div class="label">Gas total</div><div class="value" id="gas">$0.0000</div></div>
  <div class="card"><div class="label">Perda do dia</div><div class="value bad" id="perda">$0.0000</div></div>
  <div class="card"><div class="label">Circuit Breaker</div><div class="value" id="breaker">OFF</div></div>
  <div class="card"><div class="label">Cofres monitorados</div><div class="value" id="cofres">0</div></div>
</div>
<h3>Operações</h3>
<table>
<thead><tr><th>Hora</th><th>Cofre</th><th>Resultado</th><th>Lucro</th><th>Gas</th><th>Detalhes</th></tr></thead>
<tbody id="tabela"></tbody>
</table>
</div>
<script>
async function atualizar() {
  try {
    const r = await fetch("/api/status", {cache:"no-store"});
    const d = await r.json();
    document.getElementById("modo_sub").innerText = (d.modo_operacao || "") + " | Bloco #" + (d.bloco_atual || 0) + " | Ciclo #" + (d.ciclo_atual || 0);
    document.getElementById("status").innerText = d.status;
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
      for (const val of [
        op.hora,
        op.cofre,
        op.resultado,
        "$" + Number(op.lucro_usd || 0).toFixed(4),
        "$" + Number(op.gas_usd || 0).toFixed(4),
        op.detalhes
      ]) {
        const td = document.createElement("td");
        td.textContent = String(val ?? "");
        tr.appendChild(td);
      }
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
</html>"""


class PainelHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        return

    def do_GET(self):
        caminho = self.path.split("?", 1)[0]
        if caminho == "/health":
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"OK")
            return

        if caminho == "/api/status":
            with lock_dados:
                dados = dict(painel_dados)
                dados["cofres_auditados_estado"] = {}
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
    porta = int(os.getenv("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", porta), PainelHandler)
    print("==============================================", flush=True)
    print(f"🌐 PAINEL WEB ATIVO na porta {porta}", flush=True)
    print("==============================================", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    thread_web = threading.Thread(target=iniciar_servidor_web, daemon=True)
    thread_web.start()
    executar_motor()
