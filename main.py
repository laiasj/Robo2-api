import os
import csv
import json
import time
import hashlib
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone, timedelta
from statistics import mean, median

import requests
from web3 import Web3


# ============================================================
# BASE ARBITRAGE SIMULATOR V3 (COM LOOP DE TRANSAÇÃO)
# SIMULAÇÃO DE EXECUÇÃO — ZERO TRANSAÇÕES REAIS POR PADRÃO
# ============================================================

# ============================================================
# TRAVAS ABSOLUTAS
# ============================================================

EXECUTAR_TX = False
MODO_REAL = False
PRIVATE_KEY = ""

SIMULACAO_EXECUCAO = True
INTERVALO_LOOP_TX_SEG = max(
    0.5,
    float(os.getenv("INTERVALO_LOOP_TX_SEG", "2.0")),
)

assert EXECUTAR_TX is False
assert MODO_REAL is False
assert PRIVATE_KEY == ""
assert SIMULACAO_EXECUCAO is True


# ============================================================
# CONFIGURAÇÃO
# ============================================================

CHAIN_ID = 8453
NETWORK = "Base"

RPC_BASE = os.getenv(
    "RPC_BASE",
    "https://mainnet.base.org",
).strip()

TIMEOUT_RPC = float(
    os.getenv("TIMEOUT_RPC_SEG", "8")
)

PORT = int(
    os.getenv("PORT", "10000")
)

INTERVALO_SCANNER = max(
    1.0,
    float(os.getenv("INTERVALO_SCANNER_SEG", "2.0")),
)

INTERVALO_PRECO_ETH = max(
    10,
    int(os.getenv("INTERVALO_PRECO_ETH_SEG", "30")),
)


# ============================================================
# TAMANHOS TESTADOS
# ============================================================

TAMANHOS_USDC = [
    10,
    25,
    50,
    100,
    250,
    500,
    1000,
]


# ============================================================
# FILTROS ECONÔMICOS
# ============================================================

LUCRO_MINIMO_USD = float(
    os.getenv("LUCRO_MINIMO_USD", "0.05")
)

MARGEM_SEGURANCA_USD = float(
    os.getenv("MARGEM_SEGURANCA_USD", "0.02")
)

DESCONTO_SLIPPAGE_PCT = min(
    0.50,
    max(
        0.0,
        float(
            os.getenv(
                "DESCONTO_SLIPPAGE_PCT",
                "0.10",
            )
        ),
    ),
)

SPREAD_MINIMO_PCT = float(
    os.getenv(
        "SPREAD_MINIMO_PCT",
        "0.05",
    )
)

MAX_GAS_UNITS = int(
    os.getenv(
        "MAX_GAS_UNITS",
        "300000",
    )
)


# ============================================================
# TEMPO DE OBSERVAÇÃO
# ============================================================

TIMEOUT_OPORTUNIDADE_MS = int(
    os.getenv(
        "TIMEOUT_OPORTUNIDADE_MS",
        "5000",
    )
)

MINIMO_PERSISTENCIA_MS = int(
    os.getenv(
        "MINIMO_PERSISTENCIA_MS",
        "1000",
    )
)

MAX_HISTORICO = int(
    os.getenv(
        "MAX_HISTORICO",
        "1000",
    )
)


# ============================================================
# ARQUIVOS
# ============================================================

ARQUIVO_JSONL = os.getenv(
    "ARQUIVO_JSONL",
    "base_simulacao_oportunidades.jsonl",
).strip()

ARQUIVO_CSV = os.getenv(
    "ARQUIVO_CSV",
    "base_simulacao_oportunidades.csv",
).strip()

ARQUIVO_RESUMO = os.getenv(
    "ARQUIVO_RESUMO",
    "base_simulacao_resumo.json",
).strip()


# ============================================================
# ENDEREÇOS BASE
# ============================================================

WETH = Web3.to_checksum_address(
    "0x4200000000000000000000000000000000000006"
)

USDC = Web3.to_checksum_address(
    "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
)

CBBTC = Web3.to_checksum_address(
    "0xcbB7C0000aB88B473b1f5aFd9ef808440eed33Bf"
)


# ============================================================
# UNISWAP V3
# ============================================================

UNISWAP_V3_FACTORY = Web3.to_checksum_address(
    "0x33128a8fC17869897dcE68Ed026d694621f6FDfD"
)

UNISWAP_QUOTER_V2 = Web3.to_checksum_address(
    "0x3d4e44Eb1374240CE5F1B871ab261CD16335B76a"
)


# ============================================================
# AERODROME
# ============================================================

AERO_ROUTER = Web3.to_checksum_address(
    "0xcF77a3Ba9A5CA399B7c97c74d54e5b1Beb874E43"
)

AERO_FACTORY = Web3.to_checksum_address(
    "0x420DD381b31aEf6683db6B902084cB0FFECe40Da"
)


# ============================================================
# ABIs
# ============================================================

ABI_UNISWAP_FACTORY = [
    {
        "inputs": [
            {"internalType": "address", "name": "tokenA", "type": "address"},
            {"internalType": "address", "name": "tokenB", "type": "address"},
            {"internalType": "uint24", "name": "fee", "type": "uint24"},
        ],
        "name": "getPool",
        "outputs": [{"internalType": "address", "name": "pool", "type": "address"}],
        "stateMutability": "view",
        "type": "function",
    }
]


ABI_UNISWAP_QUOTER = [
    {
        "inputs": [
            {
                "components": [
                    {"internalType": "address", "name": "tokenIn", "type": "address"},
                    {"internalType": "address", "name": "tokenOut", "type": "address"},
                    {"internalType": "uint256", "name": "amountIn", "type": "uint256"},
                    {"internalType": "uint24", "name": "fee", "type": "uint24"},
                    {"internalType": "uint160", "name": "sqrtPriceLimitX96", "type": "uint160"},
                ],
                "internalType": "struct IQuoterV2.QuoteExactInputSingleParams",
                "name": "params",
                "type": "tuple",
            }
        ],
        "name": "quoteExactInputSingle",
        "outputs": [
            {"internalType": "uint256", "name": "amountOut", "type": "uint256"},
            {"internalType": "uint160", "name": "sqrtPriceX96After", "type": "uint160"},
            {"internalType": "uint32", "name": "initializedTicksCrossed", "type": "uint32"},
            {"internalType": "uint256", "name": "gasEstimate", "type": "uint256"},
        ],
        "stateMutability": "nonpayable",
        "type": "function",
    }
]


ABI_AERO_ROUTER = [
    {
        "inputs": [
            {"internalType": "uint256", "name": "amountIn", "type": "uint256"},
            {
                "components": [
                    {"internalType": "address", "name": "from", "type": "address"},
                    {"internalType": "address", "name": "to", "type": "address"},
                    {"internalType": "bool", "name": "stable", "type": "bool"},
                    {"internalType": "address", "name": "factory", "type": "address"},
                ],
                "internalType": "struct IRouter.Route[]",
                "name": "routes",
                "type": "tuple[]",
            },
        ],
        "name": "getAmountsOut",
        "outputs": [
            {"internalType": "uint256[]", "name": "amounts", "type": "uint256[]"}
        ],
        "stateMutability": "view",
        "type": "function",
    }
]


# ============================================================
# ESTADO
# ============================================================

FUSO_BRASILIA = timezone(timedelta(hours=-3))

w3 = None

lock_estado = threading.RLock()
lock_disco = threading.Lock()

cache_eth = {
    "usd": 0.0,
    "timestamp": 0.0,
}

tokens = {
    "USDC": {"address": USDC, "decimals": 6},
    "WETH": {"address": WETH, "decimals": 18},
    "cbBTC": {"address": CBBTC, "decimals": 8},
}

rotas = [
    {"nome": "USDC-WETH-USDC", "meio": "WETH"},
    {"nome": "USDC-cbBTC-USDC", "meio": "cbBTC"},
]

UNISWAP_FEES = [100, 500, 3000, 10000]
AERO_POOL_TYPES = [False, True]

oportunidades_ativas = {}
historico = []
fila_transacoes = []
historico_transacoes = []

painel = {
    "modo": "SIMULAÇÃO DE EXECUÇÃO — ZERO TRANSAÇÕES",
    "status": "Inicializando...",
    "rpc": RPC_BASE,
    "chain_id": CHAIN_ID,
    "bloco": 0,
    "ciclo": 0,
    "eth_usd": 0.0,
    "ultima_atualizacao": "",
    "resumo": {
        "quotes": 0,
        "oportunidades": 0,
        "viaveis": 0,
        "persistentes": 0,
        "desaparecidas": 0,
        "lucro_teorico_usd": 0.0,
        "melhor_lucro_usd": 0.0,
        "duracao_media_ms": 0,
        "duracao_mediana_ms": 0,
        "tx_simuladas": 0,
    },
    "ultimas": [],
    "transacoes": [],
}


# ============================================================
# CSV
# ============================================================

CAMPOS_CSV = [
    "timestamp",
    "block_number",
    "opportunity_id",
    "rota",
    "capital_usdc",
    "ativo_intermediario",
    "meio_token_quantidade",
    "dex_1",
    "dex_2",
    "quote_1_usdc",
    "quote_final_usdc",
    "lucro_bruto_usd",
    "spread_bruto_pct",
    "gas_units",
    "gas_usd",
    "slippage_reserva_usd",
    "margem_seguranca_usd",
    "lucro_apos_gas_usd",
    "lucro_liquido_usd",
    "executaria_hipoteticamente",
    "motivo",
    "primeira_deteccao",
    "ultima_deteccao",
    "duracao_ms",
    "observacoes",
    "desapareceu",
]


# ============================================================
# UTILITÁRIOS
# ============================================================

def agora():
    return datetime.now(FUSO_BRASILIA)


def iso_ms():
    return agora().strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "-03:00"


def usd(valor):
    return round(float(valor), 8)


def token_por_unidades(token, unidades):
    return float(unidades) / (10 ** tokens[token]["decimals"])


def unidades_por_token(token, valor):
    return int(round(float(valor) * (10 ** tokens[token]["decimals"])))


def obter_contrato(endereco, abi):
    return w3.eth.contract(address=endereco, abi=abi)


# ============================================================
# RPC
# ============================================================

def conectar():
    global w3

    w3 = Web3(
        Web3.HTTPProvider(
            RPC_BASE,
            request_kwargs={"timeout": TIMEOUT_RPC},
        )
    )

    if not w3.is_connected():
        raise RuntimeError(f"Não conectou no RPC: {RPC_BASE}")

    chain = int(w3.eth.chain_id)
    if chain != CHAIN_ID:
        raise RuntimeError(f"Chain ID incorreto: {chain}")

    return w3


# ============================================================
# ETH/USD
# ============================================================

def obter_eth_usd():
    agora_ts = time.time()

    if (
        cache_eth["usd"] > 0
        and agora_ts - cache_eth["timestamp"] < INTERVALO_PRECO_ETH
    ):
        return cache_eth["usd"]

    try:
        resposta = requests.get(
            "https://api.coinbase.com/v2/prices/ETH-USD/spot",
            timeout=5,
        )
        resposta.raise_for_status()
        preco = float(resposta.json()["data"]["amount"])

        if preco > 0:
            cache_eth["usd"] = preco
            cache_eth["timestamp"] = agora_ts

    except Exception as erro:
        print(f"⚠️ Falha preço ETH: {erro}", flush=True)

    return cache_eth["usd"]


# ============================================================
# UNISWAP POOL
# ============================================================

def obter_pool_uniswap(token_a, token_b, fee):
    factory = obter_contrato(
        UNISWAP_V3_FACTORY,
        ABI_UNISWAP_FACTORY,
    )

    try:
        pool = factory.functions.getPool(
            tokens[token_a]["address"],
            tokens[token_b]["address"],
            int(fee),
        ).call()

        pool = Web3.to_checksum_address(pool)
        zero = Web3.to_checksum_address(
            "0x0000000000000000000000000000000000000000"
        )

        if pool == zero:
            return None

        return pool

    except Exception:
        return None


# ============================================================
# QUOTE UNISWAP
# ============================================================

def quote_uniswap_v3(token_in, token_out, amount_in):
    quoter = obter_contrato(
        UNISWAP_QUOTER_V2,
        ABI_UNISWAP_QUOTER,
    )

    melhores = []

    for fee in UNISWAP_FEES:
        pool = obter_pool_uniswap(token_in, token_out, fee)
        if not pool:
            continue

        try:
            params = (
                tokens[token_in]["address"],
                tokens[token_out]["address"],
                int(amount_in),
                int(fee),
                0,
            )

            resultado = (
                quoter.functions
                .quoteExactInputSingle(params)
                .call()
            )

            amount_out = int(resultado[0])
            gas_estimate = int(resultado[3])

            if amount_out <= 0:
                continue

            melhores.append({
                "dex": "UniswapV3",
                "fee": int(fee),
                "pool": pool,
                "amount_out": amount_out,
                "gas_quote": gas_estimate,
            })

        except Exception:
            continue

    if not melhores:
        return None

    return max(melhores, key=lambda item: item["amount_out"])


# ============================================================
# QUOTE AERODROME
# ============================================================

def quote_aerodrome(token_in, token_out, amount_in):
    router = obter_contrato(
        AERO_ROUTER,
        ABI_AERO_ROUTER,
    )

    melhores = []

    for stable in AERO_POOL_TYPES:
        route = [
            {
                "from": tokens[token_in]["address"],
                "to": tokens[token_out]["address"],
                "stable": bool(stable),
                "factory": AERO_FACTORY,
            }
        ]

        try:
            amounts = (
                router.functions
                .getAmountsOut(int(amount_in), route)
                .call()
            )

            if not amounts:
                continue

            amount_out = int(amounts[-1])

            if amount_out <= 0:
                continue

            melhores.append({
                "dex": (
                    "Aerodrome-Stable"
                    if stable
                    else "Aerodrome-Volatile"
                ),
                "stable": bool(stable),
                "amount_out": amount_out,
                "gas_quote": 90000,
            })

        except Exception:
            continue

    if not melhores:
        return None

    return max(melhores, key=lambda item: item["amount_out"])


# ============================================================
# MELHORES QUOTES
# ============================================================

def melhores_quotes(token_in, token_out, amount_in):
    candidatos = []

    uni = quote_uniswap_v3(token_in, token_out, amount_in)
    if uni:
        candidatos.append(uni)

    aero = quote_aerodrome(token_in, token_out, amount_in)
    if aero:
        candidatos.append(aero)

    return candidatos


# ============================================================
# CÁLCULO ECONÔMICO
# ============================================================

def calcular_simulacao(
    token_meio,
    capital_usdc,
    primeira,
    segunda,
    eth_usd,
    gas_price_wei,
):
    amount_meio_units = int(primeira["amount_out"])
    final_usdc_units = int(segunda["amount_out"])

    meio_qtd = token_por_unidades(token_meio, amount_meio_units)
    final_usdc = token_por_unidades("USDC", final_usdc_units)

    lucro_bruto = final_usdc - float(capital_usdc)

    spread_bruto_pct = (
        lucro_bruto / max(float(capital_usdc), 0.000001)
    ) * 100.0

    gas_units = (
        int(primeira.get("gas_quote", 90000))
        + int(segunda.get("gas_quote", 90000))
    )

    gas_eth = (gas_units * int(gas_price_wei)) / 1e18
    gas_usd = gas_eth * float(eth_usd)

    slippage_reserva = max(lucro_bruto, 0.0) * DESCONTO_SLIPPAGE_PCT

    lucro_apos_gas = lucro_bruto - gas_usd
    lucro_liquido = (
        lucro_apos_gas
        - slippage_reserva
        - MARGEM_SEGURANCA_USD
    )

    minimo = LUCRO_MINIMO_USD

    if lucro_bruto <= 0:
        executaria = "NÃO"
        motivo = "SEM_LUCRO_BRUTO"
    elif spread_bruto_pct < SPREAD_MINIMO_PCT:
        executaria = "NÃO"
        motivo = "SPREAD_ABAIXO_DO_MINIMO"
    elif gas_units > MAX_GAS_UNITS:
        executaria = "NÃO"
        motivo = "GAS_ACIMA_DO_LIMITE"
    elif lucro_apos_gas <= 0:
        executaria = "NÃO"
        motivo = "GAS_CONSUME_O_LUCRO"
    elif lucro_liquido < minimo:
        executaria = "NÃO"
        motivo = "LUCRO_LIQUIDO_INSUFICIENTE"
    else:
        executaria = "SIM"
        motivo = "VIAVEL_NA_SIMULACAO"

    return {
        "quote_1_usdc": usd(capital_usdc),
        "quote_final_usdc": usd(final_usdc),
        "meio_token_quantidade": round(meio_qtd, 8),
        "lucro_bruto_usd": usd(lucro_bruto),
        "spread_bruto_pct": usd(spread_bruto_pct),
        "gas_units": gas_units,
        "gas_usd": usd(gas_usd),
        "slippage_reserva_usd": usd(slippage_reserva),
        "lucro_apos_gas_usd": usd(lucro_apos_gas),
        "lucro_liquido_usd": usd(lucro_liquido),
        "executaria": executaria,
        "motivo": motivo,
    }


# ============================================================
# ID
# ============================================================

def opportunity_id(rota, capital, dex1, dex2):
    base = f"{CHAIN_ID}|{rota}|{capital}|{dex1}|{dex2}"
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:16]


# ============================================================
# PERSISTÊNCIA
# ============================================================

def salvar_registro(registro):
    with lock_disco:
        with open(ARQUIVO_JSONL, "a", encoding="utf-8") as arquivo:
            arquivo.write(json.dumps(registro, ensure_ascii=False) + "\n")

        precisa_header = (
            not os.path.exists(ARQUIVO_CSV)
            or os.path.getsize(ARQUIVO_CSV) == 0
        )

        with open(ARQUIVO_CSV, "a", newline="", encoding="utf-8") as arquivo:
            writer = csv.DictWriter(arquivo, fieldnames=CAMPOS_CSV)
            if precisa_header:
                writer.writeheader()
            writer.writerow({
                campo: registro.get(campo, "")
                for campo in CAMPOS_CSV
            })


def salvar_resumo():
    with lock_disco:
        with open(ARQUIVO_RESUMO, "w", encoding="utf-8") as arquivo:
            json.dump(
                painel["resumo"],
                arquivo,
                ensure_ascii=False,
                indent=2,
            )


# ============================================================
# FECHAR OPORTUNIDADE
# ============================================================

def fechar_oportunidade(chave, agora_ts, bloco, desapareceu):
    item = oportunidades_ativas.pop(chave, None)
    if not item:
        return None

    duracao_ms = max(1, int((agora_ts - item["inicio_ts"]) * 1000))

    registro = dict(item["registro"])
    registro["ultima_deteccao"] = (
        datetime.fromtimestamp(agora_ts, tz=FUSO_BRASILIA)
        .strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3]
        + "-03:00"
    )
    registro["duracao_ms"] = duracao_ms
    registro["desapareceu"] = desapareceu

    if duracao_ms >= MINIMO_PERSISTENCIA_MS:
        registro["observacoes"] = "OPORTUNIDADE_PERSISTENTE"
    else:
        registro["observacoes"] = "OPORTUNIDADE_CURTA"

    salvar_registro(registro)

    with lock_estado:
        historico.insert(0, registro)
        del historico[MAX_HISTORICO:]

    atualizar_painel_historico()

    return registro


# ============================================================
# PAINEL
# ============================================================

def atualizar_painel_historico():
    with lock_estado:
        executaveis = [
            item
            for item in historico
            if item.get("executaria_hipoteticamente") == "SIM"
        ]

        persistentes = [
            item
            for item in historico
            if int(item.get("duracao_ms", 0)) >= MINIMO_PERSISTENCIA_MS
        ]

        lucros = [
            float(item.get("lucro_liquido_usd", 0))
            for item in executaveis
        ]

        duracoes = [
            int(item.get("duracao_ms", 0))
            for item in historico
            if item.get("duracao_ms", 0)
        ]

        painel["resumo"] = {
            "quotes": painel["resumo"].get("quotes", 0),
            "oportunidades": len(historico),
            "viaveis": len(executaveis),
            "persistentes": len(persistentes),
            "desaparecidas": sum(
                1 for item in historico if item.get("desapareceu") == "SIM"
            ),
            "lucro_teorico_usd": round(
                sum(
                    max(0, float(item.get("lucro_liquido_usd", 0)))
                    for item in executaveis
                ),
                6,
            ),
            "melhor_lucro_usd": round(max(lucros) if lucros else 0, 6),
            "duracao_media_ms": int(mean(duracoes) if duracoes else 0),
            "duracao_mediana_ms": int(median(duracoes) if duracoes else 0),
            "tx_simuladas": len(historico_transacoes),
        }

        painel["ultimas"] = [
            {
                "hora": item["timestamp"][11:19],
                "rota": item["rota"],
                "capital": item["capital_usdc"],
                "dex1": item["dex_1"],
                "dex2": item["dex_2"],
                "liquido": item["lucro_liquido_usd"],
                "executaria": item["executaria_hipoteticamente"],
                "motivo": item["motivo"],
                "duracao": item["duracao_ms"],
                "desapareceu": item.get("desapareceu", "NÃO"),
            }
            for item in historico[:100]
        ]

        painel["transacoes"] = list(historico_transacoes[:50])


# ============================================================
# LOOP DE TRANSAÇÃO (SIMULAÇÃO / ACOMPANHAMENTO)
# ============================================================

def enfileirar_transacao_simulada(rota, capital, primeira, segunda, resultado, bloco):
    tx_sim_id = hashlib.sha1(
        f"{bloco}|{rota}|{capital}|{primeira['dex']}|{segunda['dex']}|{time.time()}".encode("utf-8")
    ).hexdigest()[:12]

    evento = {
        "hora": agora().strftime("%H:%M:%S"),
        "tx_sim_id": f"sim_{tx_sim_id}",
        "bloco": bloco,
        "rota": rota,
        "capital": capital,
        "perna_1": f"{primeira['dex']} -> {rota.split('-')[1]}",
        "perna_2": f"{segunda['dex']} -> USDC",
        "gas_units": resultado["gas_units"],
        "liquido_usd": resultado["lucro_liquido_usd"],
        "status": "SIMULADA_SEM_ENVIO",
    }

    with lock_estado:
        fila_transacoes.append(evento)


def loop_transacoes():
    ciclo_tx = 0

    while True:
        ciclo_tx += 1
        try:
            assert EXECUTAR_TX is False
            assert MODO_REAL is False
            assert PRIVATE_KEY == ""
            assert SIMULACAO_EXECUCAO is True

            item = None
            with lock_estado:
                if fila_transacoes:
                    item = fila_transacoes.pop(0)

            if item:
                print(
                    f"🔁 [TX-LOOP #{ciclo_tx}] Bloco #{item['bloco']} | "
                    f"Rota {item['rota']} (${item['capital']}) | "
                    f"{item['perna_1']} | {item['perna_2']} | "
                    f"Gas: {item['gas_units']} | Net: ${item['liquido_usd']:.4f} | "
                    f"Status: {item['status']}",
                    flush=True,
                )

                with lock_estado:
                    historico_transacoes.insert(0, item)
                    del historico_transacoes[100:]
                    painel["resumo"]["tx_simuladas"] = len(historico_transacoes)
                    painel["transacoes"] = list(historico_transacoes[:50])

            time.sleep(INTERVALO_LOOP_TX_SEG)

        except Exception as erro:
            print(f"⚠️ Erro no loop de transação: {erro}", flush=True)
            time.sleep(2)


# ============================================================
# NOVA OPORTUNIDADE
# ============================================================

def registrar_nova_oportunidade(
    chave,
    rota,
    capital,
    primeira,
    segunda,
    resultado,
    bloco,
):
    ts = time.time()

    registro = {
        "timestamp": iso_ms(),
        "block_number": bloco,
        "opportunity_id": opportunity_id(
            rota,
            capital,
            primeira["dex"],
            segunda["dex"],
        ),
        "rota": rota,
        "capital_usdc": capital,
        "ativo_intermediario": rota.split("-")[1],
        "meio_token_quantidade": resultado["meio_token_quantidade"],
        "dex_1": primeira["dex"],
        "dex_2": segunda["dex"],
        "quote_1_usdc": resultado["quote_1_usdc"],
        "quote_final_usdc": resultado["quote_final_usdc"],
        "lucro_bruto_usd": resultado["lucro_bruto_usd"],
        "spread_bruto_pct": resultado["spread_bruto_pct"],
        "gas_units": resultado["gas_units"],
        "gas_usd": resultado["gas_usd"],
        "slippage_reserva_usd": resultado["slippage_reserva_usd"],
        "margem_seguranca_usd": MARGEM_SEGURANCA_USD,
        "lucro_apos_gas_usd": resultado["lucro_apos_gas_usd"],
        "lucro_liquido_usd": resultado["lucro_liquido_usd"],
        "executaria_hipoteticamente": resultado["executaria"],
        "motivo": resultado["motivo"],
        "primeira_deteccao": iso_ms(),
        "ultima_deteccao": "",
        "duracao_ms": 0,
        "observacoes": "SIMULACAO_SEM_TRANSACAO",
        "desapareceu": "NÃO",
    }

    oportunidades_ativas[chave] = {
        "inicio_ts": ts,
        "ultimo_bloco": bloco,
        "melhor_liquido": resultado["lucro_liquido_usd"],
        "observacoes": 1,
        "registro": registro,
    }

    if resultado["executaria"] == "SIM":
        enfileirar_transacao_simulada(
            rota,
            capital,
            primeira,
            segunda,
            resultado,
            bloco,
        )

    return registro


# ============================================================
# SCANNER
# ============================================================

def executar_scanner():
    conectar()

    print("")
    print("=" * 76)
    print("🔭 BASE ARBITRAGE SIMULATOR V3 (COM LOOP DE TRANSAÇÃO)")
    print("🧪 SIMULAÇÃO DE EXECUÇÃO")
    print("🚫 ZERO TRANSAÇÕES REAIS")
    print("🚫 ZERO PRIVATE KEY")
    print("=" * 76)

    eth_usd = obter_eth_usd()

    print(f"RPC: {RPC_BASE}")
    print(f"Chain ID: {CHAIN_ID}")
    print(f"ETH: ${eth_usd:.2f}")
    print("Capitais: " + ", ".join(f"${x}" for x in TAMANHOS_USDC))
    print(f"Intervalo scanner: {INTERVALO_SCANNER:.2f}s | Loop TX: {INTERVALO_LOOP_TX_SEG:.2f}s")
    print("=" * 76)

    ciclo = 0

    while True:
        ciclo += 1

        try:
            bloco = int(w3.eth.block_number)
            gas_price = int(w3.eth.gas_price)
            eth_usd = obter_eth_usd()

            if eth_usd <= 0:
                raise RuntimeError("Preço ETH indisponível.")

            with lock_estado:
                painel["ciclo"] = ciclo
                painel["bloco"] = bloco
                painel["eth_usd"] = eth_usd
                painel["ultima_atualizacao"] = iso_ms()
                painel["status"] = f"Simulando Base | bloco #{bloco}"

            vistas_neste_ciclo = set()

            for capital in TAMANHOS_USDC:
                entrada_units = unidades_por_token("USDC", capital)

                for rota in rotas:
                    token_meio = rota["meio"]
                    nome_rota = rota["nome"]

                    primeiras = melhores_quotes("USDC", token_meio, entrada_units)
                    if not primeiras:
                        continue

                    for primeira in primeiras:
                        amount_meio = int(primeira["amount_out"])
                        segundas = melhores_quotes(token_meio, "USDC", amount_meio)
                        if not segundas:
                            continue

                        for segunda in segundas:
                            if primeira["dex"] == segunda["dex"]:
                                continue

                            chave = (
                                f"{nome_rota}|"
                                f"{capital}|"
                                f"{primeira['dex']}|"
                                f"{segunda['dex']}"
                            )

                            vistas_neste_ciclo.add(chave)

                            resultado = calcular_simulacao(
                                token_meio,
                                capital,
                                primeira,
                                segunda,
                                eth_usd,
                                gas_price,
                            )

                            if resultado["spread_bruto_pct"] < SPREAD_MINIMO_PCT:
                                continue

                            if chave not in oportunidades_ativas:
                                registrar_nova_oportunidade(
                                    chave,
                                    nome_rota,
                                    capital,
                                    primeira,
                                    segunda,
                                    resultado,
                                    bloco,
                                )

                                with lock_estado:
                                    painel["resumo"]["quotes"] += 1

                                print("")
                                print("💡 NOVA SIMULAÇÃO")
                                print(f"   Capital: ${capital:.2f}")
                                print(f"   Rota: {nome_rota}")
                                print(f"   {primeira['dex']} → {segunda['dex']}")
                                print(f"   Bruto: ${resultado['lucro_bruto_usd']:.4f}")
                                print(f"   Gas: ${resultado['gas_usd']:.4f}")
                                print(f"   Slippage: ${resultado['slippage_reserva_usd']:.4f}")
                                print(f"   Margem: ${MARGEM_SEGURANCA_USD:.4f}")
                                print(f"   Líquido: ${resultado['lucro_liquido_usd']:.4f}")
                                print(f"   SIMULAÇÃO: {resultado['executaria']}")
                                print(f"   Motivo: {resultado['motivo']}", flush=True)

                            else:
                                item = oportunidades_ativas[chave]
                                item["ultimo_bloco"] = bloco
                                item["observacoes"] += 1

                                liquido_atual = float(resultado["lucro_liquido_usd"])
                                if liquido_atual > float(item["melhor_liquido"]):
                                    item["melhor_liquido"] = liquido_atual

                                vida_ms = (time.time() - item["inicio_ts"]) * 1000
                                if vida_ms >= TIMEOUT_OPORTUNIDADE_MS:
                                    item["registro"]["observacoes"] = (
                                        f"PERSISTIU_{item['observacoes']}_OBSERVACOES"
                                    )
                                    fechar_oportunidade(
                                        chave,
                                        time.time(),
                                        bloco,
                                        "NÃO",
                                    )

            agora_ts = time.time()

            for chave in list(oportunidades_ativas.keys()):
                if chave in vistas_neste_ciclo:
                    continue

                item = oportunidades_ativas[chave]
                vida_ms = (agora_ts - item["inicio_ts"]) * 1000

                if vida_ms >= TIMEOUT_OPORTUNIDADE_MS:
                    fechar_oportunidade(
                        chave,
                        agora_ts,
                        bloco,
                        "SIM",
                    )

            atualizar_painel_historico()

            if ciclo % 10 == 0:
                resumo = painel["resumo"]
                print("")
                print("-" * 70)
                print("📊 RESUMO DA SIMULAÇÃO")
                print(f"Quotes: {resumo['quotes']}")
                print(f"Oportunidades: {resumo['oportunidades']}")
                print(f"Viáveis: {resumo['viaveis']}")
                print(f"Persistentes: {resumo['persistentes']}")
                print(f"Desaparecidas: {resumo['desaparecidas']}")
                print(f"TX simuladas: {resumo['tx_simuladas']}")
                print(f"Lucro teórico: ${resumo['lucro_teorico_usd']:.4f}")
                print(f"Melhor: ${resumo['melhor_lucro_usd']:.4f}")
                print(f"Duração média: {resumo['duracao_media_ms']} ms")
                print(f"Duração mediana: {resumo['duracao_mediana_ms']} ms")
                print("-" * 70, flush=True)

                salvar_resumo()

            time.sleep(INTERVALO_SCANNER)

        except Exception as erro:
            print(f"⚠️ Erro no ciclo: {erro}", flush=True)
            time.sleep(2)


# ============================================================
# DASHBOARD
# ============================================================

HTML = """
<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Base Arbitrage Simulator V3</title>
<style>
body { margin:0; background:#090d16; color:#f3f4f6; font-family:Arial,sans-serif; }
.wrap { max-width:1400px; margin:auto; padding:22px; }
.card { background:#111827; border:1px solid #1f2937; border-radius:12px; padding:15px; }
.grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; margin-top:15px; }
.label { color:#9ca3af; font-size:12px; }
.value { font-size:22px; font-weight:bold; margin-top:7px; }
.ok { color:#34d399; }
.warn { color:#fbbf24; }
.bad { color:#f87171; }
.status { margin-top:15px; padding:13px; background:#111827; border-radius:12px; border:1px solid #1f2937; }
.small { color:#9ca3af; font-size:12px; margin-top:8px; }
table { width:100%; border-collapse:collapse; margin-top:20px; }
th,td { padding:9px; border-bottom:1px solid #1f2937; font-size:12px; text-align:left; }
th { color:#9ca3af; }
</style>
</head>
<body>
<div class="wrap">
<h1>🔭 Base Arbitrage Simulator V3</h1>
<div class="label">SIMULAÇÃO DE EXECUÇÃO • ZERO TRANSAÇÕES • ZERO PRIVATE KEY</div>
<div class="status" id="status">Carregando...</div>

<div class="grid">
<div class="card"><div class="label">Quotes</div><div class="value" id="quotes">0</div></div>
<div class="card"><div class="label">Oportunidades</div><div class="value" id="opp">0</div></div>
<div class="card"><div class="label">Viáveis</div><div class="value ok" id="viaveis">0</div></div>
<div class="card"><div class="label">Persistentes</div><div class="value ok" id="persistentes">0</div></div>
<div class="card"><div class="label">Desaparecidas</div><div class="value warn" id="desaparecidas">0</div></div>
<div class="card"><div class="label">TX simuladas</div><div class="value ok" id="txsim">0</div></div>
<div class="card"><div class="label">Lucro teórico</div><div class="value ok" id="lucro">$0.0000</div></div>
<div class="card"><div class="label">Melhor</div><div class="value ok" id="melhor">$0.0000</div></div>
<div class="card"><div class="label">Duração média</div><div class="value" id="dur">0 ms</div></div>
</div>

<div class="small">
Oportunidade persistente = apareceu continuamente durante pelo menos 1 segundo.<br>
"Desaparecida" significa apenas que o quote deixou de aparecer. Não prova captura por outro trader.
</div>

<h2>Loop de transações simuladas</h2>
<table>
<thead>
<tr>
<th>Hora</th><th>ID</th><th>Bloco</th><th>Rota</th><th>Capital</th>
<th>Perna 1</th><th>Perna 2</th><th>Gas</th><th>Líquido</th><th>Status</th>
</tr>
</thead>
<tbody id="txlinhas"></tbody>
</table>

<h2>Últimas simulações</h2>
<table>
<thead>
<tr>
<th>Hora</th><th>Capital</th><th>Rota</th><th>DEX 1</th><th>DEX 2</th>
<th>Líquido</th><th>Resultado</th><th>Motivo</th><th>Vida</th><th>Sumiu</th>
</tr>
</thead>
<tbody id="linhas"></tbody>
</table>
</div>

<script>
function textoSeguro(valor) { return String(valor ?? ""); }
async function atualizar() {
    try {
        const resposta = await fetch("/api/status", {cache:"no-store"});
        const dados = await resposta.json();
        const resumo = dados.resumo || {};

        document.getElementById("status").innerText =
            textoSeguro(dados.status)
            + " | ETH: $" + Number(dados.eth_usd || 0).toFixed(2)
            + " | Bloco #" + textoSeguro(dados.bloco)
            + " | " + textoSeguro(dados.ultima_atualizacao);

        document.getElementById("quotes").innerText = resumo.quotes || 0;
        document.getElementById("opp").innerText = resumo.oportunidades || 0;
        document.getElementById("viaveis").innerText = resumo.viaveis || 0;
        document.getElementById("persistentes").innerText = resumo.persistentes || 0;
        document.getElementById("desaparecidas").innerText = resumo.desaparecidas || 0;
        document.getElementById("txsim").innerText = resumo.tx_simuladas || 0;
        document.getElementById("lucro").innerText = "$" + Number(resumo.lucro_teorico_usd || 0).toFixed(4);
        document.getElementById("melhor").innerText = "$" + Number(resumo.melhor_lucro_usd || 0).toFixed(4);
        document.getElementById("dur").innerText = (resumo.duracao_media_ms || 0) + " ms";

        const txBody = document.getElementById("txlinhas");
        txBody.innerHTML = "";
        for (const tx of (dados.transacoes || [])) {
            const tr = document.createElement("tr");
            for (const valor of [
                tx.hora,
                tx.tx_sim_id,
                "#" + textoSeguro(tx.bloco),
                tx.rota,
                "$" + Number(tx.capital || 0).toFixed(2),
                tx.perna_1,
                tx.perna_2,
                tx.gas_units,
                "$" + Number(tx.liquido_usd || 0).toFixed(4),
                tx.status
            ]) {
                const td = document.createElement("td");
                td.textContent = textoSeguro(valor);
                tr.appendChild(td);
            }
            txBody.appendChild(tr);
        }

        const tbody = document.getElementById("linhas");
        tbody.innerHTML = "";
        for (const op of (dados.ultimas || [])) {
            const tr = document.createElement("tr");
            const campos = [
                op.hora,
                "$" + Number(op.capital || 0).toFixed(2),
                op.rota,
                op.dex1,
                op.dex2,
                "$" + Number(op.liquido || 0).toFixed(4),
                op.executaria,
                op.motivo,
                (op.duracao || 0) + " ms",
                op.desapareceu
            ];
            for (const valor of campos) {
                const td = document.createElement("td");
                td.textContent = textoSeguro(valor);
                tr.appendChild(td);
            }
            tr.children[6].className = op.executaria === "SIM" ? "ok" : "bad";
            tbody.appendChild(tr);
        }
    } catch (erro) {
        document.getElementById("status").innerText = "Reconectando...";
    }
}
setInterval(atualizar, 2000);
atualizar();
</script>
</body>
</html>
"""


# ============================================================
# HTTP
# ============================================================

class Handler(BaseHTTPRequestHandler):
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
            with lock_estado:
                dados = json.dumps(painel, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(dados)
            return

        pagina = HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(pagina)


# ============================================================
# WEB
# ============================================================

def iniciar_web():
    servidor = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"🌐 Dashboard: porta {PORT}", flush=True)
    servidor.serve_forever()


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    assert EXECUTAR_TX is False
    assert MODO_REAL is False
    assert PRIVATE_KEY == ""
    assert SIMULACAO_EXECUCAO is True

    print("")
    print("=" * 76)
    print("🛡️ MODO SEGURO ATIVO")
    print("Nenhuma transação será assinada.")
    print("Nenhuma transação será enviada.")
    print("Nenhuma private key será utilizada.")
    print("=" * 76)

    threading.Thread(target=iniciar_web, daemon=True).start()
    threading.Thread(target=loop_transacoes, daemon=True).start()
    executar_scanner()
