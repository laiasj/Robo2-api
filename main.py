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

MODO_REAL = os.getenv("MODO_REAL", "true").lower() == "true"

PRIVATE_KEY = os.getenv("PRIVATE_KEY", "").strip()

RPC_BASE = os.getenv(
    "RPC_BASE",
    "https://mainnet.base.org"
)

COTACAO_BRL = float(
    os.getenv("COTACAO_BRL", "5.80")
)

# ============================================================
# ECONOMIA
# ============================================================

MARGEM_MINIMA_LUCRO_USD = float(
    os.getenv("MARGEM_MINIMA_LUCRO_USD", "0.03")
)

TETO_ATAQUE_LUCRO_USD = float(
    os.getenv("TETO_ATAQUE_LUCRO_USD", "1.50")
)

DESCONTO_SLIPPAGE_REAL = float(
    os.getenv("DESCONTO_SLIPPAGE_REAL", "0.85")
)

# ============================================================
# GORJETA
# ============================================================

GORJETA_ATE_010 = 0.075
GORJETA_010_059 = 0.15
GORJETA_060_150 = 0.22

MIN_PRIORITY_FEE_GWEI = float(
    os.getenv("MIN_PRIORITY_FEE_GWEI", "0.001")
)

MAX_PRIORITY_FEE_GWEI = float(
    os.getenv("MAX_PRIORITY_FEE_GWEI", "0.25")
)

# ============================================================
# DIVISÃO DO LUCRO
# ============================================================

PERCENTUAL_FUNDO_OPERACIONAL = float(
    os.getenv("PERCENTUAL_FUNDO_OPERACIONAL", "0.30")
)

PERCENTUAL_LUCRO_LIVRE = float(
    os.getenv("PERCENTUAL_LUCRO_LIVRE", "0.70")
)

# Compatibilidade com versões anteriores
PERCENTUAL_FUNDO_INFRA = (
    PERCENTUAL_FUNDO_OPERACIONAL
)

# ============================================================
# VELOCIDADE
# ============================================================

INTERVALO_ENTRE_OPS_SEG = float(
    os.getenv("INTERVALO_ENTRE_OPS_SEG", "1.0")
)

PAUSA_ENTRE_CICLOS_SEG = float(
    os.getenv("PAUSA_ENTRE_CICLOS_SEG", "0.10")
)

INTERVALO_VARREDURA_SEG = float(
    os.getenv("INTERVALO_VARREDURA_SEG", "0.0")
)

LIMITE_COFRES = int(
    os.getenv("LIMITE_COFRES", "500")
)

LIMITE_COFRES_POR_CICLO = int(
    os.getenv("LIMITE_COFRES_POR_CICLO", "60")
)

TEMPO_MAXIMO_CICLO_SEG = float(
    os.getenv("TEMPO_MAXIMO_CICLO_SEG", "6.0")
)

# ============================================================
# RPC / TRANSAÇÃO
# ============================================================

TIMEOUT_RPC_SEG = float(
    os.getenv("TIMEOUT_RPC_SEG", "5.0")
)

TIMEOUT_TX_SEG = float(
    os.getenv("TIMEOUT_TX_SEG", "45")
)

BASE_FEE_MULTIPLIER = float(
    os.getenv("BASE_FEE_MULTIPLIER", "2.0")
)

GAS_LIMIT_MULTIPLIER = float(
    os.getenv("GAS_LIMIT_MULTIPLIER", "1.05")
)

# ============================================================
# SEGURANÇA
# ============================================================

MAX_PERDA_DIARIA_USD = float(
    os.getenv("MAX_PERDA_DIARIA_USD", "5.00")
)

MAX_REVERTS_CONSECUTIVOS = int(
    os.getenv("MAX_REVERTS_CONSECUTIVOS", "4")
)

# ============================================================
# ETH
# ============================================================

ETH_USD_FALLBACK = float(
    os.getenv("ETH_USD_FALLBACK", "3200")
)

ETH_PRECO_CACHE_SEG = int(
    os.getenv("ETH_PRECO_CACHE_SEG", "60")
)

# ============================================================
# RECOMPENSA
# ============================================================

RECOMPENSA_DECIMAIS = int(
    os.getenv("RECOMPENSA_DECIMAIS", "18")
)

# ============================================================
# WETH
# ============================================================

WETH_BASE = Web3.to_checksum_address(
    "0x4200000000000000000000000000000000000006"
)

ETH_MINIMO = float(
    os.getenv("ETH_MINIMO", "0.003")
)

ETH_MINIMO_UNWRAP = float(
    os.getenv("ETH_MINIMO_UNWRAP", "0.002")
)

ETH_MAX_UNWRAP = float(
    os.getenv("ETH_MAX_UNWRAP", "0.01")
)

# IMPORTANTE:
# deixamos desligado por padrão para não criar
# uma transação extra automaticamente.
AUTO_UNWRAP_WETH = (
    os.getenv(
        "AUTO_UNWRAP_WETH",
        "false"
    ).lower() == "true"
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
# ESTADO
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
# PREÇO ETH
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

        return GORJETA_060_150

    if lucro_usd > 0.10:

        return GORJETA_010_059

    return GORJETA_ATE_010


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
# GAS USD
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
# BEEFY - EXTRAÇÃO ROBUSTA
# ============================================================

def extrair_lista_vaults(payload):

    if isinstance(
        payload,
        list
    ):

        return payload

    if not isinstance(
        payload,
        dict
    ):

        return []

    # Possíveis formatos de API

    for chave in (
        "vaults",
        "data",
        "results",
        "items"
    ):

        valor = payload.get(
            chave
        )

        if isinstance(
            valor,
            list
        ):

            return valor

    # Algumas APIs podem retornar
    # um objeto indexado pelo ID.

    candidatos = []

    for valor in payload.values():

        if isinstance(
            valor,
            list
        ):

            candidatos.extend(
                valor
            )

    return candidatos


def encontrar_valor(
    objeto,
    chaves
):

    if not isinstance(
        objeto,
        dict
    ):

        return None

    for chave in chaves:

        valor = objeto.get(
            chave
        )

        if valor not in (
            None,
            "",
            False
        ):

            return valor

    return None


def extrair_strategy(vault):

    # Campos diretos

    valor = encontrar_valor(
        vault,
        [
            "strategy",
            "strategyAddress",
            "strategy_address"
        ]
    )

    if valor:

        return valor

    # Campos aninhados

    for chave in (
        "strategy",
        "strategyData"
    ):

        bloco = vault.get(
            chave
        )

        if isinstance(
            bloco,
            dict
        ):

            valor = encontrar_valor(
                bloco,
                [
                    "address",
                    "strategyAddress"
                ]
            )

            if valor:

                return valor

    return None


def extrair_chain(vault):

    valor = encontrar_valor(
        vault,
        [
            "chain",
            "network",
            "chainId"
        ]
    )

    if valor is None:

        return ""

    return str(
        valor
    ).lower().strip()


def extrair_nome(vault):

    valor = encontrar_valor(
        vault,
        [
            "name",
            "displayName",
            "id",
            "vaultId"
        ]
    )

    if valor:

        return str(
            valor
        )

    return "Vault sem nome"


def carregar_cofres_base():

    endpoints = [
        f"{BEEFY_API}/vaults",
        f"{BEEFY_API}/api/vaults"
    ]

    ultimo_erro = ""

    for endpoint in endpoints:

        try:

            log(
                "🌐 Consultando Beefy: "
                f"{endpoint}"
            )

            resposta = requests.get(
                endpoint,
                timeout=15
            )

            log(
                "🌐 Beefy HTTP "
                f"{resposta.status_code}"
            )

            resposta.raise_for_status()

            payload = (
                resposta.json()
            )

            vaults = (
                extrair_lista_vaults(
                    payload
                )
            )

            log(
                "📦 Registros recebidos da Beefy: "
                f"{len(vaults)}"
            )

            if not vaults:

                continue

            cofres = []

            chains_detectadas = {}

            for vault in vaults:

                chain = (
                    extrair_chain(
                        vault
                    )
                )

                chains_detectadas[
                    chain
                ] = (
                    chains_detectadas.get(
                        chain,
                        0
                    )
                    + 1
                )

                # Aceita Base por nome
                # ou pelo chain ID.

                base = (
                    chain == "base"
                    or chain == "8453"
                )

                if not base:

                    continue

                strategy = (
                    extrair_strategy(
                        vault
                    )
                )

                if not strategy:

                    continue

                try:

                    strategy = (
                        Web3.to_checksum_address(
                            strategy
                        )
                    )

                except Exception:

                    continue

                cofres.append({

                    "id":
                        str(
                            encontrar_valor(
                                vault,
                                [
                                    "id",
                                    "vaultId"
                                ]
                            )
                            or ""
                        ),

                    "name":
                        extrair_nome(
                            vault
                        ),

                    "strategy":
                        strategy,

                    "vault":
                        str(
                            encontrar_valor(
                                vault,
                                [
                                    "vaultAddress",
                                    "address"
                                ]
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
                "🔎 Chains detectadas: "
                + json.dumps(
                    chains_detectadas
                )
            )

            log(
                "🟢 Cofres Base encontrados: "
                f"{len(cofres)}"
            )

            # Mostra alguns exemplos
            # para diagnóstico.

            for exemplo in cofres[:5]:

                log(
                    "   └─ "
                    f"{exemplo['name']} | "
                    f"{exemplo['strategy']}"
                )

            if cofres:

                return cofres

        except Exception as e:

            ultimo_erro = str(
                e
            )

            log(
                "⚠️ Falha endpoint Beefy: "
                f"{ultimo_erro[:250]}"
            )

    log(
        "🔴 NÃO FOI POSSÍVEL CARREGAR "
        "COFRES DA BASE."
    )

    if ultimo_erro:

        log(
            "🔴 Último erro: "
            f"{ultimo_erro[:300]}"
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
# REWARD USD
# ============================================================

def calcular_reward_usd(
    reward_raw,
    eth_usd
):

    reward_eth = (
        float(reward_raw)
        / (
            10 ** RECOMPENSA_DECIMAIS
        )
    )

    return (
        reward_eth
        * eth_usd
        * DESCONTO_SLIPPAGE_REAL
    )


# ============================================================
# REGISTRO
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

        pausado = (
            strategy.functions
            .paused()
            .call()
        )

        if pausado:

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

        if (
            int(last_harvest_atual)
            != int(last_harvest_anterior)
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

        if (
            int(reward_atual)
            <= 0
        ):

            return (
                False,
                "REWARD_ZERO",
                0
            )

        # Simulação final:
        # não envia a TX.

        strategy.functions.harvest().call({
            "from":
                executor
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

        gas_estimado = (
            strategy.functions
            .harvest()
            .estimate_gas({
                "from":
                    executor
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

        saldo = int(
            w3.eth.get_balance(
                executor
            )
        )

        custo_maximo_wei = (
            gas_limit
            * max_fee
        )

        if (
            saldo
            < custo_maximo_wei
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
                    "Saldo ETH insuficiente."
            }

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

            inicio = (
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
                - inicio
            )

        tx_hex = (
            tx_hash.hex()
        )

        log(
            "🚀 TX ENVIADA | "
            f"{tx_hex} | "
            f"{tempo_envio * 1000:.0f}ms | "
            f"priority={Web3.from_wei(prioridade, 'gwei'):.4f} gwei"
        )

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
# PROCESSAMENTO
# ============================================================

def processar_corrida(
    w3,
    cofre,
    executor,
    eth_usd,
    bloco
):

    try:

        strategy = (
            obter_strategy(
                w3,
                cofre[
                    "strategy"
                ]
            )
        )

        pausado = (
            strategy.functions
            .paused()
            .call()
        )

        if pausado:

            return

        last_harvest = (
            strategy.functions
            .lastHarvest()
            .call()
        )

        reward_raw = (
            strategy.functions
            .callReward()
            .call()
        )

        reward_usd = (
            calcular_reward_usd(
                reward_raw,
                eth_usd
            )
        )

        if (
            reward_usd
            < MARGEM_MINIMA_LUCRO_USD
        ):

            return

        if (
            reward_usd
            > (
                TETO_ATAQUE_LUCRO_USD
                * 1.15
            )
        ):

            return

        with lock:

            painel[
                "corridas_detectadas"
            ] += 1

        # ----------------------------------------------------
        # GAS ESTIMATE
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
                    reward_usd,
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

        (
            prioridade,
            percentual,
            tip_usd
        ) = calcular_gorjeta_dinamica_wei(
            reward_usd,
            eth_usd
        )

        max_fee = int(
            (
                base_fee
                * BASE_FEE_MULTIPLIER
            )
            + prioridade
        )

        gas_usd = (
            calcular_gas_usd(
                gas_limit,
                max_fee,
                eth_usd
            )
        )

        lucro_pre_tip = (
            reward_usd
            - gas_usd
        )

        if (
            lucro_pre_tip
            < MARGEM_MINIMA_LUCRO_USD
        ):

            with lock:

                painel[
                    "corridas_sem_margem"
                ] += 1

            return

        # ----------------------------------------------------
        # TIP DINÂMICA FINAL
        # ----------------------------------------------------

        (
            prioridade,
            percentual,
            tip_usd
        ) = calcular_gorjeta_dinamica_wei(
            lucro_pre_tip,
            eth_usd
        )

        max_fee = int(
            (
                base_fee
                * BASE_FEE_MULTIPLIER
            )
            + prioridade
        )

        gas_usd = (
            calcular_gas_usd(
                gas_limit,
                max_fee,
                eth_usd
            )
        )

        lucro_estimado = (
            reward_usd
            - gas_usd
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

        log(
            "🎯 CANDIDATA | "
            f"{cofre['name']} | "
            f"reward=${reward_usd:.4f} | "
            f"gas=${gas_usd:.4f} | "
            f"tip=${tip_usd:.4f} | "
            f"net=${lucro_estimado:.4f}"
        )

        with lock:

            painel[
                "corridas_tentadas"
            ] += 1

        # ----------------------------------------------------
        # FINAL CHECK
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
                        reward_usd,
                    motivo=
                        "Outro harvest chegou primeiro."
                )

                log(
                    "⚫ PERDEU | "
                    f"{cofre['name']} | "
                    "outro harvest chegou primeiro"
                )

            return

        if (
            reward_final_raw
            > 0
        ):

            reward_usd = (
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
                reward_usd,
                eth_usd
            )
        )

        # ----------------------------------------------------
        # VENCEU
        # ----------------------------------------------------

        if (
            resultado["status"]
            == "VENCEU"
        ):

            with lock:

                painel[
                    "corridas_vencidas"
                ] += 1

                painel[
                    "reverts_consecutivos"
                ] = 0

            gas_real = (
                resultado["gas"]
            )

            # A taxa efetivamente paga pela TX
            # já está em gas_real.
            #
            # Não descontar tip novamente.

            lucro_real = (
                reward_usd
                - gas_real
            )

            fundo = (
                lucro_real
                * PERCENTUAL_FUNDO_OPERACIONAL
            )

            livre = (
                lucro_real
                * PERCENTUAL_LUCRO_LIVRE
            )

            with lock:

                painel[
                    "lucro_bruto_usd"
                ] += reward_usd

                painel[
                    "gas_total_usd"
                ] += gas_real

                painel[
                    "gorjeta_total_usd"
                ] += resultado[
                    "tip"
                ]

                painel[
                    "lucro_liquido_usd"
                ] += lucro_real

                painel[
                    "fundo_operacional_usd"
                ] += fundo

                painel[
                    "lucro_livre_usd"
                ] += livre

            adicionar_operacao(
                "VENCEU",
                cofre,
                bloco,
                reward=
                    reward_usd,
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
                f"net=${lucro_real:.4f} | "
                f"30%=${fundo:.4f} | "
                f"70%=${livre:.4f}"
            )

            return

        # ----------------------------------------------------
        # REVERT
        # ----------------------------------------------------

        if (
            resultado["status"]
            == "REVERT"
        ):

            with lock:

                painel[
                    "corridas_revertidas"
                ] += 1

                painel[
                    "reverts_consecutivos"
                ] += 1

                painel[
                    "perda_diaria_usd"
                ] += resultado[
                    "gas"
                ]

                if (
                    painel[
                        "reverts_consecutivos"
                    ]
                    >= MAX_REVERTS_CONSECUTIVOS
                ):

                    painel[
                        "circuit_breaker"
                    ] = True

            adicionar_operacao(
                "REVERTIDO",
                cofre,
                bloco,
                reward=
                    reward_usd,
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

        # ----------------------------------------------------
        # PENDENTE
        # ----------------------------------------------------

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
                    reward_usd,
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

        # ----------------------------------------------------
        # OUTRO ERRO
        # ----------------------------------------------------

        adicionar_operacao(
            "ERRO",
            cofre,
            bloco,
            reward=
                reward_usd,
            motivo=
                resultado["erro"]
        )

    except Exception as e:

        log(
            "⚠️ Erro no cofre "
            f"{cofre.get('name')}: "
            f"{str(e)[:250]}"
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
            op["resultado"],
            "•"
        )

        linhas += f"""
<tr>
<td>{op["hora"]}</td>
<td>{op["bloco"]}</td>
<td>{op["cofre"]}</td>
<td>{emoji} {op["resultado"]}</td>
<td>US$ {op["lucro"]:.4f}</td>
<td>
Gas: ${op["gas"]:.4f}<br>
Tip: ${op["tip"]:.4f}
</td>
<td>{op["motivo"]}</td>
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

<title>Base M2M Arena</title>

<style>

* {{
box-sizing:border-box;
}}

body {{
margin:0;
padding:18px;
background:#070b12;
color:#f8fafc;
font-family:Arial,sans-serif;
}}

.header {{
display:flex;
justify-content:space-between;
align-items:center;
gap:20px;
}}

h1 {{
margin:0;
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
repeat(auto-fit,minmax(210px,1fr));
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

th,td {{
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

<h1>⚡ Base M2M Arena</h1>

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

R$
{
    usd_para_brl(
        dados[
            "fundo_operacional_usd"
        ]
    ):.2f
}

</div>

<div class="gray">

Render • Kicknode • APIs • IAs • Infraestrutura • Melhorias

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

Fundo operacional:
30%

<br>

Lucro livre:
70%

</div>

<table>

<thead>

<tr>

<th>HORA</th>
<th>BLOCO</th>
<th>COFRE</th>
<th>RESULTADO</th>
<th>LUCRO</th>
<th>GAS / TIP</th>
<th>MOTIVO</th>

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
# SERVIDOR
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
# MOTOR PRINCIPAL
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
        "⛓️ Chain ID confirmado: "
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
    # BEEFY
    # --------------------------------------------------------

    cofres = (
        carregar_cofres_base()
    )

    # --------------------------------------------------------
    # NÃO SEGUE PARA REAL SE NÃO HOUVER COFRES
    # --------------------------------------------------------

    if not cofres:

        with lock:

            painel[
                "status"
            ] = "ERRO BEEFY"

        raise RuntimeError(
            "Nenhum cofre Base foi carregado. "
            "Motor interrompido antes de qualquer TX."
        )

    with lock:

        painel[
            "cofres_monitorados"
        ] = len(cofres)

    log(
        "🟢 MOTOR LIBERADO | "
        f"{len(cofres)} cofres Base"
    )

    # --------------------------------------------------------
    # LOOP
    # --------------------------------------------------------

    indice = 0

    while True:

        ciclo_inicio = (
            time.perf_counter()
        )

        try:

            with lock:

                if painel[
                    "circuit_breaker"
                ]:

                    bloqueado = True

                else:

                    bloqueado = False

            if bloqueado:

                log(
                    "🛑 CIRCUIT BREAKER ATIVO."
                )

                time.sleep(
                    10
                )

                continue

            bloco = (
                w3.eth.block_number
            )

            with lock:

                painel[
                    "bloco_atual"
                ] = bloco

            eth_usd = (
                obter_preco_eth()
            )

            quantidade = min(
                LIMITE_COFRES_POR_CICLO,
                len(cofres)
            )

            lote = []

            for _ in range(
                quantidade
            ):

                lote.append(
                    cofres[
                        indice
                        % len(cofres)
                    ]
                )

                indice += 1

            with lock:

                painel[
                    "cofres_ciclo"
                ] = len(lote)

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

                try:

                    strategy = (
                        obter_strategy(
                            w3,
                            cofre[
                                "strategy"
                            ]
                        )
                    )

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

                    chave = (
                        cofre[
                            "strategy"
                        ]
                    )

                    estado_anterior = (
                        cofres_auditados_estado
                        .get(
                            chave
                        )
                    )

                    if (
                        estado_anterior
                        == last_harvest
                    ):

                        continue

                    reward_raw = (
                        strategy.functions
                        .callReward()
                        .call()
                    )

                    cofres_auditados_estado[
                        chave
                    ] = last_harvest

                    reward_usd = (
                        calcular_reward_usd(
                            reward_raw,
                            eth_usd
                        )
                    )

                    if (
                        reward_usd
                        < MARGEM_MINIMA_LUCRO_USD
                    ):

                        continue

                    if (
                        reward_usd
                        >
                        TETO_ATAQUE_LUCRO_USD
                        * 1.15
                    ):

                        continue

                    processar_corrida(
                        w3,
                        cofre,
                        executor,
                        eth_usd,
                        bloco
                    )

                    # O intervalo fica apenas
                    # depois de uma oportunidade
                    # realmente processada.
                    #
                    # Não colocamos 1 segundo
                    # entre todos os cofres.

                    if (
                        INTERVALO_ENTRE_OPS_SEG
                        > 0
                    ):

                        time.sleep(
                            INTERVALO_ENTRE_OPS_SEG
                        )

                except Exception as e:

                    log(
                        "⚠️ Falha cofre "
                        f"{cofre.get('name')}: "
                        f"{str(e)[:180]}"
                    )

                    continue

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

            # ------------------------------------------------
            # LIMITE DIÁRIO
            # ------------------------------------------------

            with lock:

                if (
                    painel[
                        "perda_diaria_usd"
                    ]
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

            if (
                PAUSA_ENTRE_CICLOS_SEG
                > 0
            ):

                time.sleep(
                    PAUSA_ENTRE_CICLOS_SEG
                )

        except Exception as e:

            log(
                "🔴 ERRO MOTOR: "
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
