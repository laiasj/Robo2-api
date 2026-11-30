import os
import time
import json
import threading
import traceback
from datetime import datetime, timezone, timedelta
from http.server import HTTPServer, BaseHTTPRequestHandler

import requests
from web3 import Web3


# ============================================================
# BASE M2M ARENA
# REAL ON-CHAIN
# ============================================================

CHAIN_ID = 8453
NOME_REDE = "Base"

MODO_REAL = os.getenv(
    "MODO_REAL",
    "true"
).lower() == "true"

PRIVATE_KEY = os.getenv(
    "PRIVATE_KEY",
    ""
).strip()

RPC_BASE = os.getenv(
    "RPC_BASE",
    "https://mainnet.base.org"
)

COTACAO_BRL = float(
    os.getenv(
        "COTACAO_BRL",
        "5.80"
    )
)

# ============================================================
# FAIXA ECONÔMICA
# ============================================================

MARGEM_MINIMA_LUCRO_USD = float(
    os.getenv(
        "MARGEM_MINIMA_LUCRO_USD",
        "0.03"
    )
)

TETO_ATAQUE_LUCRO_USD = float(
    os.getenv(
        "TETO_ATAQUE_LUCRO_USD",
        "1.50"
    )
)

DESCONTO_SLIPPAGE_REAL = float(
    os.getenv(
        "DESCONTO_SLIPPAGE_REAL",
        "0.85"
    )
)

# ============================================================
# GORJETA
# ============================================================

GORJETA_ATE_010 = 0.075
GORJETA_010_059 = 0.15
GORJETA_060_150 = 0.22

MIN_PRIORITY_FEE_GWEI = float(
    os.getenv(
        "MIN_PRIORITY_FEE_GWEI",
        "0.001"
    )
)

MAX_PRIORITY_FEE_GWEI = float(
    os.getenv(
        "MAX_PRIORITY_FEE_GWEI",
        "0.25"
    )
)

# ============================================================
# DIVISÃO DO LUCRO
#
# IMPORTANTE:
#
# 30% = seu FUNDO OPERACIONAL
#      Render
#      Kicknode
#      APIs
#      IAs
#      infraestrutura
#      melhorias
#
# 70% = seu LUCRO LIVRE
#
# Isso NÃO é taxa da blockchain.
# ============================================================

PERCENTUAL_FUNDO_OPERACIONAL = float(
    os.getenv(
        "PERCENTUAL_FUNDO_OPERACIONAL",
        "0.30"
    )
)

PERCENTUAL_LUCRO_LIVRE = float(
    os.getenv(
        "PERCENTUAL_LUCRO_LIVRE",
        "0.70"
    )
)

# ============================================================
# VELOCIDADE
# ============================================================

INTERVALO_ENTRE_OPS_SEG = float(
    os.getenv(
        "INTERVALO_ENTRE_OPS_SEG",
        "1.0"
    )
)

PAUSA_ENTRE_CICLOS_SEG = float(
    os.getenv(
        "PAUSA_ENTRE_CICLOS_SEG",
        "0.10"
    )
)

INTERVALO_VARREDURA_SEG = float(
    os.getenv(
        "INTERVALO_VARREDURA_SEG",
        "0.0"
    )
)

LIMITE_COFRES = int(
    os.getenv(
        "LIMITE_COFRES",
        "500"
    )
)

LIMITE_COFRES_POR_CICLO = int(
    os.getenv(
        "LIMITE_COFRES_POR_CICLO",
        "60"
    )
)

TEMPO_MAXIMO_CICLO_SEG = float(
    os.getenv(
        "TEMPO_MAXIMO_CICLO_SEG",
        "6.0"
    )
)

# ============================================================
# RPC / TX
# ============================================================

TIMEOUT_RPC_SEG = float(
    os.getenv(
        "TIMEOUT_RPC_SEG",
        "3.0"
    )
)

TIMEOUT_TX_SEG = float(
    os.getenv(
        "TIMEOUT_TX_SEG",
        "45"
    )
)

BASE_FEE_MULTIPLIER = float(
    os.getenv(
        "BASE_FEE_MULTIPLIER",
        "2.0"
    )
)

GAS_LIMIT_MULTIPLIER = float(
    os.getenv(
        "GAS_LIMIT_MULTIPLIER",
        "1.05"
    )
)

# ============================================================
# SEGURANÇA
# ============================================================

MAX_PERDA_DIARIA_USD = float(
    os.getenv(
        "MAX_PERDA_DIARIA_USD",
        "5.00"
    )
)

MAX_REVERTS_CONSECUTIVOS = int(
    os.getenv(
        "MAX_REVERTS_CONSECUTIVOS",
        "4"
    )
)

# ============================================================
# ETH
# ============================================================

ETH_USD_FALLBACK = float(
    os.getenv(
        "ETH_USD_FALLBACK",
        "3200"
    )
)

ETH_PRECO_CACHE_SEG = int(
    os.getenv(
        "ETH_PRECO_CACHE_SEG",
        "60"
    )
)

# ============================================================
# WETH
# ============================================================

WETH_BASE = Web3.to_checksum_address(
    "0x4200000000000000000000000000000000000006"
)

ETH_MINIMO = float(
    os.getenv(
        "ETH_MINIMO",
        "0.003"
    )
)

ETH_MINIMO_UNWRAP = float(
    os.getenv(
        "ETH_MINIMO_UNWRAP",
        "0.002"
    )
)

ETH_MAX_UNWRAP = float(
    os.getenv(
        "ETH_MAX_UNWRAP",
        "0.01"
    )
)

# ============================================================
# BEEFY
# ============================================================

BEEFY_API = os.getenv(
    "BEEFY_API",
    "https://api.beefy.finance"
).rstrip("/")


# ============================================================
# ABIs
# ============================================================

STRATEGY_ABI = [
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


WETH_ABI = [
    {
        "inputs": [],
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
    },
    {
        "inputs": [
            {
                "internalType": "uint256",
                "name": "wad",
                "type": "uint256"
            }
        ],
        "name": "withdraw",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function"
    }
]


# ============================================================
# ESTADO DO PAINEL
# ============================================================

lock = threading.RLock()
nonce_lock = threading.Lock()

painel = {
    "status": "INICIANDO",

    "modo": (
        "REAL BLINDADO (ON-CHAIN)"
        if MODO_REAL
        else "DRY-RUN"
    ),

    "rede": NOME_REDE,

    "bloco_atual": 0,

    "cofres_monitorados": 0,
    "cofres_ciclo": 0,

    "corridas_detectadas": 0,
    "corridas_tentadas": 0,
    "corridas_vencidas": 0,
    "corridas_perdidas": 0,
    "corridas_revertidas": 0,
    "corridas_pendentes": 0,

    "corridas_sem_margem": 0,

    "lucro_bruto_usd": 0.0,
    "lucro_liquido_usd": 0.0,

    "fundo_operacional_usd": 0.0,
    "lucro_livre_usd": 0.0,

    "gas_total_usd": 0.0,
    "gorjeta_total_usd": 0.0,

    "eth_usd": ETH_USD_FALLBACK,

    "perda_diaria_usd": 0.0,

    "reverts_consecutivos": 0,

    "circuit_breaker": False,

    "velocidade": 0.0,

    "ultimo_evento": "",
    "ultima_atualizacao": "",

    "operacoes": []
}


# ============================================================
# CACHE
# ============================================================

eth_cache = {
    "preco": ETH_USD_FALLBACK,
    "timestamp": 0
}

cofres_auditados_estado = {}


# ============================================================
# UTILIDADES
# ============================================================

def agora_brt():

    return datetime.now(
        timezone(
            timedelta(hours=-3)
        )
    )


def agora():

    return agora_brt().strftime(
        "%d/%m/%Y %H:%M:%S"
    )


def wei_para_eth(valor):

    return float(
        Web3.from_wei(
            int(valor),
            "ether"
        )
    )


def eth_para_wei(valor):

    return int(
        float(valor) * 10**18
    )


def usd_para_brl(valor):

    return (
        float(valor)
        * COTACAO_BRL
    )


def usd_para_wei_eth(
    usd,
    eth_usd
):

    if eth_usd <= 0:
        return 0

    return int(
        (
            float(usd)
            / eth_usd
        )
        * 10**18
    )


# ============================================================
# LOG
# ============================================================

def log(mensagem):

    texto = (
        f"[{agora()}] {mensagem}"
    )

    print(
        texto,
        flush=True
    )

    with lock:

        painel[
            "ultimo_evento"
        ] = texto

        painel[
            "ultima_atualizacao"
        ] = agora()


# ============================================================
# ETH
# ============================================================

def obter_preco_eth():

    agora_ts = time.time()

    if (
        agora_ts
        - eth_cache["timestamp"]
        < ETH_PRECO_CACHE_SEG
    ):

        return eth_cache["preco"]

    try:

        resposta = requests.get(
            "https://api.coinbase.com/v2/prices/ETH-USD/spot",
            timeout=TIMEOUT_RPC_SEG
        )

        resposta.raise_for_status()

        preco = float(
            resposta.json()[
                "data"
            ][
                "amount"
            ]
        )

        eth_cache[
            "preco"
        ] = preco

        eth_cache[
            "timestamp"
        ] = agora_ts

        with lock:

            painel[
                "eth_usd"
            ] = preco

        return preco

    except Exception as e:

        log(
            f"⚠️ Falha preço ETH: {e}"
        )

        return eth_cache[
            "preco"
        ]


# ============================================================
# GORJETA
# ============================================================

def obter_percentual_gorjeta(
    lucro_usd
):

    lucro_usd = float(
        lucro_usd
    )

    if (
        lucro_usd >= 0.60
        and lucro_usd <= 1.50
    ):

        return GORJETA_3

    if lucro_usd > 0.10:

        return GORJETA_2

    return GORJETA_1


def calcular_gorjeta_dinamica_wei(
    lucro_usd,
    eth_usd
):

    percentual = (
        obter_percentual_gorjeta(
            lucro_usd
        )
    )

    valor_usd = (
        lucro_usd
        * percentual
    )

    prioridade = (
        usd_para_wei_eth(
            valor_usd,
            eth_usd
        )
    )

    minimo = Web3.to_wei(
        MIN_PRIORITY_FEE_GWEI,
        "gwei"
    )

    maximo = Web3.to_wei(
        MAX_PRIORITY_FEE_GWEI,
        "gwei"
    )

    prioridade = max(
        minimo,
        min(
            prioridade,
            maximo
        )
    )

    return (
        prioridade,
        percentual,
        valor_usd
    )


# ============================================================
# BASE FEE
# ============================================================

def obter_base_fee(w3):

    try:

        bloco = w3.eth.get_block(
            "latest"
        )

        base_fee = bloco.get(
            "baseFeePerGas"
        )

        if base_fee is not None:

            return int(
                base_fee
            )

    except Exception:

        pass

    return int(
        w3.eth.gas_price
    )


# ============================================================
# GAS
# ============================================================

def calcular_gas_usd(
    gas_limit,
    max_fee_per_gas,
    eth_usd
):

    total_wei = (
        int(gas_limit)
        * int(max_fee_per_gas)
    )

    return (
        wei_para_eth(
            total_wei
        )
        * eth_usd
    )


# ============================================================
# CIRCUIT BREAKER
# ============================================================

def registrar_revert():

    with lock:

        painel[
            "corridas_revertidas"
        ] += 1

        painel[
            "reverts_consecutivos"
        ] += 1

        if (
            painel[
                "reverts_consecutivos"
            ]
            >= MAX_REVERTS_CONSECUTIVOS
        ):

            painel[
                "circuit_breaker"
            ] = True

            painel[
                "status"
            ] = "CIRCUIT BREAKER"

    log(
        "🔴 REVERT | "
        f"Consecutivos: "
        f"{painel['reverts_consecutivos']}"
    )


def registrar_vitoria():

    with lock:

        painel[
            "corridas_vencidas"
        ] += 1

        painel[
            "reverts_consecutivos"
        ] = 0


def registrar_perda():

    with lock:

        painel[
            "corridas_perdidas"
        ] += 1


# ============================================================
# BEEFY
# ============================================================

def carregar_cofres_base():

    try:

        resposta = requests.get(
            f"{BEEFY_API}/vaults",
            timeout=TIMEOUT_RPC_SEG
        )

        resposta.raise_for_status()

        dados = resposta.json()

        cofres = []

        for vault in dados:

            if not isinstance(
                vault,
                dict
            ):

                continue

            if not vault.get(
                "active",
                False
            ):

                continue

            cadeia = str(
                vault.get(
                    "chain",
                    ""
                )
            ).lower()

            if cadeia != "base":

                continue

            estrategia = (
                vault.get(
                    "strategy"
                )
                or vault.get(
                    "strategyAddress"
                )
            )

            if not estrategia:

                continue

            try:

                estrategia = (
                    Web3.to_checksum_address(
                        estrategia
                    )
                )

            except Exception:

                continue

            cofres.append({
                "id": vault.get(
                    "id",
                    ""
                ),

                "name": vault.get(
                    "name",
                    "Sem nome"
                ),

                "strategy": estrategia,

                "vault": (
                    vault.get(
                        "vaultAddress"
                    )
                    or vault.get(
                        "address"
                    )
                    or ""
                )
            })

            if (
                len(cofres)
                >= LIMITE_COFRES
            ):

                break

        log(
            "📦 Cofres Base carregados: "
            f"{len(cofres)}"
        )

        return cofres

    except Exception as e:

        log(
            f"🔴 Erro ao carregar cofres: {e}"
        )

        return []


# ============================================================
# CONTRACT
# ============================================================

def obter_strategy(
    w3,
    endereco
):

    return w3.eth.contract(
        address=endereco,
        abi=STRATEGY_ABI
    )


# ============================================================
# LEITURA DE OPORTUNIDADE
# ============================================================

def ler_oportunidade(
    w3,
    endereco_strategy
):

    strategy = obter_strategy(
        w3,
        endereco_strategy
    )

    paused = (
        strategy.functions
        .paused()
        .call()
    )

    last_harvest = (
        strategy.functions
        .lastHarvest()
        .call()
    )

    reward = (
        strategy.functions
        .callReward()
        .call()
    )

    return (
        strategy,
        bool(paused),
        int(last_harvest),
        int(reward)
    )


# ============================================================
# REWARD
# ============================================================

def calcular_reward_usd(
    reward_raw,
    eth_usd
):

    reward_eth = (
        float(reward_raw)
        / 10**18
    )

    return (
        reward_eth
        * eth_usd
        * DESCONTO_SLIPPAGE_REAL
    )


# ============================================================
# REGISTRO OPERAÇÃO
# ============================================================

def adicionar_operacao(
    resultado,
    cofre,
    bloco,
    reward=0,
    gas=0,
    tip=0,
    lucro=0,
    motivo="",
    tx_hash=""
):

    item = {

        "hora":
            agora_brt().strftime(
                "%H:%M:%S"
            ),

        "bloco":
            bloco,

        "cofre":
            cofre.get(
                "name",
                cofre.get(
                    "id",
                    ""
                )
            ),

        "resultado":
            resultado,

        "reward":
            round(
                reward,
                6
            ),

        "gas":
            round(
                gas,
                6
            ),

        "tip":
            round(
                tip,
                6
            ),

        "lucro":
            round(
                lucro,
                6
            ),

        "motivo":
            motivo,

        "tx":
            tx_hash
    }

    with lock:

        painel[
            "operacoes"
        ].insert(
            0,
            item
        )

        painel[
            "operacoes"
        ] = (
            painel[
                "operacoes"
            ][:100]
        )


# ============================================================
# VALIDAÇÃO FINAL
# ============================================================

def validacao_final(
    w3,
    strategy,
    executor,
    last_harvest_anterior
):

    try:

        if (
            strategy.functions
            .paused()
            .call()
        ):

            return (
                False,
                "PAUSADO",
                0
            )

        last_harvest_atual = (
            strategy.functions
            .lastHarvest()
            .call()
        )

        if int(
            last_harvest_atual
        ) != int(
            last_harvest_anterior
        ):

            return (
                False,
                "OUTRO_HARVEST_DETECTADO",
                0
            )

        reward_atual = (
            strategy.functions
            .callReward()
            .call()
        )

        if int(
            reward_atual
        ) <= 0:

            return (
                False,
                "REWARD_ZERO",
                0
            )

        # Simulação final on-chain.
        #
        # Não envia a transação.
        # Apenas verifica se o harvest ainda
        # é executável neste momento.

        strategy.functions.harvest().call({
            "from": executor
        })

        return (
            True,
            "OK",
            int(reward_atual)
        )

    except Exception as e:

        return (
            False,
            "FINAL_CHECK: "
            + str(e)[:180],
            0
        )


# ============================================================
# EXECUÇÃO REAL
# ============================================================

def executar_harvest_real(
    w3,
    strategy,
    executor,
    reward_usd_estimado,
    eth_usd
):

    try:

        # ----------------------------------------------------
        # GAS
        # ----------------------------------------------------

        gas_estimado = (
            strategy.functions
            .harvest()
            .estimate_gas({
                "from": executor
            })
        )

        gas_limit = int(
            gas_estimado
            * GAS_LIMIT_MULTIPLIER
        )

        base_fee = (
            obter_base_fee(w3)
        )

        (
            prioridade,
            percentual,
            tip_usd
        ) = calcular_gorjeta_dinamica_wei(
            reward_usd_estimado,
            eth_usd
        )

        max_fee = int(
            (
                base_fee
                * BASE_FEE_MULTIPLIER
            )
            + prioridade
        )

        gas_estimado_usd = (
            calcular_gas_usd(
                gas_limit,
                max_fee,
                eth_usd
            )
        )

        # ----------------------------------------------------
        # SALDO
        # ----------------------------------------------------

        saldo = int(
            w3.eth.get_balance(
                executor
            )
        )

        custo_maximo_wei = (
            gas_limit
            * max_fee
        )

        if saldo < (
            custo_maximo_wei
        ):

            return {
                "status":
                    "SEM_SALDO_GAS",

                "tx":
                    "",

                "gas":
                    gas_estimado_usd,

                "tip":
                    tip_usd,

                "erro":
                    "Saldo ETH insuficiente para gas."
            }

        # ----------------------------------------------------
        # NONCE
        # ----------------------------------------------------

        with nonce_lock:

            nonce = (
                w3.eth
                .get_transaction_count(
                    executor,
                    "pending"
                )
            )

            transacao = (
                strategy.functions
                .harvest()
                .build_transaction({

                    "from":
                        executor,

                    "nonce":
                        nonce,

                    "chainId":
                        CHAIN_ID,

                    "gas":
                        gas_limit,

                    "maxFeePerGas":
                        max_fee,

                    "maxPriorityFeePerGas":
                        prioridade,

                    "value":
                        0
                })
            )

            assinada = (
                w3.eth.account
                .sign_transaction(
                    transacao,
                    PRIVATE_KEY
                )
            )

            inicio_envio = (
                time.perf_counter()
            )

            tx_hash = (
                w3.eth
                .send_raw_transaction(
                    assinada.raw_transaction
                )
            )

            tempo_envio = (
                time.perf_counter()
                - inicio_envio
            )

        tx_hex = tx_hash.hex()

        log(
            "🚀 TX ENVIADA | "
            f"{tx_hex} | "
            f"{tempo_envio * 1000:.0f}ms | "
            f"tip=${tip_usd:.4f}"
        )

        # ----------------------------------------------------
        # RECEIPT
        # ----------------------------------------------------

        try:

            receipt = (
                w3.eth
                .wait_for_transaction_receipt(
                    tx_hash,
                    timeout=TIMEOUT_TX_SEG
                )
            )

        except Exception as e:

            log(
                "🟠 TX PENDENTE | "
                f"{tx_hex}"
            )

            return {

                "status":
                    "PENDENTE",

                "tx":
                    tx_hex,

                "gas":
                    gas_estimado_usd,

                "tip":
                    tip_usd,

                "erro":
                    str(e)
            }

        status = int(
            receipt.status
        )

        gas_used = int(
            receipt.gasUsed
        )

        effective_gas_price = int(
            receipt.get(
                "effectiveGasPrice",
                max_fee
            )
        )

        gas_real_wei = (
            gas_used
            * effective_gas_price
        )

        gas_real_usd = (
            wei_para_eth(
                gas_real_wei
            )
            * eth_usd
        )

        if status == 1:

            log(
                "🏆 CONFIRMADA ON-CHAIN | "
                f"{tx_hex} | "
                f"gas=${gas_real_usd:.4f}"
            )

            return {

                "status":
                    "VENCEU",

                "tx":
                    tx_hex,

                "gas":
                    gas_real_usd,

                "tip":
                    tip_usd,

                "erro":
                    ""
            }

        log(
            "🔴 REVERT ON-CHAIN | "
            f"{tx_hex}"
        )

        return {

            "status":
                "REVERT",

            "tx":
                tx_hex,

            "gas":
                gas_real_usd,

            "tip":
                tip_usd,

            "erro":
                "status=0"
        }

    except Exception as e:

        return {

            "status":
                "ERRO",

            "tx":
                "",

            "gas":
                0,

            "tip":
                0,

            "erro":
                str(e)[:500]
        }


# ============================================================
# PROCESSAMENTO DA CORRIDA
# ============================================================

def processar_corrida(
    w3,
    cofre,
    executor,
    eth_usd,
    bloco
):

    inicio = (
        time.perf_counter()
    )

    try:

        (
            strategy,
            pausado,
            last_harvest,
            reward_raw
        ) = ler_oportunidade(
            w3,
            cofre[
                "strategy"
            ]
        )

        if pausado:

            return

        reward_usd_estimado = (
            calcular_reward_usd(
                reward_raw,
                eth_usd
            )
        )

        # ----------------------------------------------------
        # FILTRO BRUTO
        # ----------------------------------------------------

        if (
            reward_usd_estimado
            < MARGEM_MINIMA_LUCRO_USD
        ):

            return

        if (
            reward_usd_estimado
            >
            TETO_ATAQUE_LUCRO_USD
            * 1.15
        ):

            return

        with lock:

            painel[
                "corridas_detectadas"
            ] += 1

        # ----------------------------------------------------
        # ESTIMATE GAS
        # ----------------------------------------------------

        try:

            gas_estimado = (
                strategy.functions
                .harvest()
                .estimate_gas({
                    "from":
                        executor
                })
            )

        except Exception as e:

            adicionar_operacao(
                "IGNORADO",
                cofre,
                bloco,
                reward=
                    reward_usd_estimado,
                motivo=
                    "GAS_ESTIMATE: "
                    + str(e)[:120]
            )

            return

        gas_limit = int(
            gas_estimado
            * GAS_LIMIT_MULTIPLIER
        )

        base_fee = (
            obter_base_fee(w3)
        )

        # ----------------------------------------------------
        # PRIMEIRA GORJETA
        # ----------------------------------------------------

        (
            prioridade,
            percentual,
            tip_usd
        ) = calcular_gorjeta_dinamica_wei(
            reward_usd_estimado,
            eth_usd
        )

        max_fee = int(
            (
                base_fee
                * BASE_FEE_MULTIPLIER
            )
            + prioridade
        )

        gas_usd_estimado = (
            calcular_gas_usd(
                gas_limit,
                max_fee,
                eth_usd
            )
        )

        lucro_antes_tip = (
            reward_usd_estimado
            - gas_usd_estimado
        )

        if (
            lucro_antes_tip
            < MARGEM_MINIMA_LUCRO_USD
        ):

            with lock:

                painel[
                    "corridas_sem_margem"
                ] += 1

            return

        # ----------------------------------------------------
        # RECALCULA GORJETA SOBRE LUCRO
        # ----------------------------------------------------

        (
            prioridade,
            percentual,
            tip_usd
        ) = calcular_gorjeta_dinamica_wei(
            lucro_antes_tip,
            eth_usd
        )

        max_fee = int(
            (
                base_fee
                * BASE_FEE_MULTIPLIER
            )
            + prioridade
        )

        gas_usd_estimado = (
            calcular_gas_usd(
                gas_limit,
                max_fee,
                eth_usd
            )
        )

        lucro_estimado = (
            reward_usd_estimado
            - gas_usd_estimado
            - tip_usd
        )

        if (
            lucro_estimado
            < MARGEM_MINIMA_LUCRO_USD
        ):

            with lock:

                painel[
                    "corridas_sem_margem"
                ] += 1

            return

        if (
            lucro_estimado
            > TETO_ATAQUE_LUCRO_USD
        ):

            return

        # ----------------------------------------------------
        # CANDIDATA
        # ----------------------------------------------------

        with lock:

            painel[
                "corridas_tentadas"
            ] += 1

        log(
            "🎯 CANDIDATA | "
            f"{cofre['name']} | "
            f"reward=${reward_usd_estimado:.4f} | "
            f"gas=${gas_usd_estimado:.4f} | "
            f"tip=${tip_usd:.4f} | "
            f"net=${lucro_estimado:.4f}"
        )

        # ----------------------------------------------------
        # VALIDACAO IMEDIATA
        # ----------------------------------------------------

        (
            valido,
            motivo,
            reward_final_raw
        ) = validacao_final(
            w3,
            strategy,
            executor,
            last_harvest
        )

        if not valido:

            if (
                motivo
                == "OUTRO_HARVEST_DETECTADO"
            ):

                registrar_perda()

                adicionar_operacao(
                    "PERDEU",
                    cofre,
                    bloco,
                    reward=
                        reward_usd_estimado,
                    motivo=
                        "Outro harvest chegou antes."
                )

                log(
                    "⚫ PERDEU CORRIDA | "
                    f"{cofre['name']} | "
                    "outro harvest detectado"
                )

            return

        # ----------------------------------------------------
        # REWARD FINAL
        # ----------------------------------------------------

        if (
            reward_final_raw
            > 0
        ):

            reward_usd_estimado = (
                calcular_reward_usd(
                    reward_final_raw,
                    eth_usd
                )
            )

        # ----------------------------------------------------
        # ENVIO REAL
        # ----------------------------------------------------

        resultado = (
            executar_harvest_real(
                w3,
                strategy,
                executor,
                reward_usd_estimado,
                eth_usd
            )
        )

        # ====================================================
        # VENCEU
        # ====================================================

        if (
            resultado["status"]
            == "VENCEU"
        ):

            registrar_vitoria()

            gas_real = (
                resultado["gas"]
            )

            # O custo efetivo da transação
            # já está refletido em gas_real.
            #
            # Não descontamos a gorjeta novamente.

            lucro_real = (
                reward_usd_estimado
                - gas_real
            )

            fundo_operacional = (
                lucro_real
                * PERCENTUAL_FUNDO_OPERACIONAL
            )

            lucro_livre = (
                lucro_real
                * PERCENTUAL_LUCRO_LIVRE
            )

            with lock:

                painel[
                    "lucro_bruto_usd"
                ] += (
                    reward_usd_estimado
                )

                painel[
                    "gas_total_usd"
                ] += (
                    gas_real
                )

                painel[
                    "gorjeta_total_usd"
                ] += (
                    resultado["tip"]
                )

                painel[
                    "lucro_liquido_usd"
                ] += (
                    lucro_real
                )

                painel[
                    "fundo_operacional_usd"
                ] += (
                    fundo_operacional
                )

                painel[
                    "lucro_livre_usd"
                ] += (
                    lucro_livre
                )

            adicionar_operacao(
                "VENCEU",
                cofre,
                bloco,
                reward=
                    reward_usd_estimado,
                gas=
                    gas_real,
                tip=
                    resultado["tip"],
                lucro=
                    lucro_real,
                motivo=
                    "CONFIRMADA_ON_CHAIN",
                tx_hash=
                    resultado["tx"]
            )

            log(
                "🏆 CORRIDA VENCIDA | "
                f"{cofre['name']} | "
                f"líquido=${lucro_real:.4f} | "
                f"30%=${fundo_operacional:.4f} | "
                f"70%=${lucro_livre:.4f}"
            )

            return

        # ====================================================
        # REVERT
        # ====================================================

        if (
            resultado["status"]
            == "REVERT"
        ):

            registrar_revert()

            with lock:

                painel[
                    "perda_diaria_usd"
                ] += (
                    resultado["gas"]
                )

            adicionar_operacao(
                "REVERTIDO",
                cofre,
                bloco,
                reward=
                    reward_usd_estimado,
                gas=
                    resultado["gas"],
                tip=
                    resultado["tip"],
                motivo=
                    resultado["erro"],
                tx_hash=
                    resultado["tx"]
            )

            return

        # ====================================================
        # PENDENTE
        # ====================================================

        if (
            resultado["status"]
            == "PENDENTE"
        ):

            with lock:

                painel[
                    "corridas_pendentes"
                ] += 1

            adicionar_operacao(
                "PENDENTE",
                cofre,
                bloco,
                reward=
                    reward_usd_estimado,
                gas=
                    resultado["gas"],
                tip=
                    resultado["tip"],
                motivo=
                    resultado["erro"],
                tx_hash=
                    resultado["tx"]
            )

            return

        # ====================================================
        # ERRO
        # ====================================================

        adicionar_operacao(
            "ERRO",
            cofre,
            bloco,
            reward=
                reward_usd_estimado,
            motivo=
                resultado["erro"]
        )

    except Exception as e:

        adicionar_operacao(
            "ERRO",
            cofre,
            bloco,
            motivo=
                str(e)[:250]
        )

        log(
            "⚠️ Erro processando "
            f"{cofre.get('name')}: "
            f"{str(e)[:250]}"
        )

    finally:

        duracao = (
            time.perf_counter()
            - inicio
        )

        if (
            duracao > 1.0
        ):

            log(
                "🐌 COFRE LENTO | "
                f"{cofre.get('name')} | "
                f"{duracao:.2f}s"
            )


# ============================================================
# HTML
# ============================================================

def gerar_html():

    with lock:

        dados = json.loads(
            json.dumps(
                painel
            )
        )

    linhas = ""

    for op in dados[
        "operacoes"
    ][:50]:

        resultado = (
            op["resultado"]
        )

        emoji = {

            "VENCEU":
                "🏆",

            "PERDEU":
                "⚫",

            "REVERTIDO":
                "🔴",

            "PENDENTE":
                "🟠",

            "IGNORADO":
                "⚪",

            "ERRO":
                "❌"

        }.get(
            resultado,
            "•"
        )

        linhas += f"""
<tr>

<td>
{op["hora"]}
</td>

<td>
{op["bloco"]}
</td>

<td>
{op["cofre"]}
</td>

<td>
{emoji} {resultado}
</td>

<td>
US$ {op["lucro"]:.4f}
</td>

<td>
Gas:
${op["gas"]:.4f}
<br>
Tip:
${op["tip"]:.4f}
</td>

<td>
{op["motivo"]}
</td>

</tr>
"""

    return f"""
<!DOCTYPE html>

<html lang="pt-BR">

<head>

<meta charset="UTF-8">

<meta
name="viewport"
content="width=device-width,initial-scale=1"
>

<meta
http-equiv="refresh"
content="5"
>

<title>
Base M2M Arena
</title>

<style>

* {{
    box-sizing:border-box;
}}

body {{
    margin:0;
    padding:18px;
    background:#070b12;
    color:#f8fafc;
    font-family:
        Arial,
        sans-serif;
}}

h1 {{
    margin:0;
}}

.header {{
    display:flex;
    justify-content:space-between;
    align-items:center;
    gap:20px;
}}

.status {{
    background:#15803d;
    padding:9px 16px;
    border-radius:30px;
    font-weight:bold;
}}

.sub {{
    color:#94a3b8;
    margin-top:7px;
}}

.grid {{
    display:grid;
    grid-template-columns:
        repeat(
            auto-fit,
            minmax(210px,1fr)
        );
    gap:12px;
    margin-top:20px;
}}

.card {{
    background:#111827;
    border:1px solid #273449;
    border-radius:15px;
    padding:16px;
}}

.card h3 {{
    color:#cbd5e1;
    font-size:12px;
    margin:0 0 10px;
}}

.big {{
    font-size:27px;
    font-weight:bold;
}}

.green {{
    color:#22c55e;
}}

.yellow {{
    color:#facc15;
}}

.red {{
    color:#ef4444;
}}

.blue {{
    color:#38bdf8;
}}

.gray {{
    color:#94a3b8;
}}

.panel {{
    margin-top:15px;
    background:#111827;
    border:1px solid #273449;
    border-radius:15px;
    padding:16px;
    overflow:auto;
}}

table {{
    width:100%;
    border-collapse:collapse;
    margin-top:12px;
}}

th,
td {{
    padding:9px;
    border-bottom:1px solid #273449;
    text-align:left;
    font-size:11px;
    vertical-align:top;
}}

th {{
    color:#94a3b8;
}}

</style>

</head>

<body>

<div class="header">

<div>

<h1>
⚡ Base M2M Arena
</h1>

<div class="sub">

{dados["modo"]}
|
Base
|
Bloco #{dados["bloco_atual"]}

</div>

</div>

<div class="status">
REAL ON-CHAIN
</div>

</div>


<div class="grid">

<div class="card">

<h3>
CORRIDAS VENCIDAS
</h3>

<div class="big green">

{dados["corridas_vencidas"]}

</div>

<div>

Lucro líquido:
US$ {dados["lucro_liquido_usd"]:.4f}

</div>

<div class="gray">

70% Livre:
US$ {dados["lucro_livre_usd"]:.4f}

</div>

</div>


<div class="card">

<h3>
FUNDO OPERACIONAL 30%
</h3>

<div class="big yellow">

US$ {dados["fundo_operacional_usd"]:.4f}

</div>

<div>

R$ {
    usd_para_brl(
        dados[
            "fundo_operacional_usd"
        ]
    ):.2f
}

</div>

<div class="gray">

Render • Kicknode • APIs • IAs • infraestrutura • melhorias

</div>

</div>


<div class="card">

<h3>
CONCORRENTE / REVERTIDO
</h3>

<div class="big red">

{dados["corridas_revertidas"]}

</div>

<div>

Perdidas:
{dados["corridas_perdidas"]}

</div>

<div>

Pendentes:
{dados["corridas_pendentes"]}

</div>

</div>


<div class="card">

<h3>
ALVOS NA FAIXA BLINDADA
</h3>

<div class="big blue">

{dados["corridas_detectadas"]}

</div>

<div>

Tentativas:
{dados["corridas_tentadas"]}

</div>

<div>

Sem margem:
{dados["corridas_sem_margem"]}

</div>

</div>


<div class="card">

<h3>
VELOCIDADE DE VARREDURA
</h3>

<div class="big">

{dados["velocidade"]:.2f}

</div>

<div>
cofres/segundo
</div>

<div class="gray">

Ciclo:
{dados["cofres_ciclo"]}

</div>

</div>


<div class="card">

<h3>
SEGURANÇA
</h3>

<div class="big">

{dados["reverts_consecutivos"]}

</div>

<div>
reverts consecutivos
</div>

<div class="gray">

Circuit breaker:

{
    "ACIONADO"
    if dados["circuit_breaker"]
    else "NORMAL"
}

</div>

</div>

</div>


<div class="panel">

<h3>
🏁 Disputa da Corrida
</h3>

<div class="gray">

Faixa:
US$ 0,03 → US$ 1,50

<br>

Gorjeta:
7,5% → 15% → 22%

<br>

Gas:
custo real separado

<br>

Lucro:
30% Fundo Operacional + 70% Livre

</div>

<table>

<thead>

<tr>

<th>
HORA
</th>

<th>
BLOCO
</th>

<th>
COFRE
</th>

<th>
RESULTADO
</th>

<th>
LUCRO
</th>

<th>
GAS / TIP
</th>

<th>
MOTIVO
</th>

</tr>

</thead>

<tbody>

{linhas}

</tbody>

</table>

</div>


<div class="panel">

<h3>
📡 Último evento
</h3>

<div class="gray">

{dados["ultimo_evento"]}

</div>

</div>


</body>

</html>
"""


# ============================================================
# HTTP SERVER
# ============================================================

class PainelHandler(
    BaseHTTPRequestHandler
):

    def do_GET(self):

        if self.path == "/":

            corpo = (
                gerar_html()
                .encode("utf-8")
            )

            self.send_response(
                200
            )

            self.send_header(
                "Content-Type",
                "text/html; charset=utf-8"
            )

            self.send_header(
                "Content-Length",
                str(len(corpo))
            )

            self.end_headers()

            self.wfile.write(
                corpo
            )

            return

        self.send_response(
            404
        )

        self.end_headers()

    def log_message(
        self,
        format,
        *args
    ):

        return


def iniciar_painel():

    porta = int(
        os.getenv(
            "PORT",
            "10000"
        )
    )

    servidor = HTTPServer(
        (
            "0.0.0.0",
            porta
        ),
        PainelHandler
    )

    log(
        f"🌐 Painel iniciado na porta {porta}"
    )

    servidor.serve_forever()


# ============================================================
# MOTOR
# ============================================================

def executar_motor():

    log(
        "🚀 BASE M2M ARENA"
    )

    log(
        "🔴 MODO REAL ON-CHAIN"
    )

    if not PRIVATE_KEY:

        raise RuntimeError(
            "PRIVATE_KEY não configurada."
        )

    # --------------------------------------------------------
    # WEB3
    # --------------------------------------------------------

    w3 = Web3(
        Web3.HTTPProvider(
            RPC_BASE,
            request_kwargs={
                "timeout":
                    TIMEOUT_RPC_SEG
            }
        )
    )

    if not w3.is_connected():

        raise RuntimeError(
            "Não foi possível conectar à Base."
        )

    log(
        "🟢 Conectado à Base."
    )

    # --------------------------------------------------------
    # CHAIN
    # --------------------------------------------------------

    chain_id = (
        w3.eth.chain_id
    )

    if chain_id != CHAIN_ID:

        raise RuntimeError(
            "Chain ID incorreto: "
            f"{chain_id}"
        )

    log(
        f"⛓️ Chain ID confirmado: "
        f"{chain_id}"
    )

    # --------------------------------------------------------
    # CARTEIRA
    # --------------------------------------------------------

    conta = (
        w3.eth.account
        .from_key(
            PRIVATE_KEY
        )
    )

    executor = (
        conta.address
    )

    saldo = (
        w3.eth.get_balance(
            executor
        )
    )

    log(
        "🔐 Carteira: "
        f"{executor}"
    )

    log(
        "💰 Saldo ETH: "
        f"{wei_para_eth(saldo):.8f}"
    )

    # --------------------------------------------------------
    # PAINEL
    # --------------------------------------------------------

    with lock:

        painel[
            "status"
        ] = "REAL ON-CHAIN"

    threading.Thread(
        target=iniciar_painel,
        daemon=True
    ).start()

    # --------------------------------------------------------
    # COFRES
    # --------------------------------------------------------

    cofres = (
        carregar_cofres_base()
    )

    if not cofres:

        raise RuntimeError(
            "Nenhum cofre Base encontrado."
        )

    with lock:

        painel[
            "cofres_monitorados"
        ] = len(cofres)

    log(
        f"🔎 Monitorando "
        f"{len(cofres)} cofres."
    )

    # --------------------------------------------------------
    # ÍNDICE ROUND-ROBIN
    # --------------------------------------------------------

    indice = 0

    # --------------------------------------------------------
    # LOOP
    # --------------------------------------------------------

    while True:

        ciclo_inicio = (
            time.perf_counter()
        )

        try:

            # ================================================
            # CIRCUIT BREAKER
            # ================================================

            with lock:

                bloqueado = (
                    painel[
                        "circuit_breaker"
                    ]
                )

            if bloqueado:

                log(
                    "🛑 CIRCUIT BREAKER ATIVO."
                )

                time.sleep(
                    10
                )

                continue

            # ================================================
            # BLOCO
            # ================================================

            bloco = (
                w3.eth.block_number
            )

            with lock:

                painel[
                    "bloco_atual"
                ] = bloco

            # ================================================
            # ETH
            # ================================================

            eth_usd = (
                obter_preco_eth()
            )

            # ================================================
            # LOTE
            # ================================================

            quantidade = min(
                LIMITE_COFRES_POR_CICLO,
                len(cofres)
            )

            lote = []

            for _ in range(
                quantidade
            ):

                cofre = (
                    cofres[
                        indice
                        % len(cofres)
                    ]
                )

                lote.append(
                    cofre
                )

                indice += 1

            with lock:

                painel[
                    "cofres_ciclo"
                ] = len(lote)

            # ================================================
            # PROCESSAMENTO
            # ================================================

            processamento_inicio = (
                time.perf_counter()
            )

            for cofre in lote:

                if (
                    time.perf_counter()
                    - ciclo_inicio
                    >= TEMPO_MAXIMO_CICLO_SEG
                ):

                    break

                strategy_address = (
                    cofre[
                        "strategy"
                    ]
                )

                try:

                    strategy = (
                        obter_strategy(
                            w3,
                            strategy_address
                        )
                    )

                    # ----------------------------------------
                    # LEITURA RÁPIDA
                    # ----------------------------------------

                    pausado = (
                        strategy.functions
                        .paused()
                        .call()
                    )

                    if pausado:

                        continue

                    last_harvest = (
                        strategy.functions
                        .lastHarvest()
                        .call()
                    )

                    # ----------------------------------------
                    # NÃO REPETIR MESMO ESTADO
                    # ----------------------------------------

                    chave = (
                        strategy_address
                    )

                    estado_anterior = (
                        cofres_auditados_estado
                        .get(chave)
                    )

                    if (
                        estado_anterior
                        == last_harvest
                    ):

                        continue

                    # ----------------------------------------
                    # REWARD
                    # ----------------------------------------

                    reward_raw = (
                        strategy.functions
                        .callReward()
                        .call()
                    )

                    # Guarda o estado somente
                    # depois de termos lido o reward.

                    cofres_auditados_estado[
                        chave
                    ] = last_harvest

                    reward_usd_estimado = (
                        calcular_reward_usd(
                            reward_raw,
                            eth_usd
                        )
                    )

                    # ----------------------------------------
                    # FILTRO ECONÔMICO
                    # ----------------------------------------

                    if (
                        reward_usd_estimado
                        < MARGEM_MINIMA_LUCRO_USD
                    ):

                        continue

                    if (
                        reward_usd_estimado
                        >
                        TETO_ATAQUE_LUCRO_USD
                        * 1.15
                    ):

                        continue

                    # ----------------------------------------
                    # PROCESSA
                    # ----------------------------------------

                    processar_corrida(
                        w3=w3,
                        cofre=cofre,
                        executor=executor,
                        eth_usd=eth_usd,
                        bloco=bloco
                    )

                    # ----------------------------------------
                    # INTERVALO
                    # ----------------------------------------

                    if (
                        INTERVALO_ENTRE_OPS_SEG
                        > 0
                    ):

                        time.sleep(
                            INTERVALO_ENTRE_OPS_SEG
                        )

                except Exception as e:

                    # Não derruba o motor inteiro
                    # por causa de um cofre.

                    log(
                        "⚠️ Falha cofre "
                        f"{cofre.get('name')}: "
                        f"{str(e)[:180]}"
                    )

                    continue

            # ================================================
            # VELOCIDADE
            # ================================================

            duracao = (
                time.perf_counter()
                - processamento_inicio
            )

            if duracao > 0:

                velocidade = (
                    len(lote)
                    / duracao
                )

                with lock:

                    painel[
                        "velocidade"
                    ] = velocidade

            # ================================================
            # LIMITE DE PERDA
            # ================================================

            with lock:

                perda = (
                    painel[
                        "perda_diaria_usd"
                    ]
                )

                if (
                    perda
                    >= MAX_PERDA_DIARIA_USD
                ):

                    painel[
                        "circuit_breaker"
                    ] = True

                    painel[
                        "status"
                    ] = "LIMITE DE PERDA"

                    log(
                        "🛑 LIMITE DE PERDA "
                        "DIÁRIA ATINGIDO."
                    )

            # ================================================
            # PAUSA CICLO
            # ================================================

            if (
                PAUSA_ENTRE_CICLOS_SEG
                > 0
            ):

                time.sleep(
                    PAUSA_ENTRE_CICLOS_SEG
                )

        except Exception as e:

            log(
                "🔴 ERRO NO MOTOR: "
                f"{str(e)[:300]}"
            )

            traceback.print_exc()

            time.sleep(
                2
            )


# ============================================================
# START
# ============================================================

if __name__ == "__main__":

    executar_motor()
