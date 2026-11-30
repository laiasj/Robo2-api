import os
import time
import json
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone, timedelta

import requests
from web3 import Web3


# ============================================================
# BASE M2M ARENA — VERSÃO BLINDADA (TRAVA US$ 2.00 / GORJETA 0.002-0.01 GWEI)
# ============================================================

CHAIN_ID = 8453
NOME_REDE = "Base"
ARQUIVO_QUARENTENA = os.getenv(
    "ARQUIVO_QUARENTENA",
    "quarentena_cofres.json"
).strip()

# ------------------------------------------------------------
# MODO
# ------------------------------------------------------------

MODO_REAL = (
    os.getenv("MODO_REAL", "false")
    .strip()
    .lower()
    == "true"
)

CONFIRMAR_REAL = (
    os.getenv("CONFIRMAR_REAL", "false")
    .strip()
    .lower()
    == "true"
)

PRIVATE_KEY = os.getenv("PRIVATE_KEY", "").strip()

MODO_ATIVO_ONCHAIN = bool(
    MODO_REAL
    and CONFIRMAR_REAL
    and PRIVATE_KEY
)

# ------------------------------------------------------------
# PARÂMETROS FINANCEIROS E TRAVA DE LUCRO COMPROVADO
# ------------------------------------------------------------

COTACAO_BRL = float(
    os.getenv("COTACAO_BRL", "5.80")
)

# Margem líquida mínima exigida na simulação antes de aprovar
MARGEM_MINIMA_LUCRO_USD = float(
    os.getenv("MARGEM_MINIMA_LUCRO_USD", "0.15")
)

# Teto de custo de operação (0 = sem teto fixo de custo, decide pelo lucro líquido)
MAX_CUSTO_OPERACAO_USD = float(
    os.getenv("MAX_CUSTO_OPERACAO_USD", "0.0")
)

# TETO DO VALOR DE RECOMPENSA ANALISADO
TETO_ATAQUE_LUCRO_USD = float(
    os.getenv("TETO_ATAQUE_LUCRO_USD", "1.50")
)

# Desconto conservador na recompensa estimada (0.50 = considera só 50% do callReward)
DESCONTO_SLIPPAGE_REAL = float(
    os.getenv("DESCONTO_SLIPPAGE_REAL", "0.50")
)

# Tempo (em minutos) que um cofre fica bloqueado após confirmar SEM lucro comprovado
BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS = float(
    os.getenv("BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS", "60.0")
)

# Se true, bloqueia o cofre pelo resto do dia após confirmar sem lucro comprovado
BLOQUEAR_COFRE_SEM_LUCRO_O_DIA_TODO = (
    os.getenv("BLOQUEAR_COFRE_SEM_LUCRO_O_DIA_TODO", "true")
    .strip()
    .lower()
    == "true"
)

# Limite de perda diária
MAX_PERDA_DIARIA_USD = float(
    os.getenv("MAX_PERDA_DIARIA_USD", "0.50")
)

# Trava / reserva mínima de ETH (padrão: US$ 2.00)
RESERVA_MINIMA_ETH_USD = float(
    os.getenv("RESERVA_MINIMA_ETH_USD", "2.00")
)

# ------------------------------------------------------------
# GORJETA EM GWEI (0.002 A 0.01 GWEI)
# ------------------------------------------------------------

GORJETA_GWEI = float(
    os.getenv("GORJETA_GWEI", "0.002")
)

GORJETA_MAX_GWEI = float(
    os.getenv("GORJETA_MAX_GWEI", "0.01")
)

# ------------------------------------------------------------
# RATEIO CONTÁBIL
# ------------------------------------------------------------

PERCENTUAL_FUNDO_INFRA = 0.30
PERCENTUAL_LUCRO_LIVRE = 0.70

# ------------------------------------------------------------
# VELOCIDADE
# ------------------------------------------------------------

INTERVALO_ENTRE_OPS_SEG = float(
    os.getenv("INTERVALO_ENTRE_OPS_SEG", "1.0")
)

PAUSA_ENTRE_CICLOS_SEG = float(
    os.getenv("PAUSA_ENTRE_CICLOS_SEG", "2.0")
)

INTERVALO_VARREDURA_SEG = float(
    os.getenv("INTERVALO_VARREDURA_SEG", "0.25")
)

LIMITE_COFRES_POR_CICLO = int(
    os.getenv("LIMITE_COFRES_POR_CICLO", "60")
)

TIMEOUT_RPC_SEG = float(
    os.getenv("TIMEOUT_RPC_SEG", "10.0")
)

TIMEOUT_TX_SEG = int(
    os.getenv("TIMEOUT_TX_SEG", "45")
)

# ------------------------------------------------------------
# RPC
# ------------------------------------------------------------

RPC_BASE = os.getenv(
    "RPC_BASE",
    "https://mainnet.base.org"
).strip()

# ------------------------------------------------------------
# PREÇO ETH
# ------------------------------------------------------------

PRICE_SOURCE = os.getenv(
    "PRICE_SOURCE",
    "coinbase"
).strip().lower()

PRECO_ETH_USD = float(
    os.getenv("PRECO_ETH_USD", "3200.00")
)

INTERVALO_PRECO_SEG = int(
    os.getenv("INTERVALO_PRECO_SEG", "60")
)

# ------------------------------------------------------------
# COFRES
# ------------------------------------------------------------

LIMITE_COFRES = int(
    os.getenv("LIMITE_COFRES", "500")
)

# ------------------------------------------------------------
# RESERVA / WETH
# ------------------------------------------------------------

WETH_BASE_ADDR = Web3.to_checksum_address(
    "0x4200000000000000000000000000000000000006"
)

_SALDO_MINIMO_ETH_ENV = os.getenv("SALDO_MINIMO_ETH", "").strip()
if _SALDO_MINIMO_ETH_ENV:
    SALDO_MINIMO_ETH = Web3.to_wei(
        float(_SALDO_MINIMO_ETH_ENV),
        "ether"
    )
else:
    SALDO_MINIMO_ETH = Web3.to_wei(
        RESERVA_MINIMA_ETH_USD / max(PRECO_ETH_USD, 1.0),
        "ether"
    )

# ============================================================
# TIMEZONE
# ============================================================

FUSO_BRASILIA = timezone(
    timedelta(hours=-3)
)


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
        "outputs": [
            {
                "internalType": "uint256",
                "name": "",
                "type": "uint256"
            }
        ],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "inputs": [],
        "name": "lastHarvest",
        "outputs": [
            {
                "internalType": "uint256",
                "name": "",
                "type": "uint256"
            }
        ],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "inputs": [],
        "name": "paused",
        "outputs": [
            {
                "internalType": "bool",
                "name": "",
                "type": "bool"
            }
        ],
        "stateMutability": "view",
        "type": "function"
    },
    {
        "inputs": [],
        "name": "harvest",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function"
    }
]

ABI_WETH = [
    {
        "inputs": [
            {
                "internalType": "address",
                "name": "account",
                "type": "address"
            }
        ],
        "name": "balanceOf",
        "outputs": [
            {
                "internalType": "uint256",
                "name": "",
                "type": "uint256"
            }
        ],
        "stateMutability": "view",
        "type": "function"
    }
]


# ============================================================
# PAINEL
# ============================================================

painel_dados = {
    "status": "Inicializando modo protegido...",
    "conexao_base": False,

    "modo_operacao": (
        "REAL BLINDADO"
        if MODO_ATIVO_ONCHAIN
        else "DRY-RUN BLINDADO"
    ),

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

    "cofres_auditados_estado": {}
}


lock_dados = threading.Lock()
lock_nonce = threading.Lock()

_dia_ativo_brt = hora_brasilia_str("%Y-%m-%d")


def _estado_quarentena_vazio(dia_str=None):
    return {
        "dia": dia_str or hora_brasilia_str("%Y-%m-%d"),
        "cofres": {}
    }


def _carregar_quarentena_disco():
    hoje = hora_brasilia_str("%Y-%m-%d")
    estado = _estado_quarentena_vazio(hoje)
    try:
        if os.path.exists(ARQUIVO_QUARENTENA):
            with open(ARQUIVO_QUARENTENA, "r", encoding="utf-8") as f:
                bruto = json.load(f)
            if isinstance(bruto, dict) and bruto.get("dia") == hoje and isinstance(bruto.get("cofres"), dict):
                estado["cofres"] = bruto["cofres"]
    except Exception as e:
        print(f"⚠️ Aviso ao ler quarentena em disco: {e}", flush=True)
    return estado


def _salvar_quarentena_disco_sem_lock():
    try:
        with open(ARQUIVO_QUARENTENA, "w", encoding="utf-8") as f:
            json.dump(cofres_sem_lucro_estado, f, ensure_ascii=False)
    except Exception as e:
        print(f"⚠️ Aviso ao salvar quarentena em disco: {e}", flush=True)


cofres_sem_lucro_estado = _carregar_quarentena_disco()

_preco_eth_cache = {
    "valor": PRECO_ETH_USD,
    "timestamp": 0.0
}


# ============================================================
# UTILITÁRIOS
# ============================================================

def registrar_status(texto):
    with lock_dados:
        painel_dados["status"] = texto
        painel_dados["ultima_atualizacao"] = (
            hora_brasilia_str()
        )


def registrar_log_operacao(
    nome,
    resultado,
    lucro_usd=0.0,
    detalhes=""
):
    item = {
        "hora": hora_brasilia_str(),
        "cofre": nome,
        "resultado": resultado,
        "lucro_usd": round(lucro_usd, 6),
        "detalhes": detalhes
    }

    with lock_dados:
        painel_dados["operacoes"].insert(0, item)

        painel_dados["operacoes"] = (
            painel_dados["operacoes"][:100]
        )


def chave_cofre(nome, strategy_address):
    return f"{str(strategy_address).lower()}:{nome}"


def bloquear_cofre_sem_lucro(nome, strategy_address):
    chave = chave_cofre(nome, strategy_address)
    hoje = hora_brasilia_str("%Y-%m-%d")
    with lock_dados:
        if cofres_sem_lucro_estado.get("dia") != hoje:
            cofres_sem_lucro_estado["dia"] = hoje
            cofres_sem_lucro_estado["cofres"] = {}

        if BLOQUEAR_COFRE_SEM_LUCRO_O_DIA_TODO:
            cofres_sem_lucro_estado["cofres"][chave] = "DIA_TODO"
        else:
            expira = time.time() + max(1.0, BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS) * 60.0
            cofres_sem_lucro_estado["cofres"][chave] = expira
        _salvar_quarentena_disco_sem_lock()


def cofre_bloqueado_por_falta_de_lucro(nome, strategy_address):
    chave = chave_cofre(nome, strategy_address)
    hoje = hora_brasilia_str("%Y-%m-%d")
    agora = time.time()
    with lock_dados:
        if cofres_sem_lucro_estado.get("dia") != hoje:
            cofres_sem_lucro_estado["dia"] = hoje
            cofres_sem_lucro_estado["cofres"] = {}
            _salvar_quarentena_disco_sem_lock()
            return False

        cofres_map = cofres_sem_lucro_estado.get("cofres", {})
        expira = cofres_map.get(chave)
        if expira is None:
            return False
        if expira == "DIA_TODO":
            return True
        if isinstance(expira, (int, float)) and agora < expira:
            return True
        del cofres_map[chave]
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
            cofres_sem_lucro_estado["dia"] = hoje
            cofres_sem_lucro_estado["cofres"] = {}
            _salvar_quarentena_disco_sem_lock()

        _dia_ativo_brt = hoje

        print(
            "🌅 Novo dia: limites diários e quarentena de cofres resetados.",
            flush=True
        )


def acionar_circuit_breaker(motivo):

    with lock_dados:
        painel_dados["circuit_breaker"] = True
        painel_dados["status"] = (
            f"🛑 CIRCUIT BREAKER: {motivo}"
        )

    print(
        f"🛑 CIRCUIT BREAKER ATIVADO: {motivo}",
        flush=True
    )


# ============================================================
# PREÇO ETH
# ============================================================

def obter_preco_eth_usd():

    agora = time.time()

    if (
        agora - _preco_eth_cache["timestamp"]
        < INTERVALO_PRECO_SEG
    ):
        return _preco_eth_cache["valor"]

    try:

        if PRICE_SOURCE == "coinbase":

            r = requests.get(
                "https://api.coinbase.com/v2/prices/ETH-USD/spot",
                timeout=5
            )

            r.raise_for_status()

            valor = float(
                r.json()["data"]["amount"]
            )

        else:
            valor = PRECO_ETH_USD

        _preco_eth_cache["valor"] = valor
        _preco_eth_cache["timestamp"] = agora

        return valor

    except Exception as e:

        print(
            f"⚠️ Falha preço ETH: {e}",
            flush=True
        )

        return _preco_eth_cache["valor"]


# ============================================================
# RPC
# ============================================================

def criar_web3():

    provider = Web3.HTTPProvider(
        RPC_BASE,
        request_kwargs={
            "timeout": TIMEOUT_RPC_SEG
        }
    )

    w3 = Web3(provider)

    if not w3.is_connected():
        raise RuntimeError(
            "Não foi possível conectar à Base."
        )

    chain_id = w3.eth.chain_id

    if chain_id != CHAIN_ID:
        raise RuntimeError(
            f"Chain ID incorreto: {chain_id}"
        )

    return w3


# ============================================================
# COFRES
# ============================================================

def carregar_cofres_base():

    url = (
        "https://api.beefy.finance/vaults/base"
    )

    for tentativa in range(1, 4):

        try:

            print(
                f"🔎 Beefy Base: consulta "
                f"{tentativa}/3...",
                flush=True
            )

            r = requests.get(
                url,
                timeout=15
            )

            print(
                f"🔎 Beefy Base HTTP: {r.status_code}",
                flush=True
            )

            r.raise_for_status()

            dados = r.json()

            print(
                f"🔎 Beefy Base retornou "
                f"{len(dados)} registros.",
                flush=True
            )

            cofres = []

            for item in dados:

                if not isinstance(item, dict):
                    continue

                status_cofre = str(item.get("status", "")).strip().lower()
                flag_ativa = item.get("active")
                esta_inativo = (
                    flag_ativa is False
                    or status_cofre in {"eol", "paused", "closed", "inactive"}
                )
                esta_ativo = (
                    not esta_inativo
                    and (
                        flag_ativa is True
                        or status_cofre == "active"
                        or (flag_ativa is None and not status_cofre)
                    )
                )

                if not esta_ativo:
                    continue

                if not item.get("strategy"):
                    continue

                cofres.append(item)

                if len(cofres) >= LIMITE_COFRES:
                    break

            print(
                f"📦 Cofres Base carregados: "
                f"{len(cofres)}",
                flush=True
            )

            return cofres

        except Exception as e:

            print(
                f"⚠️ Erro carregando cofres: {e}",
                flush=True
            )

            time.sleep(2)

    return []


# ============================================================
# GORJETA EM GWEI (0.002 A 0.01 GWEI)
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


def calcular_gorjeta_gwei_usd(
    gas_estimado,
    prioridade_wei,
    preco_eth_usd
):
    gorjeta_eth = (gas_estimado * prioridade_wei) / 10**18
    return gorjeta_eth * preco_eth_usd


# ============================================================
# GAS
# ============================================================

def obter_base_fee(w3):

    bloco = w3.eth.get_block("latest")

    base_fee = bloco.get("baseFeePerGas")

    if base_fee is None:
        return w3.eth.gas_price

    return int(base_fee)


def calcular_custo_gas_usd(
    gas_estimado,
    max_fee_per_gas,
    preco_eth_usd
):

    custo_wei = (
        gas_estimado *
        max_fee_per_gas
    )

    custo_eth = (
        custo_wei / 10**18
    )

    return custo_eth * preco_eth_usd


# ============================================================
# VERIFICAÇÃO DE SALDO (ETH + WETH)
# ============================================================

def obter_saldos_carteira(w3, endereco, contrato_weth):
    eth_wei = int(w3.eth.get_balance(endereco))
    weth_wei = 0
    try:
        weth_wei = int(contrato_weth.functions.balanceOf(endereco).call())
    except Exception:
        weth_wei = 0
    return eth_wei, weth_wei


def saldo_eth_usd(w3, endereco):

    saldo_wei = w3.eth.get_balance(
        endereco
    )

    saldo_eth = (
        saldo_wei / 10**18
    )

    preco = obter_preco_eth_usd()

    return saldo_eth * preco


def saldo_minimo_eth_wei():
    if _SALDO_MINIMO_ETH_ENV:
        return SALDO_MINIMO_ETH
    preco = max(obter_preco_eth_usd(), 1.0)
    return Web3.to_wei(
        RESERVA_MINIMA_ETH_USD / preco,
        "ether"
    )


# ============================================================
# NONCE
# ============================================================

def obter_nonce_pendente(w3, endereco):

    with lock_nonce:

        return w3.eth.get_transaction_count(
            endereco,
            "pending"
        )


# ============================================================
# ESTIMATIVA DE RECOMPENSA
# ============================================================

def obter_call_reward_usd(
    contrato,
    executor
):

    try:

        recompensa_wei = contrato.functions.callReward().call(
            {
                "from": executor
            }
        )

        recompensa_eth = (
            recompensa_wei / 10**18
        )

        preco = obter_preco_eth_usd()

        recompensa_usd = (
            recompensa_eth * preco
        )

        return (
            recompensa_usd,
            recompensa_wei
        )

    except Exception as e:

        raise RuntimeError(
            f"callReward falhou: {e}"
        )


# ============================================================
# PRÉ-CHECAGEM (TRAVA DE CÁLCULO E LUCRO COMPROVADO)
# ============================================================

def precheck_operacao(
    w3,
    contrato,
    executor,
    nome,
    strategy_address
):

    try:

        # 0. Cofre bloqueado por não ter comprovado lucro real antes?
        if cofre_bloqueado_por_falta_de_lucro(nome, strategy_address):
            return False, "BLOQUEADO_SEM_LUCRO_COMPROVADO"

        # 1. Pausado?
        pausado = contrato.functions.paused().call()

        if pausado:
            return False, "PAUSADO"

        # 2. Recompensa
        recompensa_usd, recompensa_wei = (
            obter_call_reward_usd(
                contrato,
                executor
            )
        )

        if recompensa_usd <= 0:
            return False, "SEM_RECOMPENSA"

        recompensa_liquida_slippage_usd = (
            recompensa_usd * DESCONTO_SLIPPAGE_REAL
        )

        # 3. Teto
        if recompensa_liquida_slippage_usd > (
            TETO_ATAQUE_LUCRO_USD * 1.15
        ):
            return False, "RECOMPENSA_ACIMA_TETO"

        # 4. Simulação do harvest
        try:

            contrato.functions.harvest().call(
                {
                    "from": executor
                }
            )

        except Exception as e:

            return False, (
                f"HARVEST_NAO_SIMULA: {e}"
            )

        # 5. Gas + gorjeta em gwei (0.002 a 0.01 gwei)
        try:

            gas_estimado = (
                contrato.functions.harvest()
                .estimate_gas(
                    {
                        "from": executor
                    }
                )
            )

        except Exception as e:

            return False, (
                f"ESTIMATIVA_GAS_FALHOU: {e}"
            )

        gas_estimado = int(
            gas_estimado * 1.10
        )

        preco_eth = obter_preco_eth_usd()
        base_fee = obter_base_fee(w3)

        custo_base_usd = calcular_custo_gas_usd(
            gas_estimado,
            base_fee * 2,
            preco_eth
        )

        lucro_previo_usd = recompensa_liquida_slippage_usd - custo_base_usd
        prioridade_wei, gwei_usado = obter_prioridade_gwei(lucro_previo_usd)
        max_fee = base_fee * 2 + prioridade_wei

        custo_total_operacao_usd = calcular_custo_gas_usd(
            gas_estimado,
            max_fee,
            preco_eth
        )

        gorjeta_usd = calcular_gorjeta_gwei_usd(
            gas_estimado,
            prioridade_wei,
            preco_eth
        )

        # 6. Teto opcional de custo (se MAX_CUSTO_OPERACAO_USD > 0)
        if MAX_CUSTO_OPERACAO_USD > 0 and custo_total_operacao_usd > MAX_CUSTO_OPERACAO_USD:

            return False, (
                f"GAS_ACIMA_LIMITE:"
                f"${custo_total_operacao_usd:.4f}"
            )

        # 7. Trava de cálculo: se o lucro líquido estimado ficar abaixo da margem, nem executa
        lucro_estimado = (
            recompensa_liquida_slippage_usd
            - custo_total_operacao_usd
        )

        if lucro_estimado < (
            MARGEM_MINIMA_LUCRO_USD
        ):

            return False, (
                f"CALCULO_PERDENDO_OU_SEM_MARGEM:"
                f"${lucro_estimado:.4f}"
            )

        # 8. Trava / reserva de ETH (US$ 2.00 por padrão)
        saldo = saldo_eth_usd(
            w3,
            executor
        )

        if saldo < (
            RESERVA_MINIMA_ETH_USD
            + custo_total_operacao_usd
        ):

            return False, (
                "RESERVA_ETH_INSUFICIENTE"
            )

        return True, {
            "recompensa_usd": recompensa_liquida_slippage_usd,
            "recompensa_bruta_usd": recompensa_usd,
            "recompensa_wei": recompensa_wei,
            "gas_estimado": gas_estimado,
            "custo_gas_usd": custo_base_usd,
            "gorjeta_usd": gorjeta_usd,
            "gorjeta_gwei": gwei_usado,
            "custo_total_usd": custo_total_operacao_usd,
            "lucro_estimado": lucro_estimado,
            "max_fee": max_fee,
            "priority_fee": prioridade_wei
        }

    except Exception as e:

        return False, (
            f"PRECHECK_ERRO: {e}"
        )


# ============================================================
# EXECUÇÃO REAL (COM MEDIÇÃO REAL DE ETH + WETH)
# ============================================================

def executar_harvest_real(
    w3,
    contrato,
    contrato_weth,
    executor
):

    try:

        if contrato.functions.paused().call():
            return {
                "status": "BLOQUEADA",
                "motivo": "PAUSADO"
            }

        recompensa_usd, _ = obter_call_reward_usd(
            contrato,
            executor
        )

        recompensa_liquida_slippage_usd = (
            recompensa_usd * DESCONTO_SLIPPAGE_REAL
        )

        contrato.functions.harvest().call(
            {
                "from": executor
            }
        )

        gas_estimado = (
            contrato.functions.harvest()
            .estimate_gas(
                {
                    "from": executor
                }
            )
        )

        gas_estimado = int(
            gas_estimado * 1.10
        )

        preco_eth = obter_preco_eth_usd()
        base_fee = obter_base_fee(w3)

        custo_base_usd = calcular_custo_gas_usd(
            gas_estimado,
            base_fee * 2,
            preco_eth
        )

        lucro_previo_usd = recompensa_liquida_slippage_usd - custo_base_usd
        prioridade_wei, gwei_usado = obter_prioridade_gwei(lucro_previo_usd)
        max_fee = base_fee * 2 + prioridade_wei

        custo_total_usd = calcular_custo_gas_usd(
            gas_estimado,
            max_fee,
            preco_eth
        )

        lucro_liq_final = recompensa_liquida_slippage_usd - custo_total_usd

        if (
            (MAX_CUSTO_OPERACAO_USD > 0 and custo_total_usd > MAX_CUSTO_OPERACAO_USD)
            or lucro_liq_final < MARGEM_MINIMA_LUCRO_USD
        ):
            return {
                "status": "BLOQUEADA",
                "motivo": (
                    f"TRAVA_CALCULO_NAO_EXECUTA:"
                    f"net=${lucro_liq_final:.4f}"
                )
            }

        eth_antes_wei, weth_antes_wei = obter_saldos_carteira(
            w3,
            executor,
            contrato_weth
        )

        custo_maximo_wei = (
            gas_estimado * max_fee
        )

        if eth_antes_wei < (
            custo_maximo_wei
            + saldo_minimo_eth_wei()
        ):

            return {
                "status": "BLOQUEADA",
                "motivo": "SALDO_ETH_INSUFICIENTE"
            }

        nonce = obter_nonce_pendente(
            w3,
            executor
        )

        tx = contrato.functions.harvest().build_transaction(
            {
                "from": executor,
                "nonce": nonce,
                "chainId": CHAIN_ID,
                "gas": gas_estimado,
                "maxFeePerGas": max_fee,
                "maxPriorityFeePerGas": prioridade_wei
            }
        )

        tx_hash = w3.eth.send_raw_transaction(
            w3.eth.account.sign_transaction(
                tx,
                PRIVATE_KEY
            ).raw_transaction
        )

        tx_hash_hex = tx_hash.hex()

        print(
            f"🚀 TX ENVIADA: {tx_hash_hex} (gorjeta {gwei_usado} gwei)",
            flush=True
        )

        try:

            receipt = w3.eth.wait_for_transaction_receipt(
                tx_hash,
                timeout=TIMEOUT_TX_SEG
            )

        except Exception as e:

            return {
                "status": "PENDENTE",
                "tx": tx_hash_hex,
                "motivo": str(e)
            }

        if receipt.status != 1:

            return {
                "status": "REVERTIDA",
                "tx": tx_hash_hex
            }

        time.sleep(0.5)

        eth_depois_wei, weth_depois_wei = obter_saldos_carteira(
            w3,
            executor,
            contrato_weth
        )

        gas_used = int(
            receipt.gasUsed
        )

        effective_gas_price = int(
            getattr(
                receipt,
                "effectiveGasPrice",
                0
            )
        )

        gas_real_wei = (
            gas_used *
            effective_gas_price
        )

        gas_real_usd = (
            (gas_real_wei / 10**18) *
            preco_eth
        )

        delta_eth_usd = (
            ((eth_depois_wei - eth_antes_wei) / 10**18) *
            preco_eth
        )

        delta_weth_usd = (
            ((weth_depois_wei - weth_antes_wei) / 10**18) *
            preco_eth
        )

        lucro_real_usd = delta_eth_usd + delta_weth_usd

        return {
            "status": "CONFIRMADA",
            "tx": tx_hash_hex,
            "gas_used": gas_used,
            "effective_gas_price": effective_gas_price,
            "gas_real_wei": gas_real_wei,
            "gas_real_usd": gas_real_usd,
            "delta_weth_usd": delta_weth_usd,
            "lucro_real_usd": lucro_real_usd,
            "block": receipt.blockNumber
        }

    except Exception as e:

        return {
            "status": "ERRO",
            "motivo": str(e)
        }


# ============================================================
# DRY RUN
# ============================================================

def executar_dry_run(
    w3,
    contrato,
    executor
):

    try:

        contrato.functions.harvest().call(
            {
                "from": executor
            }
        )

        return {
            "status": "SIMULADA"
        }

    except Exception as e:

        return {
            "status": "ERRO",
            "motivo": str(e)
        }


# ============================================================
# MOTOR
# ============================================================

def executar_motor():

    global _dia_ativo_brt

    print(
        "==============================================",
        flush=True
    )

    print(
        "🚀 BASE M2M ARENA",
        flush=True
    )

    if MODO_ATIVO_ONCHAIN:

        print(
            "🔴 MODO REAL ON-CHAIN BLINDADO",
            flush=True
        )

    else:

        print(
            "🟢 DRY-RUN BLINDADO",
            flush=True
        )

    print(
        "==============================================",
        flush=True
    )

    try:

        w3 = criar_web3()

        print(
            f"🌐 RPC: {RPC_BASE}",
            flush=True
        )

        print(
            f"🔗 Conectado à Base: "
            f"{w3.is_connected()}",
            flush=True
        )

        print(
            f"⛓️ Chain ID confirmado: "
            f"{w3.eth.chain_id}",
            flush=True
        )

    except Exception as e:

        registrar_status(
            f"ERRO RPC: {e}"
        )

        print(
            f"❌ {e}",
            flush=True
        )

        return

    contrato_weth = w3.eth.contract(
        address=WETH_BASE_ADDR,
        abi=ABI_WETH
    )

    executor = None

    if MODO_ATIVO_ONCHAIN:

        try:

            conta = w3.eth.account.from_key(
                PRIVATE_KEY
            )

            executor = conta.address

            print(
                f"🔐 Carteira: {executor}",
                flush=True
            )

            saldo = w3.eth.get_balance(
                executor
            )

            print(
                f"💰 Saldo ETH: "
                f"{saldo / 10**18:.8f}",
                flush=True
            )

        except Exception as e:

            print(
                f"❌ Erro carteira: {e}",
                flush=True
            )

            return

    else:

        executor = Web3.to_checksum_address(
            "0x000000000000000000000000000000000000dEaD"
        )

    while True:

        resetar_dia_se_necessario()

        with lock_dados:

            if painel_dados["circuit_breaker"]:

                print(
                    "🛑 Motor parado pelo "
                    "circuit breaker.",
                    flush=True
                )

                time.sleep(10)

                continue

        cofres = carregar_cofres_base()

        with lock_dados:
            painel_dados["cofres_monitorados"] = len(
                cofres
            )

        if not cofres:

            registrar_status(
                "Nenhum cofre disponível."
            )

            time.sleep(10)

            continue

        ciclo_inicio = time.time()

        with lock_dados:

            painel_dados["ciclo_atual"] += 1

            ciclo = (
                painel_dados["ciclo_atual"]
            )

        print(
            f"🔄 CICLO {ciclo} | "
            f"{len(cofres)} cofres",
            flush=True
        )

        for cofre in cofres[
            :LIMITE_COFRES_POR_CICLO
        ]:

            resetar_dia_se_necessario()

            with lock_dados:

                if painel_dados[
                    "circuit_breaker"
                ]:

                    break

            try:

                nome = cofre.get(
                    "name",
                    "SEM_NOME"
                )

                strategy_address = cofre.get(
                    "strategy"
                )

                if not strategy_address:
                    continue

                try:

                    strategy_address = (
                        Web3.to_checksum_address(
                            strategy_address
                        )
                    )

                except Exception:

                    print(
                        f"⚠️ Endereço inválido "
                        f"{nome}",
                        flush=True
                    )

                    continue

                contrato = w3.eth.contract(
                    address=strategy_address,
                    abi=ABI_ESTRATEGIA
                )

                ok, dados = precheck_operacao(
                    w3,
                    contrato,
                    executor,
                    nome,
                    strategy_address
                )

                if not ok:

                    print(
                        f"⏭️ {nome}: {dados}",
                        flush=True
                    )

                    continue

                recompensa_usd = (
                    dados["recompensa_usd"]
                )

                lucro_estimado = (
                    dados["lucro_estimado"]
                )

                custo_estimado = (
                    dados["custo_total_usd"]
                )

                gwei_usado = (
                    dados["gorjeta_gwei"]
                )

                print(
                    f"🎯 CANDIDATO {nome} | "
                    f"Reward aj. ${recompensa_usd:.4f} | "
                    f"Custo tot. ${custo_estimado:.4f} ({gwei_usado} gwei) | "
                    f"Net est. ${lucro_estimado:.4f}",
                    flush=True
                )

                with lock_dados:

                    perda_dia = (
                        painel_dados[
                            "perda_dia_usd"
                        ]
                    )

                if (
                    perda_dia
                    + custo_estimado
                    > MAX_PERDA_DIARIA_USD
                ):

                    acionar_circuit_breaker(
                        "limite de perda diária atingido"
                    )

                    break

                if not MODO_ATIVO_ONCHAIN:

                    resultado = executar_dry_run(
                        w3,
                        contrato,
                        executor
                    )

                    if resultado["status"] == "SIMULADA":

                        with lock_dados:

                            painel_dados[
                                "total_tentativas"
                            ] += 1

                        registrar_log_operacao(
                            nome,
                            "SIMULADA",
                            lucro_estimado,
                            (
                                f"Reward ${recompensa_usd:.4f} | "
                                f"Custo tot. ${custo_estimado:.4f} ({gwei_usado} gwei)"
                            )
                        )

                    else:

                        print(
                            f"⚠️ Dry-run falhou "
                            f"{nome}: "
                            f"{resultado.get('motivo')}",
                            flush=True
                        )

                    time.sleep(
                        INTERVALO_ENTRE_OPS_SEG
                    )

                    continue

                resultado = executar_harvest_real(
                    w3,
                    contrato,
                    contrato_weth,
                    executor
                )

                status = resultado["status"]

                if status == "PENDENTE":

                    print(
                        f"🟡 TX PENDENTE "
                        f"{nome} | "
                        f"{resultado['tx']}",
                        flush=True
                    )

                    registrar_log_operacao(
                        nome,
                        "PENDENTE",
                        0.0,
                        resultado["tx"]
                    )

                    continue

                if status == "REVERTIDA":

                    with lock_dados:

                        painel_dados[
                            "derrotas"
                        ] += 1

                        painel_dados[
                            "reverts_consecutivos"
                        ] += 1

                    print(
                        f"🔴 [REVERTIDA] "
                        f"{nome} | "
                        f"TX {resultado.get('tx')}",
                        flush=True
                    )

                    registrar_log_operacao(
                        nome,
                        "REVERTIDA",
                        0.0,
                        resultado.get("tx", "")
                    )

                    with lock_dados:

                        if (
                            painel_dados[
                                "reverts_consecutivos"
                            ]
                            >= 4
                        ):

                            acionar_circuit_breaker(
                                "4 reverts consecutivos"
                            )

                    continue

                if status != "CONFIRMADA":

                    print(
                        f"⚠️ Falha {nome}: "
                        f"{resultado.get('motivo')}",
                        flush=True
                    )

                    continue

                gas_real_usd = resultado["gas_real_usd"]
                delta_weth_usd = resultado["delta_weth_usd"]
                lucro_real_usd = resultado["lucro_real_usd"]
                tx = resultado["tx"]

                with lock_dados:
                    painel_dados["total_tentativas"] += 1
                    painel_dados["gas_total_usd"] += gas_real_usd
                    painel_dados["reverts_consecutivos"] = 0

                    if lucro_real_usd > 0:
                        painel_dados["vitorias"] += 1
                        painel_dados["lucro_acumulado_usd"] += lucro_real_usd
                        painel_dados["lucro_acumulado_brl"] = painel_dados["lucro_acumulado_usd"] * COTACAO_BRL
                        painel_dados["fundo_30_usd"] = painel_dados["lucro_acumulado_usd"] * PERCENTUAL_FUNDO_INFRA
                        painel_dados["fundo_30_brl"] = painel_dados["fundo_30_usd"] * COTACAO_BRL
                        painel_dados["livre_70_usd"] = painel_dados["lucro_acumulado_usd"] * PERCENTUAL_LUCRO_LIVRE
                        painel_dados["livre_70_brl"] = painel_dados["livre_70_usd"] * COTACAO_BRL
                        resultado_label = "VITÓRIA REAL"
                        lucro_tabela = lucro_real_usd
                    else:
                        painel_dados["sem_lucro"] += 1
                        prejuizo_liquido = abs(lucro_real_usd)
                        painel_dados["perda_dia_usd"] += prejuizo_liquido
                        resultado_label = "SEM LUCRO COMPROVADO"
                        lucro_tabela = lucro_real_usd

                if lucro_real_usd <= 0:
                    bloquear_cofre_sem_lucro(nome, strategy_address)

                print(
                    f"✅ TX CONFIRMADA {nome} | "
                    f"WETH +${delta_weth_usd:.4f} | "
                    f"Gas REAL ${gas_real_usd:.4f} | "
                    f"Net REAL ${lucro_real_usd:.4f} | "
                    f"TX {tx}",
                    flush=True
                )

                registrar_log_operacao(
                    nome,
                    resultado_label,
                    lucro_tabela,
                    (
                        f"TX {tx} | "
                        f"WETH +${delta_weth_usd:.4f} | "
                        f"Gas ${gas_real_usd:.4f}"
                    )
                )

                with lock_dados:

                    perda_atual = (
                        painel_dados[
                            "perda_dia_usd"
                        ]
                    )

                if (
                    perda_atual
                    >= MAX_PERDA_DIARIA_USD
                ):

                    acionar_circuit_breaker(
                        "perda diária atingida após TX"
                    )

                    break

                time.sleep(
                    INTERVALO_ENTRE_OPS_SEG
                )

            except Exception as e:

                print(
                    f"⚠️ Cofre ignorado "
                    f"{cofre.get('name', 'SEM_NOME')}: "
                    f"{repr(e)}",
                    flush=True
                )

            if INTERVALO_VARREDURA_SEG > 0:
                time.sleep(
                    INTERVALO_VARREDURA_SEG
                )

        tempo_ciclo = (
            time.time()
            - ciclo_inicio
        )

        with lock_dados:

            painel_dados[
                "tempo_ultimo_ciclo"
            ] = tempo_ciclo

            painel_dados[
                "bloco_atual"
            ] = w3.eth.block_number

            painel_dados[
                "ultima_atualizacao"
            ] = hora_brasilia_str()

        print(
            f"🏁 CICLO {ciclo} concluído "
            f"em {tempo_ciclo:.2f}s",
            flush=True
        )

        time.sleep(
            PAUSA_ENTRE_CICLOS_SEG
        )


# ============================================================
# PAINEL WEB
# ============================================================

HTML_PAINEL = """
<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Base M2M Arena</title>

<style>

body {
    margin:0;
    background:#080b12;
    color:#fff;
    font-family:Arial,sans-serif;
}

.container {
    max-width:1200px;
    margin:auto;
    padding:24px;
}

h1 {
    margin-bottom:4px;
}

.sub {
    color:#8f98a8;
    margin-bottom:24px;
}

.grid {
    display:grid;
    grid-template-columns:
        repeat(auto-fit,minmax(180px,1fr));
    gap:14px;
}

.card {
    background:#111722;
    border:1px solid #242c3b;
    border-radius:14px;
    padding:18px;
}

.label {
    color:#8f98a8;
    font-size:12px;
}

.value {
    font-size:26px;
    font-weight:bold;
    margin-top:8px;
}

.status {
    margin:20px 0;
    padding:14px;
    border-radius:12px;
    background:#111722;
    border:1px solid #242c3b;
}

table {
    width:100%;
    border-collapse:collapse;
    margin-top:20px;
}

th,td {
    padding:10px;
    border-bottom:1px solid #242c3b;
    text-align:left;
    font-size:12px;
}

th {
    color:#8f98a8;
}

.good {
    color:#4ade80;
}

.bad {
    color:#fb7185;
}

.warn {
    color:#fbbf24;
}

</style>
</head>

<body>

<div class="container">

<h1>🚀 BASE M2M ARENA</h1>

<div class="sub">
Painel de execução e proteção financeira
</div>

<div class="status" id="status">
Carregando...
</div>

<div class="grid">

<div class="card">
<div class="label">
Vitórias reais
</div>
<div class="value good" id="vitorias">
0
</div>
</div>

<div class="card">
<div class="label">
Sem lucro comprovado
</div>
<div class="value warn" id="sem_lucro">
0
</div>
</div>

<div class="card">
<div class="label">
Gas total
</div>
<div class="value" id="gas">
$0.00
</div>
</div>

<div class="card">
<div class="label">
Perda do dia
</div>
<div class="value bad" id="perda">
$0.00
</div>
</div>

<div class="card">
<div class="label">
Circuit Breaker
</div>
<div class="value" id="breaker">
OFF
</div>
</div>

<div class="card">
<div class="label">
Cofres monitorados
</div>
<div class="value" id="cofres">
0
</div>
</div>

</div>

<h3>Operações</h3>

<table>

<thead>

<tr>
<th>Hora</th>
<th>Cofre</th>
<th>Resultado</th>
<th>Lucro</th>
<th>Detalhes</th>
</tr>

</thead>

<tbody id="tabela"></tbody>

</table>

</div>

<script>

async function atualizar() {

    try {

        const r =
            await fetch("/api/status");

        const d =
            await r.json();

        document.getElementById(
            "status"
        ).innerText =
            d.status;

        document.getElementById(
            "vitorias"
        ).innerText =
            d.vitorias;

        document.getElementById(
            "sem_lucro"
        ).innerText =
            d.sem_lucro;

        document.getElementById(
            "gas"
        ).innerText =
            "$" +
            Number(
                d.gas_total_usd
            ).toFixed(4);

        document.getElementById(
            "perda"
        ).innerText =
            "$" +
            Number(
                d.perda_dia_usd
            ).toFixed(4);

        document.getElementById(
            "cofres"
        ).innerText =
            d.cofres_monitorados;

        const breaker =
            document.getElementById(
                "breaker"
            );

        breaker.innerText =
            d.circuit_breaker
            ? "ATIVO"
            : "OFF";

        breaker.className =
            "value " +
            (
                d.circuit_breaker
                ? "bad"
                : "good"
            );

        const tabela =
            document.getElementById(
                "tabela"
            );

        tabela.innerHTML = "";

        for (
            const op
            of d.operacoes
        ) {

            const tr =
                document.createElement(
                    "tr"
                );

            tr.innerHTML = `
                <td>${op.hora}</td>
                <td>${op.cofre}</td>
                <td>${op.resultado}</td>
                <td>$${Number(
                    op.lucro_usd
                ).toFixed(4)}</td>
                <td>${op.detalhes}</td>
            `;

            tabela.appendChild(tr);
        }

    } catch(e) {

        document.getElementById(
            "status"
        ).innerText =
            "⚠️ Reconectando ao motor...";

    }
}

setInterval(
    atualizar,
    2000
);

atualizar();

</script>

</body>
</html>
"""


# ============================================================
# HTTP
# ============================================================

class ArenaHandler(
    BaseHTTPRequestHandler
):

    def log_message(
        self,
        format,
        *args
    ):
        return

    def do_GET(self):

        if self.path == "/health":

            self.send_response(200)

            self.send_header(
                "Content-Type",
                "text/plain; charset=utf-8"
            )

            self.end_headers()

            self.wfile.write(
                b"OK"
            )

            return

        if self.path == "/api/status":

            with lock_dados:

                dados = dict(
                    painel_dados
                )

                dados[
                    "cofres_auditados_estado"
                ] = {}

            corpo = json.dumps(
                dados,
                ensure_ascii=False
            ).encode("utf-8")

            self.send_response(200)

            self.send_header(
                "Content-Type",
                "application/json; charset=utf-8"
            )

            self.send_header(
                "Cache-Control",
                "no-store"
            )

            self.end_headers()

            self.wfile.write(
                corpo
            )

            return

        corpo = HTML_PAINEL.encode(
            "utf-8"
        )

        self.send_response(200)

        self.send_header(
            "Content-Type",
            "text/html; charset=utf-8"
        )

        self.send_header(
            "Cache-Control",
            "no-store"
        )

        self.end_headers()

        self.wfile.write(
            corpo
        )


# ============================================================
# SERVIDOR
# ============================================================

def iniciar_servidor_web():

    porta = int(
        os.getenv(
            "PORT",
            "10000"
        )
    )

    try:

        server = ThreadingHTTPServer(
            (
                "0.0.0.0",
                porta
            ),
            ArenaHandler
        )

        print(
            "==============================================",
            flush=True
        )

        print(
            "🌐 PAINEL WEB ATIVO",
            flush=True
        )

        print(
            f"🌐 Porta: {porta}",
            flush=True
        )

        print(
            "🌐 URL: /",
            flush=True
        )

        print(
            "❤️ HEALTH: /health",
            flush=True
        )

        print(
            "==============================================",
            flush=True
        )

        server.serve_forever()

    except Exception as e:

        print(
            f"❌ FALHA NO PAINEL WEB: {e}",
            flush=True
        )

        raise


# ============================================================
# START
# ============================================================

if __name__ == "__main__":

    thread_web = threading.Thread(
        target=iniciar_servidor_web,
        daemon=True
    )

    thread_web.start()

    executar_motor()
