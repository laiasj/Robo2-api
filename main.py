import os
import time
import json
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone, timedelta

import requests
from web3 import Web3


# ============================================================
# BASE M2M ARENA — PRODUÇÃO COM ETH EM TEMPO REAL E TRAVAS
# ============================================================

CHAIN_ID = 8453
NOME_REDE = "Base"

# ------------------------------------------------------------
# MODO DE OPERAÇÃO
# ------------------------------------------------------------

MODO_REAL = os.getenv("MODO_REAL", "false").strip().lower() == "true"
CONFIRMAR_REAL = os.getenv("CONFIRMAR_REAL", "false").strip().lower() == "true"
PRIVATE_KEY = os.getenv("PRIVATE_KEY", "").strip()

MODO_ATIVO_ONCHAIN = bool(MODO_REAL and CONFIRMAR_REAL and PRIVATE_KEY)

# ------------------------------------------------------------
# PARÂMETROS FINANCEIROS E FILTROS
# ------------------------------------------------------------

COTACAO_BRL = float(os.getenv("COTACAO_BRL", "5.80"))
MARGEM_MINIMA_LUCRO_USD = float(os.getenv("MARGEM_MINIMA_LUCRO_USD", "0.30"))
MAX_LUCRO_ESTIMADO_USD = float(os.getenv("MAX_LUCRO_ESTIMADO_USD", "1.50"))
MAX_CUSTO_OPERACAO_USD = float(os.getenv("MAX_CUSTO_OPERACAO_USD", "0.0"))
DESCONTO_SLIPPAGE_REAL = float(os.getenv("DESCONTO_SLIPPAGE_REAL", "0.70"))
MAX_PERDA_DIARIA_USD = float(os.getenv("MAX_PERDA_DIARIA_USD", "0.50"))
RESERVA_MINIMA_ETH_USD = float(os.getenv("RESERVA_MINIMA_ETH_USD", "2.00"))

# ------------------------------------------------------------
# GORJETA EM GWEI (0.002 A 0.01 GWEI)
# ------------------------------------------------------------

GORJETA_GWEI = float(os.getenv("GORJETA_GWEI", "0.002"))
GORJETA_MAX_GWEI = float(os.getenv("GORJETA_MAX_GWEI", "0.01"))

# ------------------------------------------------------------
# QUARENTENA NUMÉRICA PERSISTENTE
# ------------------------------------------------------------

MAX_FALHAS_SEM_LUCRO_COFRE = int(os.getenv("MAX_FALHAS_SEM_LUCRO_COFRE", "2"))
BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS = int(os.getenv("BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS", "180"))
ARQUIVO_QUARENTENA = os.getenv("ARQUIVO_QUARENTENA", "quarentena_cofres.json").strip()

# ------------------------------------------------------------
# COFRES CONFIÁVEIS (10 CONFIRMAÇÕES BOAS)
# ------------------------------------------------------------

APENAS_COFRES_CONFIAVEIS = os.getenv("APENAS_COFRES_CONFIAVEIS", "false").strip().lower() == "true"
CONFIRMACOES_PARA_CONFIAR = int(os.getenv("CONFIRMACOES_PARA_CONFIAR", "10"))
ARQUIVO_COFRES_CONFIAVEIS = os.getenv("ARQUIVO_COFRES_CONFIAVEIS", "cofres_confiaveis.json").strip()
COFRES_CONFIAVEIS_INICIAIS = set()

# ------------------------------------------------------------
# RATEIO CONTÁBIL
# ------------------------------------------------------------

PERCENTUAL_FUNDO_INFRA = 0.30
PERCENTUAL_LUCRO_LIVRE = 0.70

# ------------------------------------------------------------
# VELOCIDADE, RPC E SERVIDOR
# ------------------------------------------------------------

PORTA = int(os.getenv("PORT", "10000"))
INTERVALO_ENTRE_OPS_SEG = float(os.getenv("INTERVALO_ENTRE_OPS_SEG", "1.0"))
PAUSA_ENTRE_CICLOS_SEG = float(os.getenv("PAUSA_ENTRE_CICLOS_SEG", "1.0"))
INTERVALO_VARREDURA_SEG = float(os.getenv("INTERVALO_VARREDURA_SEG", "0.05"))
LIMITE_COFRES_POR_CICLO = int(os.getenv("LIMITE_COFRES_POR_CICLO", "134"))
LIMITE_COFRES = int(os.getenv("LIMITE_COFRES", "500"))
TIMEOUT_RPC_SEG = float(os.getenv("TIMEOUT_RPC_SEG", "6.0"))
TIMEOUT_TX_SEG = int(os.getenv("TIMEOUT_TX_SEG", "45"))

RPC_BASE = os.getenv("RPC_BASE", "https://mainnet.base.org").strip()
BEEFY_URL = os.getenv("BEEFY_URL", "https://api.beefy.finance/vaults/base").strip()

# ------------------------------------------------------------
# PREÇO DO ETH EM TEMPO REAL
# ------------------------------------------------------------

PRICE_SOURCE = os.getenv("PRICE_SOURCE", "coinbase").strip().lower()
PRECO_ETH_USD = float(os.getenv("PRECO_ETH_USD", "1666.89"))
INTERVALO_PRECO_SEG = int(os.getenv("INTERVALO_PRECO_SEG", "60"))

# ------------------------------------------------------------
# ENDEREÇOS E ABIS
# ------------------------------------------------------------

WETH_BASE_ADDR = Web3.to_checksum_address("0x4200000000000000000000000000000000000006")
ENDERECO_SIMULADOR = Web3.to_checksum_address("0x000000000000000000000000000000000000dEaD")

_SALDO_MINIMO_ETH_ENV = os.getenv("SALDO_MINIMO_ETH", "").strip()
SALDO_MINIMO_ETH_FIXO_WEI = (
    Web3.to_wei(float(_SALDO_MINIMO_ETH_ENV), "ether") if _SALDO_MINIMO_ETH_ENV else None
)

FUSO_BRASILIA = timezone(timedelta(hours=-3))


def agora_brasilia():
    return datetime.now(FUSO_BRASILIA)


def hora_brasilia_str(formato="%H:%M:%S"):
    return agora_brasilia().strftime(formato)


def usd_brl(valor_usd):
    return round(float(valor_usd) * COTACAO_BRL, 2)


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
# ESTADO DO PAINEL E CONTROLES
# ============================================================

painel_dados = {
    "status": "Iniciando motor com ETH em tempo real...",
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
}

lock_dados = threading.Lock()
lock_nonce = threading.Lock()
lock_quarentena = threading.Lock()
lock_confiaveis = threading.Lock()

_preco_eth_cache = {
    "valor": PRECO_ETH_USD,
    "timestamp": 0.0,
}

_dia_ativo_brt = hora_brasilia_str("%Y-%m-%d")
_estado_quarentena = {}
_cofres_confiaveis = set()
_contagem_confirmacoes_boas = {}


def carregar_quarentena_disco():
    global _estado_quarentena
    with lock_quarentena:
        try:
            if os.path.exists(ARQUIVO_QUARENTENA):
                with open(ARQUIVO_QUARENTENA, "r", encoding="utf-8") as f:
                    dados = json.load(f)
                    if isinstance(dados, dict):
                        _estado_quarentena = dados
        except Exception as e:
            print(f"⚠️ Aviso ao carregar quarentena: {e}", flush=True)
            _estado_quarentena = {}


def salvar_quarentena_disco():
    with lock_quarentena:
        try:
            with open(ARQUIVO_QUARENTENA, "w", encoding="utf-8") as f:
                json.dump(_estado_quarentena, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"⚠️ Aviso ao salvar quarentena: {e}", flush=True)


def cofre_esta_em_quarentena(endereco_estrategia):
    chave = endereco_estrategia.lower()
    agora = time.time()
    with lock_quarentena:
        item = _estado_quarentena.get(chave)
        if not item:
            return False, 0
        bloqueado_ate = float(item.get("bloqueado_ate", 0.0))
        if bloqueado_ate > agora:
            restante_min = int((bloqueado_ate - agora) // 60) + 1
            return True, restante_min
        if bloqueado_ate > 0:
            item["bloqueado_ate"] = 0.0
            item["falhas_sem_lucro"] = 0
        return False, 0


def registrar_falha_sem_lucro_cofre(endereco_estrategia, nome_cofre):
    chave = endereco_estrategia.lower()
    agora = time.time()
    with lock_quarentena:
        item = _estado_quarentena.get(chave, {"nome": nome_cofre, "falhas_sem_lucro": 0, "bloqueado_ate": 0.0})
        item["nome"] = nome_cofre
        item["falhas_sem_lucro"] = int(item.get("falhas_sem_lucro", 0)) + 1
        bloqueou = False
        if item["falhas_sem_lucro"] >= MAX_FALHAS_SEM_LUCRO_COFRE:
            item["bloqueado_ate"] = agora + (BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS * 60)
            bloqueou = True
    salvar_quarentena_disco()
    return bloqueou, item["falhas_sem_lucro"]


def limpar_falhas_cofre(endereco_estrategia):
    chave = endereco_estrategia.lower()
    with lock_quarentena:
        if chave in _estado_quarentena:
            _estado_quarentena[chave]["falhas_sem_lucro"] = 0
            _estado_quarentena[chave]["bloqueado_ate"] = 0.0
    salvar_quarentena_disco()


def carregar_cofres_confiaveis():
    global _cofres_confiaveis
    base = {x.strip().lower() for x in COFRES_CONFIAVEIS_INICIAIS if x.strip()}
    try:
        if os.path.exists(ARQUIVO_COFRES_CONFIAVEIS):
            with open(ARQUIVO_COFRES_CONFIAVEIS, "r", encoding="utf-8") as f:
                dados = json.load(f)
                if isinstance(dados, list):
                    base.update(str(x).strip().lower() for x in dados if str(x).strip())
    except Exception as e:
        print(f"⚠️ Aviso ao carregar cofres confiáveis: {e}", flush=True)
    with lock_confiaveis:
        _cofres_confiaveis = base


def salvar_cofres_confiaveis():
    with lock_confiaveis:
        lista = sorted(_cofres_confiaveis)
    try:
        with open(ARQUIVO_COFRES_CONFIAVEIS, "w", encoding="utf-8") as f:
            json.dump(lista, f, indent=2)
    except Exception as e:
        print(f"⚠️ Aviso ao salvar cofres confiáveis: {e}", flush=True)


def cofre_e_confiavel(endereco_estrategia):
    chave = endereco_estrategia.strip().lower()
    with lock_confiaveis:
        return chave in _cofres_confiaveis


def registrar_confirmacao_confiavel(endereco_estrategia, nome_cofre=""):
    chave = endereco_estrategia.strip().lower()
    promoveu = False
    with lock_confiaveis:
        qtd = _contagem_confirmacoes_boas.get(chave, 0) + 1
        _contagem_confirmacoes_boas[chave] = qtd
        if qtd >= CONFIRMACOES_PARA_CONFIAR and chave not in _cofres_confiaveis:
            _cofres_confiaveis.add(chave)
            promoveu = True
    if promoveu:
        salvar_cofres_confiaveis()
        print(
            f"⭐ COFRE CONFIÁVEL ({CONFIRMACOES_PARA_CONFIAR} confirmações): {nome_cofre} ({chave})",
            flush=True,
        )
    return promoveu


# ============================================================
# UTILITÁRIOS E PREÇO DO ETH EM TEMPO REAL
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
        _dia_ativo_brt = hoje
        print("🌅 Novo dia BRT: limites diários resetados.", flush=True)


def acionar_circuit_breaker(motivo):
    with lock_dados:
        painel_dados["circuit_breaker"] = True
        painel_dados["status"] = f"🛑 CIRCUIT BREAKER: {motivo}"
        painel_dados["ultima_atualizacao"] = hora_brasilia_str()
    print(f"🛑 CIRCUIT BREAKER ATIVADO: {motivo}", flush=True)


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

        return _preco_eth_cache["valor"]

    except Exception as e:
        print(f"⚠️ Falha preço ETH (mantendo cache/fallback): {e}", flush=True)
        return _preco_eth_cache["valor"]


# ============================================================
# RPC E COFRES
# ============================================================

def criar_web3():
    provider = Web3.HTTPProvider(RPC_BASE, request_kwargs={"timeout": TIMEOUT_RPC_SEG})
    w3 = Web3(provider)
    if not w3.is_connected():
        raise RuntimeError("Não foi possível conectar à Base.")
    chain_id = int(w3.eth.chain_id)
    if chain_id != CHAIN_ID:
        raise RuntimeError(f"Chain ID incorreto: {chain_id}")
    with lock_dados:
        painel_dados["conexao_base"] = True
    return w3


def carregar_cofres_base():
    for tentativa in range(1, 4):
        try:
            print(f"🔎 Beefy Base: consulta {tentativa}/3...", flush=True)
            r = requests.get(BEEFY_URL, timeout=15)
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
            print(f"📦 Cofres Base carregados: {len(cofres)}", flush=True)
            return cofres
        except Exception as e:
            print(f"⚠️ Erro carregando cofres: {e}", flush=True)
            time.sleep(2)
    return []


# ============================================================
# GORJETA, GÁS E SALDOS (ETH + WETH)
# ============================================================

def obter_prioridade_gwei(lucro_estimado_usd=0.0):
    g_min = max(0.0, GORJETA_GWEI)
    g_max = max(g_min, GORJETA_MAX_GWEI)
    if lucro_estimado_usd >= 0.60:
        g_escolhido = g_max
    elif lucro_estimado_usd >= 0.25:
        g_escolhido = g_min + ((g_max - g_min) * 0.5)
    else:
        g_escolhido = g_min
    return Web3.to_wei(g_escolhido, "gwei"), g_escolhido


def calcular_gorjeta_gwei_usd(gas_estimado, prioridade_wei, preco_eth_usd):
    gorjeta_eth = (gas_estimado * prioridade_wei) / 10**18
    return gorjeta_eth * preco_eth_usd


def obter_base_fee(w3):
    bloco = w3.eth.get_block("latest")
    base_fee = bloco.get("baseFeePerGas")
    if base_fee is None:
        return int(w3.eth.gas_price)
    return int(base_fee)


def calcular_custo_gas_usd(gas_estimado, max_fee_per_gas, preco_eth_usd):
    custo_wei = gas_estimado * max_fee_per_gas
    return (custo_wei / 10**18) * preco_eth_usd


def saldo_eth_usd(w3, endereco, preco_eth=None):
    saldo_wei = w3.eth.get_balance(endereco)
    preco = preco_eth if preco_eth is not None else obter_preco_eth_usd()
    return (saldo_wei / 10**18) * preco


def saldo_minimo_eth_wei(preco_eth=None):
    if SALDO_MINIMO_ETH_FIXO_WEI is not None:
        return SALDO_MINIMO_ETH_FIXO_WEI
    preco = max(preco_eth if preco_eth is not None else obter_preco_eth_usd(), 1.0)
    return Web3.to_wei(RESERVA_MINIMA_ETH_USD / preco, "ether")


def ler_saldos_eth_weth_wei(w3, endereco, contrato_weth):
    eth_wei = int(w3.eth.get_balance(endereco))
    try:
        weth_wei = int(contrato_weth.functions.balanceOf(endereco).call())
    except Exception:
        weth_wei = 0
    return eth_wei, weth_wei


def obter_nonce_pendente(w3, endereco):
    with lock_nonce:
        return w3.eth.get_transaction_count(endereco, "pending")


# ============================================================
# DETECTOR E PRÉ-CHECAGEM (TRAVA DE CÁLCULO E TETO)
# ============================================================

def obter_call_reward_usd(contrato, executor, preco_eth):
    try:
        recompensa_wei = int(contrato.functions.callReward().call({"from": executor}))
        recompensa_usd = (recompensa_wei / 10**18) * preco_eth
        return recompensa_usd, recompensa_wei
    except Exception as e:
        raise RuntimeError(f"callReward falhou: {e}")


def precheck_operacao(w3, contrato, executor, strategy_address):
    em_quarentena, min_restantes = cofre_esta_em_quarentena(strategy_address)
    if em_quarentena:
        return False, f"BLOQUEADO_QUARENTENA_SEM_LUCRO ({min_restantes} min)"

    try:
        if contrato.functions.paused().call():
            return False, "PAUSADO"

        preco_eth = obter_preco_eth_usd()
        recompensa_usd, recompensa_wei = obter_call_reward_usd(contrato, executor, preco_eth)
        if recompensa_usd <= 0:
            return False, "SEM_RECOMPENSA"

        recompensa_ajustada_usd = recompensa_usd * DESCONTO_SLIPPAGE_REAL

        try:
            contrato.functions.harvest().call({"from": executor})
        except Exception as e:
            return False, f"HARVEST_NAO_SIMULA: {e}"

        try:
            gas_estimado = int(contrato.functions.harvest().estimate_gas({"from": executor}) * 1.10)
        except Exception as e:
            return False, f"ESTIMATIVA_GAS_FALHOU: {e}"

        base_fee = obter_base_fee(w3)
        prioridade_wei, gwei_usado = obter_prioridade_gwei(recompensa_ajustada_usd)
        max_fee = (base_fee * 2) + prioridade_wei

        custo_gas_usd = calcular_custo_gas_usd(gas_estimado, max_fee, preco_eth)
        gorjeta_usd = calcular_gorjeta_gwei_usd(gas_estimado, prioridade_wei, preco_eth)
        custo_total_usd = custo_gas_usd

        if MAX_CUSTO_OPERACAO_USD > 0 and custo_total_usd > MAX_CUSTO_OPERACAO_USD:
            return False, f"GAS_ACIMA_LIMITE (${custo_total_usd:.4f})"

        lucro_estimado = recompensa_ajustada_usd - custo_total_usd

        if lucro_estimado < MARGEM_MINIMA_LUCRO_USD:
            return False, f"CALCULO_PERDENDO_OU_SEM_MARGEM (${lucro_estimado:.4f} < ${MARGEM_MINIMA_LUCRO_USD:.2f})"

        if lucro_estimado > MAX_LUCRO_ESTIMADO_USD:
            return False, f"LUCRO_ESTIMADO_SUSPEITO_ALTO (${lucro_estimado:.4f} > ${MAX_LUCRO_ESTIMADO_USD:.2f})"

        saldo_atual_usd = saldo_eth_usd(w3, executor, preco_eth)
        if saldo_atual_usd < (RESERVA_MINIMA_ETH_USD + custo_total_usd):
            return False, "RESERVA_ETH_INSUFICIENTE"

        return True, {
            "recompensa_usd": recompensa_ajustada_usd,
            "recompensa_bruta_usd": recompensa_usd,
            "recompensa_wei": recompensa_wei,
            "gas_estimado": gas_estimado,
            "custo_gas_usd": custo_gas_usd,
            "gorjeta_usd": gorjeta_usd,
            "gorjeta_gwei": gwei_usado,
            "custo_total_usd": custo_total_usd,
            "lucro_estimado": lucro_estimado,
            "max_fee": max_fee,
            "priority_fee": prioridade_wei,
            "preco_eth": preco_eth,
        }

    except Exception as e:
        return False, f"PRECHECK_ERRO: {e}"


# ============================================================
# EXECUÇÃO REAL E DRY-RUN
# ============================================================

def executar_harvest_real(w3, contrato, contrato_weth, executor, strategy_address):
    em_quarentena, min_restantes = cofre_esta_em_quarentena(strategy_address)
    if em_quarentena:
        return {"status": "BLOQUEADA", "motivo": f"QUARENTENA_{min_restantes}MIN"}

    try:
        if contrato.functions.paused().call():
            return {"status": "BLOQUEADA", "motivo": "PAUSADO"}

        preco_eth = obter_preco_eth_usd()
        recompensa_usd, _ = obter_call_reward_usd(contrato, executor, preco_eth)
        recompensa_ajustada_usd = recompensa_usd * DESCONTO_SLIPPAGE_REAL

        contrato.functions.harvest().call({"from": executor})
        gas_estimado = int(contrato.functions.harvest().estimate_gas({"from": executor}) * 1.10)

        base_fee = obter_base_fee(w3)
        prioridade_wei, gwei_usado = obter_prioridade_gwei(recompensa_ajustada_usd)
        max_fee = (base_fee * 2) + prioridade_wei

        custo_total_usd = calcular_custo_gas_usd(gas_estimado, max_fee, preco_eth)
        lucro_liq_final = recompensa_ajustada_usd - custo_total_usd

        if (
            (MAX_CUSTO_OPERACAO_USD > 0 and custo_total_usd > MAX_CUSTO_OPERACAO_USD)
            or lucro_liq_final < MARGEM_MINIMA_LUCRO_USD
            or lucro_liq_final > MAX_LUCRO_ESTIMADO_USD
        ):
            return {
                "status": "BLOQUEADA",
                "motivo": f"TRAVA_CALCULO_NAO_EXECUTA (net=${lucro_liq_final:.4f})",
            }

        eth_antes_wei, weth_antes_wei = ler_saldos_eth_weth_wei(w3, executor, contrato_weth)
        custo_maximo_wei = gas_estimado * max_fee

        if eth_antes_wei < (custo_maximo_wei + saldo_minimo_eth_wei(preco_eth)):
            return {"status": "BLOQUEADA", "motivo": "SALDO_ETH_INSUFICIENTE"}

        nonce = obter_nonce_pendente(w3, executor)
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

        tx_hash = w3.eth.send_raw_transaction(
            w3.eth.account.sign_transaction(tx, PRIVATE_KEY).raw_transaction
        )
        tx_hash_hex = tx_hash.hex()
        print(f"🚀 TX ENVIADA: {tx_hash_hex} ({gwei_usado:.4f} gwei)", flush=True)

        try:
            receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=TIMEOUT_TX_SEG)
        except Exception as e:
            return {"status": "PENDENTE", "tx": tx_hash_hex, "motivo": str(e)}

        if receipt.status != 1:
            return {"status": "REVERTIDA", "tx": tx_hash_hex}

        eth_depois_wei, weth_depois_wei = ler_saldos_eth_weth_wei(w3, executor, contrato_weth)

        delta_eth_usd = ((eth_depois_wei - eth_antes_wei) / 10**18) * preco_eth
        delta_weth_usd = ((weth_depois_wei - weth_antes_wei) / 10**18) * preco_eth
        lucro_real_usd = delta_eth_usd + delta_weth_usd

        gas_used = int(receipt.gasUsed)
        effective_gas_price = int(getattr(receipt, "effectiveGasPrice", max_fee))
        gas_real_usd = ((gas_used * effective_gas_price) / 10**18) * preco_eth

        return {
            "status": "CONFIRMADA",
            "tx": tx_hash_hex,
            "gas_real_usd": gas_real_usd,
            "delta_eth_usd": delta_eth_usd,
            "delta_weth_usd": delta_weth_usd,
            "lucro_real_usd": lucro_real_usd,
            "block": receipt.blockNumber,
        }

    except Exception as e:
        return {"status": "ERRO", "motivo": str(e)}


def executar_dry_run(contrato, executor):
    try:
        contrato.functions.harvest().call({"from": executor})
        return {"status": "SIMULADA"}
    except Exception as e:
        return {"status": "ERRO", "motivo": str(e)}


# ============================================================
# MOTOR PRINCIPAL
# ============================================================

def executar_motor():
    carregar_quarentena_disco()
    carregar_cofres_confiaveis()

    print("=" * 56, flush=True)
    print("🚀 BASE M2M ARENA — ETH EM TEMPO REAL", flush=True)
    print("🔴 MODO REAL ON-CHAIN BLINDADO" if MODO_ATIVO_ONCHAIN else "🟢 DRY-RUN BLINDADO", flush=True)
    print("=" * 56, flush=True)

    try:
        w3 = criar_web3()
        preco_inicial = obter_preco_eth_usd()
        print(f"🌐 RPC: {RPC_BASE}", flush=True)
        print(f"🔗 Conectado à Base: {w3.is_connected()} | Chain ID: {w3.eth.chain_id}", flush=True)
        print(f"💲 Preço ETH inicial: US${preco_inicial:.2f}", flush=True)
    except Exception as e:
        registrar_status(f"ERRO RPC: {e}")
        print(f"❌ {e}", flush=True)
        return

    contrato_weth = w3.eth.contract(address=WETH_BASE_ADDR, abi=ABI_WETH)

    if MODO_ATIVO_ONCHAIN:
        try:
            conta = w3.eth.account.from_key(PRIVATE_KEY)
            executor = conta.address
            saldo = w3.eth.get_balance(executor)
            print(f"🔐 Carteira: {executor}", flush=True)
            print(f"💰 Saldo ETH: {saldo / 10**18:.8f}", flush=True)
        except Exception as e:
            print(f"❌ Erro carteira: {e}", flush=True)
            return
    else:
        executor = ENDERECO_SIMULADOR

    while True:
        resetar_dia_se_necessario()
        obter_preco_eth_usd()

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
            painel_dados["status"] = f"Varrendo ciclo {ciclo}..."

        print(f"🔄 CICLO {ciclo} | {len(cofres)} cofres", flush=True)

        for cofre in cofres[:LIMITE_COFRES_POR_CICLO]:
            resetar_dia_se_necessario()
            with lock_dados:
                if painel_dados["circuit_breaker"]:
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

            if APENAS_COFRES_CONFIAVEIS and not cofre_e_confiavel(strategy_address):
                print(f"🔒 {nome}: fora da lista de cofres confiáveis", flush=True)
                if INTERVALO_VARREDURA_SEG > 0:
                    time.sleep(INTERVALO_VARREDURA_SEG)
                continue

            try:
                contrato = w3.eth.contract(address=strategy_address, abi=ABI_ESTRATEGIA)
                ok, dados = precheck_operacao(w3, contrato, executor, strategy_address)

                if not ok:
                    print(f"⏭️ {nome}: {dados}", flush=True)
                    if INTERVALO_VARREDURA_SEG > 0:
                        time.sleep(INTERVALO_VARREDURA_SEG)
                    continue

                recompensa_usd = dados["recompensa_usd"]
                lucro_estimado = dados["lucro_estimado"]
                custo_estimado = dados["custo_total_usd"]
                gwei_usado = dados["gorjeta_gwei"]

                print(
                    f"🎯 CANDIDATO {nome} | Reward aj. ${recompensa_usd:.4f} | "
                    f"Custo tot. ${custo_estimado:.4f} ({gwei_usado:.4f} gwei) | "
                    f"Net est. ${lucro_estimado:.4f}",
                    flush=True,
                )

                with lock_dados:
                    perda_dia = painel_dados["perda_dia_usd"]

                if (perda_dia + custo_estimado) > MAX_PERDA_DIARIA_USD:
                    acionar_circuit_breaker("limite de perda diária atingido")
                    break

                if not MODO_ATIVO_ONCHAIN:
                    resultado = executar_dry_run(contrato, executor)
                    if resultado["status"] == "SIMULADA":
                        with lock_dados:
                            painel_dados["total_tentativas"] += 1
                            painel_dados["operacoes_dia"] += 1
                        registrar_log_operacao(
                            nome,
                            "SIMULADA",
                            lucro_estimado,
                            f"Reward ${recompensa_usd:.4f} | Custo ${custo_estimado:.4f} ({gwei_usado:.4f} gwei)",
                        )
                    else:
                        print(f"⚠️ Dry-run falhou {nome}: {resultado.get('motivo')}", flush=True)

                    time.sleep(INTERVALO_ENTRE_OPS_SEG)
                    continue

                resultado = executar_harvest_real(
                    w3, contrato, contrato_weth, executor, strategy_address
                )
                status = resultado["status"]

                if status == "BLOQUEADA":
                    print(f"🛡️ {nome} bloqueada: {resultado.get('motivo')}", flush=True)
                    continue

                if status == "PENDENTE":
                    print(f"🟡 TX PENDENTE {nome} | {resultado['tx']}", flush=True)
                    registrar_log_operacao(nome, "PENDENTE", 0.0, resultado["tx"])
                    continue

                if status == "REVERTIDA":
                    with lock_dados:
                        painel_dados["derrotas"] += 1
                        painel_dados["reverts_consecutivos"] += 1
                        painel_dados["operacoes_dia"] += 1
                        reverts_seq = painel_dados["reverts_consecutivos"]

                    print(f"🔴 [REVERTIDA] {nome} | TX {resultado.get('tx')}", flush=True)
                    registrar_log_operacao(nome, "REVERTIDA", 0.0, resultado.get("tx", ""))
                    if reverts_seq >= 4:
                        acionar_circuit_breaker("4 reverts consecutivos")
                        break
                    continue

                if status != "CONFIRMADA":
                    print(f"⚠️ Falha {nome}: {resultado.get('motivo')}", flush=True)
                    continue

                gas_real_usd = resultado["gas_real_usd"]
                delta_weth_usd = resultado["delta_weth_usd"]
                lucro_real_usd = resultado["lucro_real_usd"]
                tx = resultado["tx"]

                with lock_dados:
                    painel_dados["total_tentativas"] += 1
                    painel_dados["operacoes_dia"] += 1
                    painel_dados["gas_total_usd"] += gas_real_usd
                    painel_dados["reverts_consecutivos"] = 0

                if lucro_real_usd > 0:
                    limpar_falhas_cofre(strategy_address)
                    registrar_confirmacao_confiavel(strategy_address, nome)
                    with lock_dados:
                        painel_dados["vitorias"] += 1
                        painel_dados["lucro_acumulado_usd"] += lucro_real_usd
                        painel_dados["lucro_acumulado_brl"] = usd_brl(painel_dados["lucro_acumulado_usd"])
                        painel_dados["fundo_30_usd"] = painel_dados["lucro_acumulado_usd"] * PERCENTUAL_FUNDO_INFRA
                        painel_dados["fundo_30_brl"] = usd_brl(painel_dados["fundo_30_usd"])
                        painel_dados["livre_70_usd"] = painel_dados["lucro_acumulado_usd"] * PERCENTUAL_LUCRO_LIVRE
                        painel_dados["livre_70_brl"] = usd_brl(painel_dados["livre_70_usd"])

                    print(
                        f"✅ [VITÓRIA REAL] {nome} | WETH +${delta_weth_usd:.4f} | "
                        f"Gas ${gas_real_usd:.4f} | Net REAL +${lucro_real_usd:.4f}",
                        flush=True,
                    )
                    registrar_log_operacao(
                        nome,
                        "VITÓRIA REAL",
                        lucro_real_usd,
                        f"TX {tx} | WETH +${delta_weth_usd:.4f} | Gas ${gas_real_usd:.4f}",
                    )
                else:
                    bloqueou, qtd_falhas = registrar_falha_sem_lucro_cofre(strategy_address, nome)
                    perda_real_usd = abs(lucro_real_usd)
                    with lock_dados:
                        painel_dados["sem_lucro"] += 1
                        painel_dados["perda_dia_usd"] += perda_real_usd
                        perda_atual = painel_dados["perda_dia_usd"]

                    msg_extra = (
                        f" | QUARENTENA {BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS}m ({qtd_falhas}x)"
                        if bloqueou
                        else f" | Falha {qtd_falhas}/{MAX_FALHAS_SEM_LUCRO_COFRE}"
                    )
                    print(
                        f"🛑 [SEM LUCRO COMPROVADO] {nome} | WETH +${delta_weth_usd:.4f} | "
                        f"Gas ${gas_real_usd:.4f} | Net REAL ${lucro_real_usd:.4f}{msg_extra}",
                        flush=True,
                    )
                    registrar_log_operacao(
                        nome,
                        "SEM LUCRO COMPROVADO",
                        lucro_real_usd,
                        f"TX {tx} | Gas ${gas_real_usd:.4f}{msg_extra}",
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
            bloco_atual = painel_dados["bloco_atual"]

        with lock_dados:
            painel_dados["tempo_ultimo_ciclo"] = round(tempo_ciclo, 2)
            painel_dados["bloco_atual"] = bloco_atual
            painel_dados["ultima_atualizacao"] = hora_brasilia_str()

        print(f"🏁 CICLO {ciclo} concluído em {tempo_ciclo:.2f}s", flush=True)
        time.sleep(PAUSA_ENTRE_CICLOS_SEG)


# ============================================================
# PAINEL WEB E SERVIDOR HTTP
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
h1 { margin-bottom:4px; }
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
  <div class="sub">Painel de execução, ETH em tempo real e proteção financeira</div>
  <div class="status" id="status">Carregando...</div>
  <div class="grid">
    <div class="card"><div class="label">ETH (USD)</div><div class="value" id="eth_usd">$0.00</div></div>
    <div class="card"><div class="label">Vitórias reais</div><div class="value good" id="vitorias">0</div></div>
    <div class="card"><div class="label">Sem lucro comprovado</div><div class="value warn" id="sem_lucro">0</div></div>
    <div class="card"><div class="label">Lucro líquido (USD)</div><div class="value good" id="lucro_usd">$0.0000</div></div>
    <div class="card"><div class="label">Gas total</div><div class="value" id="gas">$0.0000</div></div>
    <div class="card"><div class="label">Perda do dia</div><div class="value bad" id="perda">$0.0000</div></div>
    <div class="card"><div class="label">Circuit Breaker</div><div class="value" id="breaker">OFF</div></div>
    <div class="card"><div class="label">Cofres monitorados</div><div class="value" id="cofres">0</div></div>
  </div>
  <h3>Operações</h3>
  <table>
    <thead>
      <tr>
        <th>Hora</th>
        <th>Cofre</th>
        <th>Resultado</th>
        <th>Lucro (USD)</th>
        <th>Detalhes</th>
      </tr>
    </thead>
    <tbody id="tabela"></tbody>
  </table>
</div>
<script>
async function atualizar() {
  try {
    const r = await fetch("/api/status");
    const d = await r.json();
    document.getElementById("status").innerText = d.status + " | Bloco: " + d.bloco_atual + " | Atualizado: " + d.ultima_atualizacao;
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
                dados = dict(painel_dados)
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
    print("==============================================", flush=True)
    print("🌐 PAINEL WEB ATIVO", flush=True)
    print(f"🌐 Porta: {PORTA} | HEALTH: /health", flush=True)
    print("==============================================", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    threading.Thread(target=iniciar_servidor_web, daemon=True).start()
    executar_motor()

        with lock_dados:
            perda_atual_dia = float(painel_dados["perda_dia_usd"])

        if (perda_atual_dia + custo_total_usd) > MAX_PERDA_DIARIA_USD:
            acionar_circuit_breaker(f"teto diário de US${MAX_PERDA_DIARIA_USD:.2f} atingido")
            return {
                "status": "BLOQUEADA",
                "motivo": f"TETO_DIARIO_0_40 (${perda_atual_dia:.4f} + ${custo_total_usd:.4f})",
            }
