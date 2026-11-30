import os
import time
import json
import threading
import traceback
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from datetime import datetime, timezone, timedelta
from decimal import Decimal, InvalidOperation
import requests
from web3 import Web3
from web3.exceptions import ContractLogicError, TimeExhausted
# ============================================================
# BASE M2M ARENA — BOT BLINDADO
# ============================================================
#
# IMPORTANTE:
# - Nunca coloque PRIVATE_KEY diretamente neste arquivo.
# - Use variável de ambiente.
# - O modo real só é liberado quando:
#       MODO_REAL=true
#       CONFIRMAR_REAL=true
#       PRIVATE_KEY configurada
#
# - O bot NÃO considera callReward() como lucro garantido.
# - Depois da transação, mede o saldo real da carteira.
# - Possui trava de gas, reserva, perda diária,
#   quarentena, circuit breaker e revalidação.
#
# ============================================================
# ============================================================
# CONFIGURAÇÃO DA REDE
# ============================================================
CHAIN_ID = 8453
NOME_REDE = "Base"
RPC_BASE = os.getenv(
    "RPC_BASE",
    "https://mainnet.base.org"
).strip()
TIMEOUT_RPC_SEG = float(
    os.getenv("TIMEOUT_RPC_SEG", "8")
)
TIMEOUT_TX_SEG = int(
    os.getenv("TIMEOUT_TX_SEG", "60")
)
# ============================================================
# MODO DE OPERAÇÃO
# ============================================================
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
PRIVATE_KEY = os.getenv(
    "PRIVATE_KEY",
    ""
).strip()
MODO_ATIVO_ONCHAIN = bool(
    MODO_REAL
    and CONFIRMAR_REAL
    and PRIVATE_KEY
)
# ============================================================
# PARÂMETROS FINANCEIROS
# ============================================================
COTACAO_BRL = float(
    os.getenv("COTACAO_BRL", "5.80")
)
MARGEM_MINIMA_LUCRO_USD = float(
    os.getenv("MARGEM_MINIMA_LUCRO_USD", "0.30")
)
MAX_LUCRO_ESTIMADO_USD = float(
    os.getenv("MAX_LUCRO_ESTIMADO_USD", "1.50")
)
# ------------------------------------------------------------
# IMPORTANTE:
# Antes o valor 0 podia significar "sem limite".
# Nesta versão, zero NÃO libera operação.
# ------------------------------------------------------------
MAX_CUSTO_OPERACAO_USD = float(
    os.getenv("MAX_CUSTO_OPERACAO_USD", "0.10")
)
if MAX_CUSTO_OPERACAO_USD <= 0:
    MAX_CUSTO_OPERACAO_USD = 0.10
MAX_PERDA_DIARIA_USD = float(
    os.getenv("MAX_PERDA_DIARIA_USD", "0.50")
)
RESERVA_MINIMA_ETH_USD = float(
    os.getenv("RESERVA_MINIMA_ETH_USD", "2.00")
)
# ============================================================
# SEGURANÇA DE GAS
# ============================================================
GORJETA_GWEI = float(
    os.getenv("GORJETA_GWEI", "0.002")
)
GORJETA_MAX_GWEI = float(
    os.getenv("GORJETA_MAX_GWEI", "0.01")
)
MAX_GAS_PRICE_GWEI = float(
    os.getenv("MAX_GAS_PRICE_GWEI", "0.05")
)
MAX_GAS_LIMIT = int(
    os.getenv("MAX_GAS_LIMIT", "700000")
)
MARGEM_SEGURANCA_GAS = float(
    os.getenv("MARGEM_SEGURANCA_GAS", "1.20")
)
# ============================================================
# CALLREWARD / VERIFICAÇÃO REAL
# ============================================================
DESCONTO_SLIPPAGE_REAL = float(
    os.getenv("DESCONTO_SLIPPAGE_REAL", "0.70")
)
MIN_CALLREWARD_REALIZACAO = float(
    os.getenv("MIN_CALLREWARD_REALIZACAO", "0.50")
)
MIN_DIVERGENCIA_CALLREWARD_USD = float(
    os.getenv(
        "MIN_DIVERGENCIA_CALLREWARD_USD",
        "0.02"
    )
)
# ============================================================
# QUARENTENA
# ============================================================
MAX_FALHAS_SEM_LUCRO_COFRE = int(
    os.getenv(
        "MAX_FALHAS_SEM_LUCRO_COFRE",
        "2"
    )
)
BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS = int(
    os.getenv(
        "BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS",
        "180"
    )
)
ARQUIVO_QUARENTENA = os.getenv(
    "ARQUIVO_QUARENTENA",
    "quarentena_cofres.json"
).strip()
# ============================================================
# COFRES CONFIÁVEIS
# ============================================================
APENAS_COFRES_CONFIAVEIS = (
    os.getenv(
        "APENAS_COFRES_CONFIAVEIS",
        "false"
    )
    .strip()
    .lower()
    == "true"
)
CONFIRMACOES_PARA_CONFIAR = int(
    os.getenv(
        "CONFIRMACOES_PARA_CONFIAR",
        "10"
    )
)
ARQUIVO_COFRES_CONFIAVEIS = os.getenv(
    "ARQUIVO_COFRES_CONFIAVEIS",
    "cofres_confiaveis.json"
).strip()
# ============================================================
# RATEIO
# ============================================================
PERCENTUAL_FUNDO_INFRA = 0.30
PERCENTUAL_LUCRO_LIVRE = 0.70
# ============================================================
# VELOCIDADE
# ============================================================
PORTA = int(
    os.getenv("PORT", "10000")
)
INTERVALO_ENTRE_OPS_SEG = float(
    os.getenv(
        "INTERVALO_ENTRE_OPS_SEG",
        "3.0"
    )
)
PAUSA_ENTRE_CICLOS_SEG = float(
    os.getenv(
        "PAUSA_ENTRE_CICLOS_SEG",
        "3.0"
    )
)
INTERVALO_VARREDURA_SEG = float(
    os.getenv(
        "INTERVALO_VARREDURA_SEG",
        "0.10"
    )
)
LIMITE_COFRES_POR_CICLO = int(
    os.getenv(
        "LIMITE_COFRES_POR_CICLO",
        "50"
    )
)
LIMITE_COFRES = int(
    os.getenv(
        "LIMITE_COFRES",
        "500"
    )
)
# ============================================================
# BEEFY
# ============================================================
BEEFY_URL = os.getenv(
    "BEEFY_URL",
    "https://api.beefy.finance/vaults/base"
).strip()
# ============================================================
# PREÇO ETH
# ============================================================
PRICE_SOURCE = os.getenv(
    "PRICE_SOURCE",
    "coinbase"
).strip().lower()
PRECO_ETH_USD = float(
    os.getenv(
        "PRECO_ETH_USD",
        "1666.89"
    )
)
INTERVALO_PRECO_SEG = int(
    os.getenv(
        "INTERVALO_PRECO_SEG",
        "60"
    )
)
# ============================================================
# ENDEREÇOS
# ============================================================
WETH_BASE_ADDR = Web3.to_checksum_address(
    "0x4200000000000000000000000000000000000006"
)
ENDERECO_SIMULADOR = Web3.to_checksum_address(
    "0x000000000000000000000000000000000000dEaD"
)
# ============================================================
# SALDO MÍNIMO
# ============================================================
_SALDO_MINIMO_ETH_ENV = os.getenv(
    "SALDO_MINIMO_ETH",
    ""
).strip()
SALDO_MINIMO_ETH_FIXO_WEI = None
if _SALDO_MINIMO_ETH_ENV:
    try:
        SALDO_MINIMO_ETH_FIXO_WEI = Web3.to_wei(
            float(_SALDO_MINIMO_ETH_ENV),
            "ether"
        )
    except Exception:
        SALDO_MINIMO_ETH_FIXO_WEI = None
# ============================================================
# FUSO
# ============================================================
FUSO_BRASILIA = timezone(
    timedelta(hours=-3)
)
# ============================================================
# ABI MÍNIMA
# ============================================================
ABI_HARVEST = [
    {
        "inputs": [],
        "name": "harvest",
        "outputs": [],
        "stateMutability": "nonpayable",
        "type": "function",
    }
]
ABI_CALL_REWARD = [
    {
        "inputs": [],
        "name": "callReward",
        "outputs": [
            {
                "internalType": "uint256",
                "name": "",
                "type": "uint256",
            }
        ],
        "stateMutability": "view",
        "type": "function",
    }
]
ABI_PAUSED = [
    {
        "inputs": [],
        "name": "paused",
        "outputs": [
            {
                "internalType": "bool",
                "name": "",
                "type": "bool",
            }
        ],
        "stateMutability": "view",
        "type": "function",
    }
]
ABI_ERC20_BALANCE = [
    {
        "constant": True,
        "inputs": [
            {
                "name": "account",
                "type": "address",
            }
        ],
        "name": "balanceOf",
        "outputs": [
            {
                "name": "",
                "type": "uint256",
            }
        ],
        "payable": False,
        "stateMutability": "view",
        "type": "function",
    }
]
# ============================================================
# ESTADO GLOBAL
# ============================================================
w3 = None
CONTA = None
preco_eth_usd_cache = PRECO_ETH_USD
ultima_atualizacao_preco = 0.0
rodando = True
circuit_breaker = False
ultima_data_brt = None
lucro_acumulado_usd = 0.0
gas_total_usd = 0.0
perda_diaria_usd = 0.0
operacoes = []
estado_cofres = {}
_lock = threading.Lock()
tx_pendente = None
_contagem_confirmacoes_boas = {}
# ============================================================
# FUNÇÕES BÁSICAS
# ============================================================
def agora_utc():
    return datetime.now(timezone.utc)
def agora_brt():
    return datetime.now(FUSO_BRASILIA)
def timestamp():
    return agora_brt().strftime(
        "%Y-%m-%d %H:%M:%S"
    )
def log(msg):
    print(
        f"[{timestamp()}] {msg}",
        flush=True
    )
def usd(valor):
    try:
        return f"${float(valor):.4f}"
    except Exception:
        return "$0.0000"
def wei_para_eth(valor):
    return float(
        Web3.from_wei(
            int(valor),
            "ether"
        )
    )
def eth_para_usd(valor_eth):
    return (
        float(valor_eth)
        * float(preco_eth_usd_cache)
    )
def gwei_para_wei(valor_gwei):
    return Web3.to_wei(
        float(valor_gwei),
        "gwei"
    )
# ============================================================
# CONEXÃO WEB3
# ============================================================
def conectar_web3():
    global w3
    try:
        w3 = Web3(
            Web3.HTTPProvider(
                RPC_BASE,
                request_kwargs={
                    "timeout": TIMEOUT_RPC_SEG
                }
            )
        )
        if not w3.is_connected():
            raise RuntimeError(
                "RPC não conectado"
            )
        chain_id = w3.eth.chain_id
        if int(chain_id) != CHAIN_ID:
            raise RuntimeError(
                f"Chain ID incorreto: {chain_id}"
            )
        log(
            f"RPC conectado | "
            f"rede={NOME_REDE} | "
            f"chain_id={chain_id}"
        )
        return True
    except Exception as e:
        log(
            f"ERRO RPC: {type(e).__name__}: {e}"
        )
        w3 = None
        return False
# ============================================================
# CONTA
# ============================================================
def carregar_conta():
    global CONTA
    if not PRIVATE_KEY:
        CONTA = None
        log(
            "PRIVATE_KEY não configurada."
        )
        return False
    try:
        conta = w3.eth.account.from_key(
            PRIVATE_KEY
        )
        CONTA = Web3.to_checksum_address(
            conta.address
        )
        log(
            f"Carteira carregada: {CONTA}"
        )
        return True
    except Exception as e:
        CONTA = None
        log(
            f"ERRO ao carregar carteira: "
            f"{type(e).__name__}: {e}"
        )
        return False
# ============================================================
# VERIFICAÇÃO DE SALDO
# ============================================================
def obter_saldo_eth_wei():
    if not w3 or not CONTA:
        return 0
    try:
        return int(
            w3.eth.get_balance(CONTA)
        )
    except Exception as e:
        log(
            f"Erro ao consultar saldo ETH: {e}"
        )
        return 0
def obter_saldo_eth():
    return wei_para_eth(
        obter_saldo_eth_wei()
    )
def obter_saldo_weth_wei():
    if not w3 or not CONTA:
        return 0
    try:
        contrato = w3.eth.contract(
            address=WETH_BASE_ADDR,
            abi=ABI_ERC20_BALANCE
        )
        return int(
            contrato.functions.balanceOf(
                CONTA
            ).call()
        )
    except Exception as e:
        log(
            f"Erro ao consultar WETH: {e}"
        )
        return 0
def obter_saldo_weth():
    return wei_para_eth(
        obter_saldo_weth_wei()
    )
def saldo_total_eth_equivalente():
    return (
        obter_saldo_eth()
        + obter_saldo_weth()
    )
# ============================================================
# PREÇO DO ETH
# ============================================================
def obter_preco_eth_usd():
    global preco_eth_usd_cache
    global ultima_atualizacao_preco
    agora = time.time()
    if (
        agora - ultima_atualizacao_preco
        < INTERVALO_PRECO_SEG
    ):
        return preco_eth_usd_cache
    try:
        url = (
            "https://api.coinbase.com/v2/prices/"
            "ETH-USD/spot"
        )
        resposta = requests.get(
            url,
            timeout=5
        )
        resposta.raise_for_status()
        dados = resposta.json()
        preco = float(
            dados["data"]["amount"]
        )
        if preco > 0:
            preco_eth_usd_cache = preco
            ultima_atualizacao_preco = agora
        return preco_eth_usd_cache
    except Exception as e:
        log(
            f"Falha ao atualizar preço ETH: {e}"
        )
        return preco_eth_usd_cache
# ============================================================
# RESERVA DE ETH
# ============================================================
def saldo_reserva_suficiente(
    saldo_eth_wei=None
):
    if saldo_eth_wei is None:
        saldo_eth_wei = (
            obter_saldo_eth_wei()
        )
    saldo_eth_usd = eth_para_usd(
        wei_para_eth(
            saldo_eth_wei
        )
    )
    reserva = (
        SALDO_MINIMO_ETH_FIXO_WEI
        if SALDO_MINIMO_ETH_FIXO_WEI
        is not None
        else Web3.to_wei(
            RESERVA_MINIMA_ETH_USD
            / max(preco_eth_usd_cache, 1),
            "ether"
        )
    )
    reserva_eth_usd = eth_para_usd(
        wei_para_eth(reserva)
    )
    return (
        saldo_eth_usd >= reserva_eth_usd
    )

# ============================================================
# CONTROLE DE ESTADO / CIRCUIT BREAKER
# ============================================================
def ativar_circuit_breaker(motivo):
    global circuit_breaker
    with _lock:
        if not circuit_breaker:
            circuit_breaker = True
    log(
        "🚨 CIRCUIT BREAKER ATIVADO"
    )
    log(
        f"Motivo: {motivo}"
    )
def verificar_circuit_breaker():
    return bool(circuit_breaker)
def resetar_dia_se_necessario():
    global ultima_data_brt
    global perda_diaria_usd
    data_atual = agora_brt().date()
    with _lock:
        if ultima_data_brt is None:
            ultima_data_brt = data_atual
            return
        if data_atual != ultima_data_brt:
            ultima_data_brt = data_atual
            perda_diaria_usd = 0.0
            log(
                "Novo dia detectado."
            )
            log(
                "Perda diária reiniciada."
            )
def registrar_perda_diaria(valor_usd):
    global perda_diaria_usd
    if valor_usd <= 0:
        return
    with _lock:
        perda_diaria_usd += float(valor_usd)
        perda_atual = perda_diaria_usd
    log(
        f"Perda diária acumulada: "
        f"{usd(perda_atual)}"
    )
    if (
        perda_atual >= MAX_PERDA_DIARIA_USD
    ):
        ativar_circuit_breaker(
            "limite de perda diária atingido"
        )
# ============================================================
# REGISTRO DE OPERAÇÕES
# ============================================================
def registrar_operacao(
    cofre,
    status,
    detalhes="",
    lucro_usd=0.0,
    gas_usd=0.0,
    tx_hash=""
):
    global lucro_acumulado_usd
    global gas_total_usd
    registro = {
        "timestamp": timestamp(),
        "cofre": cofre,
        "status": status,
        "detalhes": detalhes,
        "lucro_usd": round(
            float(lucro_usd),
            8
        ),
        "gas_usd": round(
            float(gas_usd),
            8
        ),
        "tx_hash": tx_hash,
    }
    with _lock:
        operacoes.append(registro)
        if len(operacoes) > 200:
            del operacoes[
                :-200
            ]
        if lucro_usd > 0:
            lucro_acumulado_usd += (
                float(lucro_usd)
            )
        if gas_usd > 0:
            gas_total_usd += (
                float(gas_usd)
            )
    log(
        f"{status} | "
        f"cofre={cofre} | "
        f"lucro={usd(lucro_usd)} | "
        f"gas={usd(gas_usd)} | "
        f"{detalhes}"
    )
# ============================================================
# JSON SEGURO
# ============================================================
def carregar_json_seguro(
    caminho,
    padrao
):
    try:
        if not os.path.exists(caminho):
            return padrao
        with open(
            caminho,
            "r",
            encoding="utf-8"
        ) as arquivo:
            dados = json.load(arquivo)
        return dados
    except Exception as e:
        log(
            f"Falha ao carregar {caminho}: "
            f"{type(e).__name__}: {e}"
        )
        return padrao
def salvar_json_seguro(
    caminho,
    dados
):
    temporario = (
        caminho + ".tmp"
    )
    try:
        with open(
            temporario,
            "w",
            encoding="utf-8"
        ) as arquivo:
            json.dump(
                dados,
                arquivo,
                ensure_ascii=False,
                indent=2
            )
        os.replace(
            temporario,
            caminho
        )
        return True
    except Exception as e:
        log(
            f"Falha ao salvar {caminho}: "
            f"{type(e).__name__}: {e}"
        )
        try:
            if os.path.exists(
                temporario
            ):
                os.remove(
                    temporario
                )
        except Exception:
            pass
        return False
# ============================================================
# QUARENTENA
# ============================================================
def carregar_quarentena():
    global estado_cofres
    dados = carregar_json_seguro(
        ARQUIVO_QUARENTENA,
        {}
    )
    if not isinstance(
        dados,
        dict
    ):
        dados = {}
    with _lock:
        estado_cofres = dados
def salvar_quarentena_disco():
    with _lock:
        dados = dict(
            estado_cofres
        )
    salvar_json_seguro(
        ARQUIVO_QUARENTENA,
        dados
    )
def obter_estado_cofre(
    cofre
):
    with _lock:
        estado = estado_cofres.get(
            cofre,
            {}
        )
        return dict(estado)
def cofre_em_quarentena(
    cofre
):
    estado = obter_estado_cofre(
        cofre
    )
    bloqueado_ate = estado.get(
        "bloqueado_ate"
    )
    if not bloqueado_ate:
        return False
    try:
        instante = datetime.fromisoformat(
            bloqueado_ate
        )
        if instante.tzinfo is None:
            instante = instante.replace(
                tzinfo=timezone.utc
            )
        return agora_utc() < instante
    except Exception:
        return False
def registrar_falha_sem_lucro_cofre(
    cofre,
    motivo
):
    agora = agora_utc()
    with _lock:
        estado = dict(
            estado_cofres.get(
                cofre,
                {}
            )
        )
        falhas = int(
            estado.get(
                "falhas_sem_lucro",
                0
            )
        )
        falhas += 1
        estado[
            "falhas_sem_lucro"
        ] = falhas
        estado[
            "ultima_falha"
        ] = agora.isoformat()
        estado[
            "ultimo_motivo"
        ] = str(motivo)
        if (
            falhas
            >= MAX_FALHAS_SEM_LUCRO_COFRE
        ):
            bloqueado_ate = (
                agora
                + timedelta(
                    minutes=
                    BLOQUEAR_COFRE_SEM_LUCRO_MINUTOS
                )
            )
            estado[
                "bloqueado_ate"
            ] = (
                bloqueado_ate.isoformat()
            )
            log(
                f"🔒 COFRE EM QUARENTENA: "
                f"{cofre}"
            )
        estado_cofres[
            cofre
        ] = estado
    # Salva FORA do lock.
    # Isso evita deadlock com Lock comum.
    salvar_quarentena_disco()
def limpar_falhas_cofre(
    cofre
):
    alterado = False
    with _lock:
        if cofre in estado_cofres:
            estado = dict(
                estado_cofres[
                    cofre
                ]
            )
            if (
                estado.get(
                    "falhas_sem_lucro",
                    0
                ) != 0
            ):
                estado[
                    "falhas_sem_lucro"
                ] = 0
                alterado = True
            if (
                "bloqueado_ate"
                in estado
            ):
                del estado[
                    "bloqueado_ate"
                ]
                alterado = True
            estado_cofres[
                cofre
            ] = estado
    if alterado:
        salvar_quarentena_disco()
# ============================================================
# COFRES CONFIÁVEIS
# ============================================================
def carregar_cofres_confiaveis():
    dados = carregar_json_seguro(
        ARQUIVO_COFRES_CONFIAVEIS,
        []
    )
    if not isinstance(
        dados,
        list
    ):
        dados = []
    return set(
        str(x).lower()
        for x in dados
    )
COFRES_CONFIAVEIS_INICIAIS = (
    carregar_cofres_confiaveis()
)
def salvar_cofres_confiaveis(
    cofres
):
    dados = sorted(
        list(cofres)
    )
    salvar_json_seguro(
        ARQUIVO_COFRES_CONFIAVEIS,
        dados
    )
def registrar_confirmacao_confiavel(
    cofre
):
    chave = str(
        cofre
    ).lower()
    atual = int(
        _contagem_confirmacoes_boas.get(
            chave,
            0
        )
    )
    atual += 1
    _contagem_confirmacoes_boas[
        chave
    ] = atual
    if (
        atual
        >= CONFIRMACOES_PARA_CONFIAR
    ):
        COFRES_CONFIAVEIS_INICIAIS.add(
            chave
        )
        salvar_cofres_confiaveis(
            COFRES_CONFIAVEIS_INICIAIS
        )
        log(
            f"✅ COFRE CONFIÁVEL: "
            f"{cofre}"
        )
def cofre_confiavel(
    cofre
):
    return (
        str(cofre).lower()
        in COFRES_CONFIAVEIS_INICIAIS
    )
# ============================================================
# CONTROLE DE TRANSAÇÃO PENDENTE
# ============================================================
def existe_tx_pendente():
    global tx_pendente
    with _lock:
        return tx_pendente is not None
def registrar_tx_pendente(
    tx_hash,
    cofre
):
    global tx_pendente
    with _lock:
        tx_pendente = {
            "hash": tx_hash,
            "cofre": cofre,
            "inicio": time.time(),
        }
def limpar_tx_pendente():
    global tx_pendente
    with _lock:
        tx_pendente = None
def obter_tx_pendente():
    with _lock:
        if tx_pendente is None:
            return None
        return dict(
            tx_pendente
        )
# ============================================================
# ABI / CONTRATO
# ============================================================
def contrato_harvest(
    endereco
):
    return w3.eth.contract(
        address=Web3.to_checksum_address(
            endereco
        ),
        abi=ABI_HARVEST
    )
def contrato_call_reward(
    endereco
):
    return w3.eth.contract(
        address=Web3.to_checksum_address(
            endereco
        ),
        abi=ABI_CALL_REWARD
    )
def contrato_paused(
    endereco
):
    return w3.eth.contract(
        address=Web3.to_checksum_address(
            endereco
        ),
        abi=ABI_PAUSED
    )
# ============================================================
# CALLREWARD
# ============================================================
def obter_call_reward_wei(
    cofre
):
    try:
        contrato = (
            contrato_call_reward(
                cofre
            )
        )
        valor = (
            contrato
            .functions
            .callReward()
            .call()
        )
        return int(valor)
    except (
        ContractLogicError,
        Exception
    ) as e:
        log(
            f"callReward() indisponível "
            f"para {cofre}: {e}"
        )
        return None
def obter_call_reward_usd(
    cofre
):
    valor_wei = (
        obter_call_reward_wei(
            cofre
        )
    )
    if valor_wei is None:
        return None
    valor_eth = (
        wei_para_eth(
            valor_wei
        )
    )
    return eth_para_usd(
        valor_eth
    )
# ============================================================
# PAUSED
# ============================================================
def cofre_pausado(
    cofre
):
    try:
        contrato = (
            contrato_paused(
                cofre
            )
        )
        return bool(
            contrato
            .functions
            .paused()
            .call()
        )
    except Exception:
        # Se o contrato não expõe paused(),
        # não vamos assumir que está pausado.
        return False
# ============================================================
# VERIFICAÇÃO DE SALDO ANTES DA OPERAÇÃO
# ============================================================
def verificar_saldo_para_operar():
    saldo_wei = (
        obter_saldo_eth_wei()
    )
    if saldo_wei <= 0:
        return (
            False,
            "saldo ETH zerado"
        )
    if not saldo_reserva_suficiente(
        saldo_wei
    ):
        saldo_eth = (
            wei_para_eth(
                saldo_wei
            )
        )
        saldo_usd = (
            eth_para_usd(
                saldo_eth
            )
        )
        return (
            False,
            "reserva mínima não preservada "
            f"(saldo={usd(saldo_usd)})"
        )
    return (
        True,
        "saldo OK"
    )

# ============================================================
# PARTE 3/4
# GAS, SIMULAÇÃO, REVALIDAÇÃO E EXECUÇÃO REAL
# ============================================================


# ============================================================
# GAS
# ============================================================

def obter_base_fee():
    try:
        bloco = w3.eth.get_block(
            "latest"
        )

        base_fee = bloco.get(
            "baseFeePerGas"
        )

        if base_fee is None:
            return None

        return int(base_fee)

    except Exception as e:
        log(
            f"Erro ao obter baseFeePerGas: {e}"
        )

        return None


def obter_priority_fee():
    try:
        try:
            priority = int(
                w3.eth.max_priority_fee
            )
        except Exception:
            priority = gwei_para_wei(
                GORJETA_GWEI
            )

        limite = gwei_para_wei(
            GORJETA_MAX_GWEI
        )

        if priority > limite:
            priority = limite

        return priority

    except Exception:
        return gwei_para_wei(
            GORJETA_GWEI
        )


def calcular_max_fee_per_gas(
    base_fee,
    priority_fee
):
    if base_fee is None:
        return None

    # Margem controlada.
    #
    # NÃO usamos mais simplesmente:
    # base_fee * 2
    #
    # porque isso pode aumentar demais o teto.
    max_fee = (
        int(base_fee * 1.20)
        + int(priority_fee)
    )

    limite_absoluto = (
        gwei_para_wei(
            MAX_GAS_PRICE_GWEI
        )
    )

    if max_fee > limite_absoluto:
        return None

    return max_fee


def estimar_custo_gas_usd(
    gas_limit,
    max_fee_per_gas
):
    if (
        gas_limit is None
        or max_fee_per_gas is None
    ):
        return None

    custo_wei = (
        int(gas_limit)
        * int(max_fee_per_gas)
    )

    custo_eth = (
        wei_para_eth(
            custo_wei
        )
    )

    return eth_para_usd(
        custo_eth
    )


# ============================================================
# ESTIMATIVA DE GAS
# ============================================================

def estimar_gas_harvest(
    cofre
):
    try:
        contrato = (
            contrato_harvest(
                cofre
            )
        )

        gas_estimado = (
            contrato
            .functions
            .harvest()
            .estimate_gas(
                {
                    "from": CONTA
                }
            )
        )

        gas_estimado = int(
            gas_estimado
        )

        if gas_estimado <= 0:
            return (
                None,
                "estimativa de gas inválida"
            )

        if gas_estimado > MAX_GAS_LIMIT:
            return (
                None,
                "gas estimado acima do limite"
            )

        gas_limit = int(
            gas_estimado
            * MARGEM_SEGURANCA_GAS
        )

        if gas_limit > MAX_GAS_LIMIT:
            gas_limit = (
                MAX_GAS_LIMIT
            )

        return (
            gas_limit,
            "OK"
        )

    except Exception as e:
        return (
            None,
            f"falha estimate_gas: {e}"
        )


# ============================================================
# SIMULAÇÃO
# ============================================================

def simular_harvest(
    cofre
):
    try:
        contrato = (
            contrato_harvest(
                cofre
            )
        )

        contrato.functions.harvest().call(
            {
                "from": CONTA
            }
        )

        return (
            True,
            "simulação OK"
        )

    except ContractLogicError as e:
        return (
            False,
            f"revert na simulação: {e}"
        )

    except Exception as e:
        return (
            False,
            f"falha na simulação: {e}"
        )


# ============================================================
# PRÉ-CHECK COMPLETO
# ============================================================

def precheck_operacao(
    cofre
):
    """
    Faz todas as verificações ANTES de qualquer assinatura.

    Retorna um dicionário com tudo necessário para
    decidir se a operação pode ou não prosseguir.
    """

    resultado = {
        "ok": False,
        "motivo": "",
        "call_reward_wei": None,
        "call_reward_usd": None,
        "gas_limit": None,
        "base_fee": None,
        "priority_fee": None,
        "max_fee_per_gas": None,
        "custo_gas_usd": None,
    }

    if verificar_circuit_breaker():
        resultado[
            "motivo"
        ] = "circuit breaker ativo"

        return resultado

    if existe_tx_pendente():
        resultado[
            "motivo"
        ] = "existe transação pendente"

        return resultado

    if not w3 or not CONTA:
        resultado[
            "motivo"
        ] = "Web3 ou carteira indisponível"

        return resultado

    if not saldo_reserva_suficiente():
        resultado[
            "motivo"
        ] = "reserva mínima de ETH não preservada"

        return resultado

    if cofre_em_quarentena(
        cofre
    ):
        resultado[
            "motivo"
        ] = "cofre em quarentena"

        return resultado

    if (
        APENAS_COFRES_CONFIAVEIS
        and not cofre_confiavel(
            cofre
        )
    ):
        resultado[
            "motivo"
        ] = "cofre não é confiável"

        return resultado

    # --------------------------------------------------------
    # PREÇO
    # --------------------------------------------------------

    preco_atual = (
        obter_preco_eth_usd()
    )

    if (
        preco_atual is None
        or preco_atual <= 0
    ):
        resultado[
            "motivo"
        ] = "preço ETH inválido"

        return resultado

    # --------------------------------------------------------
    # PAUSED
    # --------------------------------------------------------

    if cofre_pausado(
        cofre
    ):
        resultado[
            "motivo"
        ] = "cofre pausado"

        return resultado

    # --------------------------------------------------------
    # CALLREWARD
    # --------------------------------------------------------

    call_reward_wei = (
        obter_call_reward_wei(
            cofre
        )
    )

    if call_reward_wei is None:
        resultado[
            "motivo"
        ] = "callReward() indisponível"

        return resultado

    if call_reward_wei <= 0:
        resultado[
            "motivo"
        ] = "callReward() igual a zero"

        return resultado

    call_reward_usd = (
        eth_para_usd(
            wei_para_eth(
                call_reward_wei
            )
        )
    )

    resultado[
        "call_reward_wei"
    ] = call_reward_wei

    resultado[
        "call_reward_usd"
    ] = call_reward_usd

    # --------------------------------------------------------
    # FILTRO DE LUCRO ESTIMADO
    # --------------------------------------------------------

    if (
        call_reward_usd
        < MARGEM_MINIMA_LUCRO_USD
    ):
        resultado[
            "motivo"
        ] = (
            "callReward abaixo da "
            "margem mínima"
        )

        return resultado

    if (
        call_reward_usd
        > MAX_LUCRO_ESTIMADO_USD
    ):
        resultado[
            "motivo"
        ] = (
            "callReward acima do "
            "máximo esperado"
        )

        return resultado

    # --------------------------------------------------------
    # GAS
    # --------------------------------------------------------

    gas_limit, motivo_gas = (
        estimar_gas_harvest(
            cofre
        )
    )

    if gas_limit is None:
        resultado[
            "motivo"
        ] = motivo_gas

        return resultado

    resultado[
        "gas_limit"
    ] = gas_limit

    base_fee = (
        obter_base_fee()
    )

    if base_fee is None:
        resultado[
            "motivo"
        ] = "base fee indisponível"

        return resultado

    resultado[
        "base_fee"
    ] = base_fee

    priority_fee = (
        obter_priority_fee()
    )

    resultado[
        "priority_fee"
    ] = priority_fee

    max_fee_per_gas = (
        calcular_max_fee_per_gas(
            base_fee,
            priority_fee
        )
    )

    if max_fee_per_gas is None:
        resultado[
            "motivo"
        ] = (
            "gas price acima do "
            "limite absoluto"
        )

        return resultado

    resultado[
        "max_fee_per_gas"
    ] = max_fee_per_gas

    custo_gas_usd = (
        estimar_custo_gas_usd(
            gas_limit,
            max_fee_per_gas
        )
    )

    if (
        custo_gas_usd is None
    ):
        resultado[
            "motivo"
        ] = "não foi possível calcular gas"

        return resultado

    resultado[
        "custo_gas_usd"
    ] = custo_gas_usd

    # --------------------------------------------------------
    # TRAVA DE CUSTO
    # --------------------------------------------------------

    if (
        custo_gas_usd
        > MAX_CUSTO_OPERACAO_USD
    ):
        resultado[
            "motivo"
        ] = (
            "custo estimado de gas "
            f"{usd(custo_gas_usd)} "
            "acima do limite "
            f"{usd(MAX_CUSTO_OPERACAO_USD)}"
        )

        return resultado

    # --------------------------------------------------------
    # LUCRO ESTIMADO CONSERVADOR
    # --------------------------------------------------------

    recompensa_conservadora = (
        call_reward_usd
        * DESCONTO_SLIPPAGE_REAL
    )

    lucro_estimado = (
        recompensa_conservadora
        - custo_gas_usd
    )

    if (
        lucro_estimado
        < MARGEM_MINIMA_LUCRO_USD
    ):
        resultado[
            "motivo"
        ] = (
            "lucro líquido estimado "
            "abaixo da margem mínima"
        )

        return resultado

    # --------------------------------------------------------
    # SIMULAÇÃO
    # --------------------------------------------------------

    simulacao_ok, motivo_simulacao = (
        simular_harvest(
            cofre
        )
    )

    if not simulacao_ok:
        resultado[
            "motivo"
        ] = motivo_simulacao

        return resultado

    resultado[
        "ok"
    ] = True

    resultado[
        "motivo"
    ] = (
        "pré-check OK"
    )

    return resultado


# ============================================================
# REVALIDAÇÃO IMEDIATAMENTE ANTES DA ASSINATURA
# ============================================================

def revalidar_antes_de_enviar(
    cofre,
    dados_precheck
):
    """
    Não confiamos em um precheck antigo.

    O estado on-chain pode mudar entre:
    precheck -> assinatura -> envio.

    Por isso repetimos as verificações críticas.
    """

    if verificar_circuit_breaker():
        return (
            False,
            "circuit breaker ativo"
        )

    if existe_tx_pendente():
        return (
            False,
            "já existe TX pendente"
        )

    if not w3 or not CONTA:
        return (
            False,
            "Web3/carteira indisponível"
        )

    # --------------------------------------------------------
    # SALDO
    # --------------------------------------------------------

    saldo_ok, motivo_saldo = (
        verificar_saldo_para_operar()
    )

    if not saldo_ok:
        return (
            False,
            motivo_saldo
        )

    # --------------------------------------------------------
    # PAUSED
    # --------------------------------------------------------

    if cofre_pausado(
        cofre
    ):
        return (
            False,
            "cofre ficou pausado"
        )

    # --------------------------------------------------------
    # NOVO CALLREWARD
    # --------------------------------------------------------

    novo_call_reward_wei = (
        obter_call_reward_wei(
            cofre
        )
    )

    if (
        novo_call_reward_wei is None
    ):
        return (
            False,
            "callReward indisponível "
            "na revalidação"
        )

    novo_call_reward_usd = (
        eth_para_usd(
            wei_para_eth(
                novo_call_reward_wei
            )
        )
    )

    if (
        novo_call_reward_usd
        < MARGEM_MINIMA_LUCRO_USD
    ):
        return (
            False,
            "callReward caiu abaixo "
            "da margem mínima"
        )

    if (
        novo_call_reward_usd
        > MAX_LUCRO_ESTIMADO_USD
    ):
        return (
            False,
            "callReward ficou acima "
            "do limite de segurança"
        )

    # --------------------------------------------------------
    # NOVA ESTIMATIVA DE GAS
    # --------------------------------------------------------

    gas_limit, motivo_gas = (
        estimar_gas_harvest(
            cofre
        )
    )

    if gas_limit is None:
        return (
            False,
            motivo_gas
        )

    base_fee = (
        obter_base_fee()
    )

    if base_fee is None:
        return (
            False,
            "base fee indisponível"
        )

    priority_fee = (
        obter_priority_fee()
    )

    max_fee = (
        calcular_max_fee_per_gas(
            base_fee,
            priority_fee
        )
    )

    if max_fee is None:
        return (
            False,
            "max fee ultrapassou "
            "limite absoluto"
        )

    custo_gas_usd = (
        estimar_custo_gas_usd(
            gas_limit,
            max_fee
        )
    )

    if (
        custo_gas_usd is None
    ):
        return (
            False,
            "custo gas inválido"
        )

    if (
        custo_gas_usd
        > MAX_CUSTO_OPERACAO_USD
    ):
        return (
            False,
            "gas ultrapassou limite"
        )

    recompensa_conservadora = (
        novo_call_reward_usd
        * DESCONTO_SLIPPAGE_REAL
    )

    lucro_estimado = (
        recompensa_conservadora
        - custo_gas_usd
    )

    if (
        lucro_estimado
        < MARGEM_MINIMA_LUCRO_USD
    ):
        return (
            False,
            "lucro estimado deixou "
            "de ser suficiente"
        )

    # --------------------------------------------------------
    # SIMULAÇÃO FINAL
    # --------------------------------------------------------

    simulacao_ok, motivo = (
        simular_harvest(
            cofre
        )
    )

    if not simulacao_ok:
        return (
            False,
            motivo
        )

    return (
        True,
        "revalidação OK"
    )


# ============================================================
# CONSTRUÇÃO DA TRANSAÇÃO
# ============================================================

def construir_transacao_harvest(
    cofre
):
    contrato = (
        contrato_harvest(
            cofre
        )
    )

    gas_limit, motivo = (
        estimar_gas_harvest(
            cofre
        )
    )

    if gas_limit is None:
        raise RuntimeError(
            motivo
        )

    base_fee = (
        obter_base_fee()
    )

    if base_fee is None:
        raise RuntimeError(
            "base fee indisponível"
        )

    priority_fee = (
        obter_priority_fee()
    )

    max_fee = (
        calcular_max_fee_per_gas(
            base_fee,
            priority_fee
        )
    )

    if max_fee is None:
        raise RuntimeError(
            "max fee acima do limite"
        )

    nonce = (
        w3.eth.get_transaction_count(
            CONTA,
            "pending"
        )
    )

    tx = (
        contrato
        .functions
        .harvest()
        .build_transaction(
            {
                "from": CONTA,
                "chainId": CHAIN_ID,
                "nonce": nonce,
                "gas": gas_limit,
                "maxFeePerGas": max_fee,
                "maxPriorityFeePerGas": priority_fee,
            }
        )
    )

    return tx


# ============================================================
# CÁLCULO DO GAS REAL
# ============================================================

def obter_gas_real_usd(
    receipt
):
    try:
        gas_used = int(
            receipt["gasUsed"]
        )

        effective_gas_price = (
            receipt.get(
                "effectiveGasPrice"
            )
        )

        if (
            effective_gas_price
            is None
        ):
            effective_gas_price = (
                receipt.get(
                    "gasPrice"
                )
            )

        if (
            effective_gas_price
            is None
        ):
            return 0.0

        custo_wei = (
            gas_used
            * int(
                effective_gas_price
            )
        )

        custo_eth = (
            wei_para_eth(
                custo_wei
            )
        )

        return eth_para_usd(
            custo_eth
        )

    except Exception as e:
        log(
            f"Erro calculando gas real: {e}"
        )

        return 0.0


# ============================================================
# MEDIÇÃO DE SALDOS
# ============================================================

def capturar_saldos():
    return {
        "eth_wei": obter_saldo_eth_wei(),
        "weth_wei": obter_saldo_weth_wei(),
    }


def calcular_delta_saldos(
    antes,
    depois
):
    delta_eth_wei = (
        int(
            depois["eth_wei"]
        )
        - int(
            antes["eth_wei"]
        )
    )

    delta_weth_wei = (
        int(
            depois["weth_wei"]
        )
        - int(
            antes["weth_wei"]
        )
    )

    return (
        delta_eth_wei,
        delta_weth_wei
    )


# ============================================================
# LUCRO REAL
# ============================================================

def calcular_resultado_real(
    saldo_antes,
    saldo_depois,
    gas_real_usd
):
    delta_eth_wei, delta_weth_wei = (
        calcular_delta_saldos(
            saldo_antes,
            saldo_depois
        )
    )

    delta_eth = (
        wei_para_eth(
            delta_eth_wei
        )
    )

    delta_weth = (
        wei_para_eth(
            delta_weth_wei
        )
    )

    # A variação de ETH já inclui o gas pago.
    #
    # Portanto:
    #
    # delta ETH + delta WETH
    #
    # representa a variação líquida desses
    # ativos na carteira.
    #
    lucro_liquido_usd = (
        eth_para_usd(
            delta_eth
        )
        + eth_para_usd(
            delta_weth
        )
    )

    # Reconstituição aproximada da recompensa
    # bruta antes do gas.
    recompensa_bruta_usd = (
        lucro_liquido_usd
        + gas_real_usd
    )

    return {
        "delta_eth_wei":
            delta_eth_wei,

        "delta_weth_wei":
            delta_weth_wei,

        "delta_eth":
            delta_eth,

        "delta_weth":
            delta_weth,

        "lucro_liquido_usd":
            lucro_liquido_usd,

        "recompensa_bruta_usd":
            recompensa_bruta_usd,

        "gas_real_usd":
            gas_real_usd,
    }


# ============================================================
# VERIFICAÇÃO CALLREWARD X RESULTADO REAL
# ============================================================

def verificar_callreward_real(
    call_reward_usd,
    resultado
):
    if (
        call_reward_usd is None
        or call_reward_usd <= 0
    ):
        return {
            "ok": False,
            "motivo":
                "callReward inválido",
            "percentual": 0.0,
        }

    recompensa_real = float(
        resultado[
            "recompensa_bruta_usd"
        ]
    )

    percentual = (
        recompensa_real
        / call_reward_usd
    )

    if (
        abs(
            recompensa_real
            - call_reward_usd
        )
        < MIN_DIVERGENCIA_CALLREWARD_USD
    ):
        percentual = 1.0

    if (
        percentual
        < MIN_CALLREWARD_REALIZACAO
    ):
        return {
            "ok": False,
            "motivo": (
                "recompensa real abaixo "
                "do percentual mínimo "
                "do callReward"
            ),
            "percentual":
                percentual,
        }

    return {
        "ok": True,
        "motivo": "callReward compatível",
        "percentual":
            percentual,
    }


# ============================================================
# EXECUÇÃO REAL
# ============================================================

def executar_harvest_real(
    cofre,
    precheck
):
    global tx_pendente

    if not MODO_ATIVO_ONCHAIN:
        return {
            "ok": False,
            "status": "BLOQUEADO",
            "motivo":
                "modo on-chain não está autorizado",
        }

    # --------------------------------------------------------
    # TRAVA EXTRA
    # --------------------------------------------------------

    if verificar_circuit_breaker():
        return {
            "ok": False,
            "status": "BLOQUEADO",
            "motivo":
                "circuit breaker ativo",
        }

    if existe_tx_pendente():
        return {
            "ok": False,
            "status": "BLOQUEADO",
            "motivo":
                "há TX pendente",
        }

    # --------------------------------------------------------
    # REVALIDAÇÃO FINAL
    # --------------------------------------------------------

    revalidacao_ok, motivo = (
        revalidar_antes_de_enviar(
            cofre,
            precheck
        )
    )

    if not revalidacao_ok:
        return {
            "ok": False,
            "status": "REJEITADO",
            "motivo": motivo,
        }

    # --------------------------------------------------------
    # SALDOS ANTES
    # --------------------------------------------------------

    saldo_antes = (
        capturar_saldos()
    )

    # --------------------------------------------------------
    # CONSTRUIR TRANSAÇÃO
    # --------------------------------------------------------

    try:
        tx = (
            construir_transacao_harvest(
                cofre
            )
        )

    except Exception as e:
        return {
            "ok": False,
            "status": "ERRO",
            "motivo":
                f"falha construindo TX: {e}",
        }

    # --------------------------------------------------------
    # ÚLTIMA TRAVA DE GAS
    # --------------------------------------------------------

    try:
        max_fee = int(
            tx["maxFeePerGas"]
        )

        limite_gas = (
            gwei_para_wei(
                MAX_GAS_PRICE_GWEI
            )
        )

        if max_fee > limite_gas:
            return {
                "ok": False,
                "status": "REJEITADO",
                "motivo":
                    "maxFeePerGas acima "
                    "do limite",
            }

    except Exception as e:
        return {
            "ok": False,
            "status": "ERRO",
            "motivo":
                f"erro validando gas: {e}",
        }

    # --------------------------------------------------------
    # ASSINATURA
    # --------------------------------------------------------

    try:
        conta_assinante = (
            w3.eth.account.from_key(
                PRIVATE_KEY
            )
        )

        endereco_assinante = (
            Web3.to_checksum_address(
                conta_assinante.address
            )
        )

        if (
            endereco_assinante
            != CONTA
        ):
            ativar_circuit_breaker(
                "private key não corresponde à carteira"
            )

            return {
                "ok": False,
                "status": "BLOQUEADO",
                "motivo":
                    "inconsistência de carteira",
            }

        tx_assinada = (
            w3.eth.account.sign_transaction(
                tx,
                PRIVATE_KEY
            )
        )

    except Exception as e:
        ativar_circuit_breaker(
            "falha ao assinar transação"
        )

        return {
            "ok": False,
            "status": "ERRO",
            "motivo":
                f"falha assinatura: {e}",
        }

    # --------------------------------------------------------
    # ENVIO
    # --------------------------------------------------------

    try:
        tx_hash = (
            w3.eth.send_raw_transaction(
                tx_assinada.raw_transaction
            )
        )

        tx_hash_hex = (
            tx_hash.hex()
        )

        registrar_tx_pendente(
            tx_hash_hex,
            cofre
        )

        log(
            f"🚀 TX enviada: "
            f"{tx_hash_hex}"
        )

    except Exception as e:
        ativar_circuit_breaker(
            "falha ao enviar transação"
        )

        return {
            "ok": False,
            "status": "ERRO_ENVIO",
            "motivo":
                f"falha envio: {e}",
        }

    # --------------------------------------------------------
    # AGUARDAR CONFIRMAÇÃO
    # --------------------------------------------------------

    try:
        receipt = (
            w3.eth.wait_for_transaction_receipt(
                tx_hash,
                timeout=TIMEOUT_TX_SEG
            )
        )

    except TimeExhausted:
        ativar_circuit_breaker(
            "transação não confirmou dentro do timeout"
        )

        return {
            "ok": False,
            "status": "TIMEOUT",
            "motivo":
                "TX não confirmou dentro do prazo",
            "tx_hash":
                tx_hash_hex,
        }

    except Exception as e:
        ativar_circuit_breaker(
            "erro aguardando confirmação"
        )

        return {
            "ok": False,
            "status": "ERRO_CONFIRMACAO",
            "motivo":
                f"erro confirmação: {e}",
            "tx_hash":
                tx_hash_hex,
        }

    finally:
        # A TX deixou de estar pendente
        # após o wait_for_transaction_receipt.
        limpar_tx_pendente()

    # --------------------------------------------------------
    # STATUS DA RECEIPT
    # --------------------------------------------------------

    try:
        status_receipt = int(
            receipt["status"]
        )
    except Exception:
        status_receipt = 0

    if status_receipt != 1:
        registrar_falha_sem_lucro_cofre(
            cofre,
            "transação revertida"
        )

        ativar_circuit_breaker(
            "transação revertida"
        )

        registrar_operacao(
            cofre,
            "REVERT",
            "TX revertida",
            0.0,
            0.0,
            tx_hash_hex
        )

        return {
            "ok": False,
            "status": "REVERT",
            "motivo":
                "transação revertida",
            "tx_hash":
                tx_hash_hex,
        }

    # --------------------------------------------------------
    # GAS REAL
    # --------------------------------------------------------

    gas_real_usd = (
        obter_gas_real_usd(
            receipt
        )
    )

    # --------------------------------------------------------
    # PEQUENA ESPERA PARA ATUALIZAÇÃO
    # --------------------------------------------------------

    time.sleep(
        1.0
    )

    # --------------------------------------------------------
    # SALDO DEPOIS
    # --------------------------------------------------------

    saldo_depois = (
        capturar_saldos()
    )

    resultado = (
        calcular_resultado_real(
            saldo_antes,
            saldo_depois,
            gas_real_usd
        )
    )

    # --------------------------------------------------------
    # COMPARAÇÃO COM CALLREWARD
    # --------------------------------------------------------

    call_reward_usd = (
        precheck.get(
            "call_reward_usd"
        )
    )

    verificacao = (
        verificar_callreward_real(
            call_reward_usd,
            resultado
        )
    )

    percentual = (
        verificacao[
            "percentual"
        ]
    )

    lucro_liquido = float(
        resultado[
            "lucro_liquido_usd"
        ]
    )

    # --------------------------------------------------------
    # REGISTRO DE GAS
    # --------------------------------------------------------

    global gas_total_usd

    with _lock:
        gas_total_usd += (
            gas_real_usd
        )

    # --------------------------------------------------------
    # SE A RECOMPENSA REAL FOI RUIM
    # --------------------------------------------------------

    if not verificacao["ok"]:

        registrar_falha_sem_lucro_cofre(
            cofre,
            verificacao["motivo"]
        )

        registrar_operacao(
            cofre,
            "RECOMPENSA_DIVERGENTE",
            (
                f"callReward={usd(call_reward_usd)} | "
                f"real={usd(resultado['recompensa_bruta_usd'])} | "
                f"realização={percentual * 100:.2f}% | "
                f"gas={usd(gas_real_usd)}"
            ),
            lucro_liquido,
            gas_real_usd,
            tx_hash_hex
        )

        return {
            "ok": False,
            "status":
                "RECOMPENSA_DIVERGENTE",
            "motivo":
                verificacao["motivo"],
            "tx_hash":
                tx_hash_hex,
            "resultado":
                resultado,
            "percentual":
                percentual,
        }

    # --------------------------------------------------------
    # LUCRO NEGATIVO
    # --------------------------------------------------------

    if lucro_liquido <= 0:

        registrar_falha_sem_lucro_cofre(
            cofre,
            "harvest confirmado sem lucro líquido"
        )

        registrar_perda_diaria(
            abs(
                lucro_liquido
            )
        )

        registrar_operacao(
            cofre,
            "SEM_LUCRO",
            (
                f"callReward={usd(call_reward_usd)} | "
                f"recompensa_real={usd(resultado['recompensa_bruta_usd'])} | "
                f"gas={usd(gas_real_usd)}"
            ),
            lucro_liquido,
            gas_real_usd,
            tx_hash_hex
        )

        return {
            "ok": False,
            "status": "SEM_LUCRO",
            "motivo":
                "TX confirmou, mas não houve lucro líquido",
            "tx_hash":
                tx_hash_hex,
            "resultado":
                resultado,
        }

    # --------------------------------------------------------
    # SUCESSO REAL
    # --------------------------------------------------------

    limpar_falhas_cofre(
        cofre
    )

    registrar_confirmacao_confiavel(
        cofre
    )

    registrar_operacao(
        cofre,
        "LUCRO_REAL",
        (
            f"callReward={usd(call_reward_usd)} | "
            f"recompensa_real={usd(resultado['recompensa_bruta_usd'])} | "
            f"realização={percentual * 100:.2f}% | "
            f"gas={usd(gas_real_usd)} | "
            f"ETH Δ={resultado['delta_eth']:.8f} | "
            f"WETH Δ={resultado['delta_weth']:.8f}"
        ),
        lucro_liquido,
        gas_real_usd,
        tx_hash_hex
    )

    return {
        "ok": True,
        "status": "LUCRO_REAL",
        "motivo":
            "harvest confirmado e lucro real positivo",
        "tx_hash":
            tx_hash_hex,
        "resultado":
            resultado,
        "percentual":
            percentual,
    }

# ============================================================
# PARTE 3/4
# GAS, SIMULAÇÃO, REVALIDAÇÃO E EXECUÇÃO REAL
# ============================================================


# ============================================================
# GAS
# ============================================================

def obter_base_fee():
    try:
        bloco = w3.eth.get_block(
            "latest"
        )

        base_fee = bloco.get(
            "baseFeePerGas"
        )

        if base_fee is None:
            return None

        return int(base_fee)

    except Exception as e:
        log(
            f"Erro ao obter baseFeePerGas: {e}"
        )

        return None


def obter_priority_fee():
    try:
        try:
            priority = int(
                w3.eth.max_priority_fee
            )
        except Exception:
            priority = gwei_para_wei(
                GORJETA_GWEI
            )

        limite = gwei_para_wei(
            GORJETA_MAX_GWEI
        )

        if priority > limite:
            priority = limite

        return priority

    except Exception:
        return gwei_para_wei(
            GORJETA_GWEI
        )


def calcular_max_fee_per_gas(
    base_fee,
    priority_fee
):
    if base_fee is None:
        return None

    # Margem controlada.
    #
    # NÃO usamos mais simplesmente:
    # base_fee * 2
    #
    # porque isso pode aumentar demais o teto.
    max_fee = (
        int(base_fee * 1.20)
        + int(priority_fee)
    )

    limite_absoluto = (
        gwei_para_wei(
            MAX_GAS_PRICE_GWEI
        )
    )

    if max_fee > limite_absoluto:
        return None

    return max_fee


def estimar_custo_gas_usd(
    gas_limit,
    max_fee_per_gas
):
    if (
        gas_limit is None
        or max_fee_per_gas is None
    ):
        return None

    custo_wei = (
        int(gas_limit)
        * int(max_fee_per_gas)
    )

    custo_eth = (
        wei_para_eth(
            custo_wei
        )
    )

    return eth_para_usd(
        custo_eth
    )


# ============================================================
# ESTIMATIVA DE GAS
# ============================================================

def estimar_gas_harvest(
    cofre
):
    try:
        contrato = (
            contrato_harvest(
                cofre
            )
        )

        gas_estimado = (
            contrato
            .functions
            .harvest()
            .estimate_gas(
                {
                    "from": CONTA
                }
            )
        )

        gas_estimado = int(
            gas_estimado
        )

        if gas_estimado <= 0:
            return (
                None,
                "estimativa de gas inválida"
            )

        if gas_estimado > MAX_GAS_LIMIT:
            return (
                None,
                "gas estimado acima do limite"
            )

        gas_limit = int(
            gas_estimado
            * MARGEM_SEGURANCA_GAS
        )

        if gas_limit > MAX_GAS_LIMIT:
            gas_limit = (
                MAX_GAS_LIMIT
            )

        return (
            gas_limit,
            "OK"
        )

    except Exception as e:
        return (
            None,
            f"falha estimate_gas: {e}"
        )


# ============================================================
# SIMULAÇÃO
# ============================================================

def simular_harvest(
    cofre
):
    try:
        contrato = (
            contrato_harvest(
                cofre
            )
        )

        contrato.functions.harvest().call(
            {
                "from": CONTA
            }
        )

        return (
            True,
            "simulação OK"
        )

    except ContractLogicError as e:
        return (
            False,
            f"revert na simulação: {e}"
        )

    except Exception as e:
        return (
            False,
            f"falha na simulação: {e}"
        )


# ============================================================
# PRÉ-CHECK COMPLETO
# ============================================================

def precheck_operacao(
    cofre
):
    """
    Faz todas as verificações ANTES de qualquer assinatura.

    Retorna um dicionário com tudo necessário para
    decidir se a operação pode ou não prosseguir.
    """

    resultado = {
        "ok": False,
        "motivo": "",
        "call_reward_wei": None,
        "call_reward_usd": None,
        "gas_limit": None,
        "base_fee": None,
        "priority_fee": None,
        "max_fee_per_gas": None,
        "custo_gas_usd": None,
    }

    if verificar_circuit_breaker():
        resultado[
            "motivo"
        ] = "circuit breaker ativo"

        return resultado

    if existe_tx_pendente():
        resultado[
            "motivo"
        ] = "existe transação pendente"

        return resultado

    if not w3 or not CONTA:
        resultado[
            "motivo"
        ] = "Web3 ou carteira indisponível"

        return resultado

    if not saldo_reserva_suficiente():
        resultado[
            "motivo"
        ] = "reserva mínima de ETH não preservada"

        return resultado

    if cofre_em_quarentena(
        cofre
    ):
        resultado[
            "motivo"
        ] = "cofre em quarentena"

        return resultado

    if (
        APENAS_COFRES_CONFIAVEIS
        and not cofre_confiavel(
            cofre
        )
    ):
        resultado[
            "motivo"
        ] = "cofre não é confiável"

        return resultado

    # --------------------------------------------------------
    # PREÇO
    # --------------------------------------------------------

    preco_atual = (
        obter_preco_eth_usd()
    )

    if (
        preco_atual is None
        or preco_atual <= 0
    ):
        resultado[
            "motivo"
        ] = "preço ETH inválido"

        return resultado

    # --------------------------------------------------------
    # PAUSED
    # --------------------------------------------------------

    if cofre_pausado(
        cofre
    ):
        resultado[
            "motivo"
        ] = "cofre pausado"

        return resultado

    # --------------------------------------------------------
    # CALLREWARD
    # --------------------------------------------------------

    call_reward_wei = (
        obter_call_reward_wei(
            cofre
        )
    )

    if call_reward_wei is None:
        resultado[
            "motivo"
        ] = "callReward() indisponível"

        return resultado

    if call_reward_wei <= 0:
        resultado[
            "motivo"
        ] = "callReward() igual a zero"

        return resultado

    call_reward_usd = (
        eth_para_usd(
            wei_para_eth(
                call_reward_wei
            )
        )
    )

    resultado[
        "call_reward_wei"
    ] = call_reward_wei

    resultado[
        "call_reward_usd"
    ] = call_reward_usd

    # --------------------------------------------------------
    # FILTRO DE LUCRO ESTIMADO
    # --------------------------------------------------------

    if (
        call_reward_usd
        < MARGEM_MINIMA_LUCRO_USD
    ):
        resultado[
            "motivo"
        ] = (
            "callReward abaixo da "
            "margem mínima"
        )

        return resultado

    if (
        call_reward_usd
        > MAX_LUCRO_ESTIMADO_USD
    ):
        resultado[
            "motivo"
        ] = (
            "callReward acima do "
            "máximo esperado"
        )

        return resultado

    # --------------------------------------------------------
    # GAS
    # --------------------------------------------------------

    gas_limit, motivo_gas = (
        estimar_gas_harvest(
            cofre
        )
    )

    if gas_limit is None:
        resultado[
            "motivo"
        ] = motivo_gas

        return resultado

    resultado[
        "gas_limit"
    ] = gas_limit

    base_fee = (
        obter_base_fee()
    )

    if base_fee is None:
        resultado[
            "motivo"
        ] = "base fee indisponível"

        return resultado

    resultado[
        "base_fee"
    ] = base_fee

    priority_fee = (
        obter_priority_fee()
    )

    resultado[
        "priority_fee"
    ] = priority_fee

    max_fee_per_gas = (
        calcular_max_fee_per_gas(
            base_fee,
            priority_fee
        )
    )

    if max_fee_per_gas is None:
        resultado[
            "motivo"
        ] = (
            "gas price acima do "
            "limite absoluto"
        )

        return resultado

    resultado[
        "max_fee_per_gas"
    ] = max_fee_per_gas

    custo_gas_usd = (
        estimar_custo_gas_usd(
            gas_limit,
            max_fee_per_gas
        )
    )

    if (
        custo_gas_usd is None
    ):
        resultado[
            "motivo"
        ] = "não foi possível calcular gas"

        return resultado

    resultado[
        "custo_gas_usd"
    ] = custo_gas_usd

    # --------------------------------------------------------
    # TRAVA DE CUSTO
    # --------------------------------------------------------

    if (
        custo_gas_usd
        > MAX_CUSTO_OPERACAO_USD
    ):
        resultado[
            "motivo"
        ] = (
            "custo estimado de gas "
            f"{usd(custo_gas_usd)} "
            "acima do limite "
            f"{usd(MAX_CUSTO_OPERACAO_USD)}"
        )

        return resultado

    # --------------------------------------------------------
    # LUCRO ESTIMADO CONSERVADOR
    # --------------------------------------------------------

    recompensa_conservadora = (
        call_reward_usd
        * DESCONTO_SLIPPAGE_REAL
    )

    lucro_estimado = (
        recompensa_conservadora
        - custo_gas_usd
    )

    if (
        lucro_estimado
        < MARGEM_MINIMA_LUCRO_USD
    ):
        resultado[
            "motivo"
        ] = (
            "lucro líquido estimado "
            "abaixo da margem mínima"
        )

        return resultado

    # --------------------------------------------------------
    # SIMULAÇÃO
    # --------------------------------------------------------

    simulacao_ok, motivo_simulacao = (
        simular_harvest(
            cofre
        )
    )

    if not simulacao_ok:
        resultado[
            "motivo"
        ] = motivo_simulacao

        return resultado

    resultado[
        "ok"
    ] = True

    resultado[
        "motivo"
    ] = (
        "pré-check OK"
    )

    return resultado


# ============================================================
# REVALIDAÇÃO IMEDIATAMENTE ANTES DA ASSINATURA
# ============================================================

def revalidar_antes_de_enviar(
    cofre,
    dados_precheck
):
    """
    Não confiamos em um precheck antigo.

    O estado on-chain pode mudar entre:
    precheck -> assinatura -> envio.

    Por isso repetimos as verificações críticas.
    """

    if verificar_circuit_breaker():
        return (
            False,
            "circuit breaker ativo"
        )

    if existe_tx_pendente():
        return (
            False,
            "já existe TX pendente"
        )

    if not w3 or not CONTA:
        return (
            False,
            "Web3/carteira indisponível"
        )

    # --------------------------------------------------------
    # SALDO
    # --------------------------------------------------------

    saldo_ok, motivo_saldo = (
        verificar_saldo_para_operar()
    )

    if not saldo_ok:
        return (
            False,
            motivo_saldo
        )

    # --------------------------------------------------------
    # PAUSED
    # --------------------------------------------------------

    if cofre_pausado(
        cofre
    ):
        return (
            False,
            "cofre ficou pausado"
        )

    # --------------------------------------------------------
    # NOVO CALLREWARD
    # --------------------------------------------------------

    novo_call_reward_wei = (
        obter_call_reward_wei(
            cofre
        )
    )

    if (
        novo_call_reward_wei is None
    ):
        return (
            False,
            "callReward indisponível "
            "na revalidação"
        )

    novo_call_reward_usd = (
        eth_para_usd(
            wei_para_eth(
                novo_call_reward_wei
            )
        )
    )

    if (
        novo_call_reward_usd
        < MARGEM_MINIMA_LUCRO_USD
    ):
        return (
            False,
            "callReward caiu abaixo "
            "da margem mínima"
        )

    if (
        novo_call_reward_usd
        > MAX_LUCRO_ESTIMADO_USD
    ):
        return (
            False,
            "callReward ficou acima "
            "do limite de segurança"
        )

    # --------------------------------------------------------
    # NOVA ESTIMATIVA DE GAS
    # --------------------------------------------------------

    gas_limit, motivo_gas = (
        estimar_gas_harvest(
            cofre
        )
    )

    if gas_limit is None:
        return (
            False,
            motivo_gas
        )

    base_fee = (
        obter_base_fee()
    )

    if base_fee is None:
        return (
            False,
            "base fee indisponível"
        )

    priority_fee = (
        obter_priority_fee()
    )

    max_fee = (
        calcular_max_fee_per_gas(
            base_fee,
            priority_fee
        )
    )

    if max_fee is None:
        return (
            False,
            "max fee ultrapassou "
            "limite absoluto"
        )

    custo_gas_usd = (
        estimar_custo_gas_usd(
            gas_limit,
            max_fee
        )
    )

    if (
        custo_gas_usd is None
    ):
        return (
            False,
            "custo gas inválido"
        )

    if (
        custo_gas_usd
        > MAX_CUSTO_OPERACAO_USD
    ):
        return (
            False,
            "gas ultrapassou limite"
        )

    recompensa_conservadora = (
        novo_call_reward_usd
        * DESCONTO_SLIPPAGE_REAL
    )

    lucro_estimado = (
        recompensa_conservadora
        - custo_gas_usd
    )

    if (
        lucro_estimado
        < MARGEM_MINIMA_LUCRO_USD
    ):
        return (
            False,
            "lucro estimado deixou "
            "de ser suficiente"
        )

    # --------------------------------------------------------
    # SIMULAÇÃO FINAL
    # --------------------------------------------------------

    simulacao_ok, motivo = (
        simular_harvest(
            cofre
        )
    )

    if not simulacao_ok:
        return (
            False,
            motivo
        )

    return (
        True,
        "revalidação OK"
    )


# ============================================================
# CONSTRUÇÃO DA TRANSAÇÃO
# ============================================================

def construir_transacao_harvest(
    cofre
):
    contrato = (
        contrato_harvest(
            cofre
        )
    )

    gas_limit, motivo = (
        estimar_gas_harvest(
            cofre
        )
    )

    if gas_limit is None:
        raise RuntimeError(
            motivo
        )

    base_fee = (
        obter_base_fee()
    )

    if base_fee is None:
        raise RuntimeError(
            "base fee indisponível"
        )

    priority_fee = (
        obter_priority_fee()
    )

    max_fee = (
        calcular_max_fee_per_gas(
            base_fee,
            priority_fee
        )
    )

    if max_fee is None:
        raise RuntimeError(
            "max fee acima do limite"
        )

    nonce = (
        w3.eth.get_transaction_count(
            CONTA,
            "pending"
        )
    )

    tx = (
        contrato
        .functions
        .harvest()
        .build_transaction(
            {
                "from": CONTA,
                "chainId": CHAIN_ID,
                "nonce": nonce,
                "gas": gas_limit,
                "maxFeePerGas": max_fee,
                "maxPriorityFeePerGas": priority_fee,
            }
        )
    )

    return tx


# ============================================================
# CÁLCULO DO GAS REAL
# ============================================================

def obter_gas_real_usd(
    receipt
):
    try:
        gas_used = int(
            receipt["gasUsed"]
        )

        effective_gas_price = (
            receipt.get(
                "effectiveGasPrice"
            )
        )

        if (
            effective_gas_price
            is None
        ):
            effective_gas_price = (
                receipt.get(
                    "gasPrice"
                )
            )

        if (
            effective_gas_price
            is None
        ):
            return 0.0

        custo_wei = (
            gas_used
            * int(
                effective_gas_price
            )
        )

        custo_eth = (
            wei_para_eth(
                custo_wei
            )
        )

        return eth_para_usd(
            custo_eth
        )

    except Exception as e:
        log(
            f"Erro calculando gas real: {e}"
        )

        return 0.0


# ============================================================
# MEDIÇÃO DE SALDOS
# ============================================================

def capturar_saldos():
    return {
        "eth_wei": obter_saldo_eth_wei(),
        "weth_wei": obter_saldo_weth_wei(),
    }


def calcular_delta_saldos(
    antes,
    depois
):
    delta_eth_wei = (
        int(
            depois["eth_wei"]
        )
        - int(
            antes["eth_wei"]
        )
    )

    delta_weth_wei = (
        int(
            depois["weth_wei"]
        )
        - int(
            antes["weth_wei"]
        )
    )

    return (
        delta_eth_wei,
        delta_weth_wei
    )


# ============================================================
# LUCRO REAL
# ============================================================

def calcular_resultado_real(
    saldo_antes,
    saldo_depois,
    gas_real_usd
):
    delta_eth_wei, delta_weth_wei = (
        calcular_delta_saldos(
            saldo_antes,
            saldo_depois
        )
    )

    delta_eth = (
        wei_para_eth(
            delta_eth_wei
        )
    )

    delta_weth = (
        wei_para_eth(
            delta_weth_wei
        )
    )

    # A variação de ETH já inclui o gas pago.
    #
    # Portanto:
    #
    # delta ETH + delta WETH
    #
    # representa a variação líquida desses
    # ativos na carteira.
    #
    lucro_liquido_usd = (
        eth_para_usd(
            delta_eth
        )
        + eth_para_usd(
            delta_weth
        )
    )

    # Reconstituição aproximada da recompensa
    # bruta antes do gas.
    recompensa_bruta_usd = (
        lucro_liquido_usd
        + gas_real_usd
    )

    return {
        "delta_eth_wei":
            delta_eth_wei,

        "delta_weth_wei":
            delta_weth_wei,

        "delta_eth":
            delta_eth,

        "delta_weth":
            delta_weth,

        "lucro_liquido_usd":
            lucro_liquido_usd,

        "recompensa_bruta_usd":
            recompensa_bruta_usd,

        "gas_real_usd":
            gas_real_usd,
    }


# ============================================================
# VERIFICAÇÃO CALLREWARD X RESULTADO REAL
# ============================================================

def verificar_callreward_real(
    call_reward_usd,
    resultado
):
    if (
        call_reward_usd is None
        or call_reward_usd <= 0
    ):
        return {
            "ok": False,
            "motivo":
                "callReward inválido",
            "percentual": 0.0,
        }

    recompensa_real = float(
        resultado[
            "recompensa_bruta_usd"
        ]
    )

    percentual = (
        recompensa_real
        / call_reward_usd
    )

    if (
        abs(
            recompensa_real
            - call_reward_usd
        )
        < MIN_DIVERGENCIA_CALLREWARD_USD
    ):
        percentual = 1.0

    if (
        percentual
        < MIN_CALLREWARD_REALIZACAO
    ):
        return {
            "ok": False,
            "motivo": (
                "recompensa real abaixo "
                "do percentual mínimo "
                "do callReward"
            ),
            "percentual":
                percentual,
        }

    return {
        "ok": True,
        "motivo": "callReward compatível",
        "percentual":
            percentual,
    }


# ============================================================
# EXECUÇÃO REAL
# ============================================================

def executar_harvest_real(
    cofre,
    precheck
):
    global tx_pendente

    if not MODO_ATIVO_ONCHAIN:
        return {
            "ok": False,
            "status": "BLOQUEADO",
            "motivo":
                "modo on-chain não está autorizado",
        }

    # --------------------------------------------------------
    # TRAVA EXTRA
    # --------------------------------------------------------

    if verificar_circuit_breaker():
        return {
            "ok": False,
            "status": "BLOQUEADO",
            "motivo":
                "circuit breaker ativo",
        }

    if existe_tx_pendente():
        return {
            "ok": False,
            "status": "BLOQUEADO",
            "motivo":
                "há TX pendente",
        }

    # --------------------------------------------------------
    # REVALIDAÇÃO FINAL
    # --------------------------------------------------------

    revalidacao_ok, motivo = (
        revalidar_antes_de_enviar(
            cofre,
            precheck
        )
    )

    if not revalidacao_ok:
        return {
            "ok": False,
            "status": "REJEITADO",
            "motivo": motivo,
        }

    # --------------------------------------------------------
    # SALDOS ANTES
    # --------------------------------------------------------

    saldo_antes = (
        capturar_saldos()
    )

    # --------------------------------------------------------
    # CONSTRUIR TRANSAÇÃO
    # --------------------------------------------------------

    try:
        tx = (
            construir_transacao_harvest(
                cofre
            )
        )

    except Exception as e:
        return {
            "ok": False,
            "status": "ERRO",
            "motivo":
                f"falha construindo TX: {e}",
        }

    # --------------------------------------------------------
    # ÚLTIMA TRAVA DE GAS
    # --------------------------------------------------------

    try:
        max_fee = int(
            tx["maxFeePerGas"]
        )

        limite_gas = (
            gwei_para_wei(
                MAX_GAS_PRICE_GWEI
            )
        )

        if max_fee > limite_gas:
            return {
                "ok": False,
                "status": "REJEITADO",
                "motivo":
                    "maxFeePerGas acima "
                    "do limite",
            }

    except Exception as e:
        return {
            "ok": False,
            "status": "ERRO",
            "motivo":
                f"erro validando gas: {e}",
        }

    # --------------------------------------------------------
    # ASSINATURA
    # --------------------------------------------------------

    try:
        conta_assinante = (
            w3.eth.account.from_key(
                PRIVATE_KEY
            )
        )

        endereco_assinante = (
            Web3.to_checksum_address(
                conta_assinante.address
            )
        )

        if (
            endereco_assinante
            != CONTA
        ):
            ativar_circuit_breaker(
                "private key não corresponde à carteira"
            )

            return {
                "ok": False,
                "status": "BLOQUEADO",
                "motivo":
                    "inconsistência de carteira",
            }

        tx_assinada = (
            w3.eth.account.sign_transaction(
                tx,
                PRIVATE_KEY
            )
        )

    except Exception as e:
        ativar_circuit_breaker(
            "falha ao assinar transação"
        )

        return {
            "ok": False,
            "status": "ERRO",
            "motivo":
                f"falha assinatura: {e}",
        }

    # --------------------------------------------------------
    # ENVIO
    # --------------------------------------------------------

    try:
        tx_hash = (
            w3.eth.send_raw_transaction(
                tx_assinada.raw_transaction
            )
        )

        tx_hash_hex = (
            tx_hash.hex()
        )

        registrar_tx_pendente(
            tx_hash_hex,
            cofre
        )

        log(
            f"🚀 TX enviada: "
            f"{tx_hash_hex}"
        )

    except Exception as e:
        ativar_circuit_breaker(
            "falha ao enviar transação"
        )

        return {
            "ok": False,
            "status": "ERRO_ENVIO",
            "motivo":
                f"falha envio: {e}",
        }

    # --------------------------------------------------------
    # AGUARDAR CONFIRMAÇÃO
    # --------------------------------------------------------

    try:
        receipt = (
            w3.eth.wait_for_transaction_receipt(
                tx_hash,
                timeout=TIMEOUT_TX_SEG
            )
        )

    except TimeExhausted:
        ativar_circuit_breaker(
            "transação não confirmou dentro do timeout"
        )

        return {
            "ok": False,
            "status": "TIMEOUT",
            "motivo":
                "TX não confirmou dentro do prazo",
            "tx_hash":
                tx_hash_hex,
        }

    except Exception as e:
        ativar_circuit_breaker(
            "erro aguardando confirmação"
        )

        return {
            "ok": False,
            "status": "ERRO_CONFIRMACAO",
            "motivo":
                f"erro confirmação: {e}",
            "tx_hash":
                tx_hash_hex,
        }

    finally:
        # A TX deixou de estar pendente
        # após o wait_for_transaction_receipt.
        limpar_tx_pendente()

    # --------------------------------------------------------
    # STATUS DA RECEIPT
    # --------------------------------------------------------

    try:
        status_receipt = int(
            receipt["status"]
        )
    except Exception:
        status_receipt = 0

    if status_receipt != 1:
        registrar_falha_sem_lucro_cofre(
            cofre,
            "transação revertida"
        )

        ativar_circuit_breaker(
            "transação revertida"
        )

        registrar_operacao(
            cofre,
            "REVERT",
            "TX revertida",
            0.0,
            0.0,
            tx_hash_hex
        )

        return {
            "ok": False,
            "status": "REVERT",
            "motivo":
                "transação revertida",
            "tx_hash":
                tx_hash_hex,
        }

    # --------------------------------------------------------
    # GAS REAL
    # --------------------------------------------------------

    gas_real_usd = (
        obter_gas_real_usd(
            receipt
        )
    )

    # --------------------------------------------------------
    # PEQUENA ESPERA PARA ATUALIZAÇÃO
    # --------------------------------------------------------

    time.sleep(
        1.0
    )

    # --------------------------------------------------------
    # SALDO DEPOIS
    # --------------------------------------------------------

    saldo_depois = (
        capturar_saldos()
    )

    resultado = (
        calcular_resultado_real(
            saldo_antes,
            saldo_depois,
            gas_real_usd
        )
    )

    # --------------------------------------------------------
    # COMPARAÇÃO COM CALLREWARD
    # --------------------------------------------------------

    call_reward_usd = (
        precheck.get(
            "call_reward_usd"
        )
    )

    verificacao = (
        verificar_callreward_real(
            call_reward_usd,
            resultado
        )
    )

    percentual = (
        verificacao[
            "percentual"
        ]
    )

    lucro_liquido = float(
        resultado[
            "lucro_liquido_usd"
        ]
    )

    # --------------------------------------------------------
    # REGISTRO DE GAS
    # --------------------------------------------------------

    global gas_total_usd

    with _lock:
        gas_total_usd += (
            gas_real_usd
        )

    # --------------------------------------------------------
    # SE A RECOMPENSA REAL FOI RUIM
    # --------------------------------------------------------

    if not verificacao["ok"]:

        registrar_falha_sem_lucro_cofre(
            cofre,
            verificacao["motivo"]
        )

        registrar_operacao(
            cofre,
            "RECOMPENSA_DIVERGENTE",
            (
                f"callReward={usd(call_reward_usd)} | "
                f"real={usd(resultado['recompensa_bruta_usd'])} | "
                f"realização={percentual * 100:.2f}% | "
                f"gas={usd(gas_real_usd)}"
            ),
            lucro_liquido,
            gas_real_usd,
            tx_hash_hex
        )

        return {
            "ok": False,
            "status":
                "RECOMPENSA_DIVERGENTE",
            "motivo":
                verificacao["motivo"],
            "tx_hash":
                tx_hash_hex,
            "resultado":
                resultado,
            "percentual":
                percentual,
        }

    # --------------------------------------------------------
    # LUCRO NEGATIVO
    # --------------------------------------------------------

    if lucro_liquido <= 0:

        registrar_falha_sem_lucro_cofre(
            cofre,
            "harvest confirmado sem lucro líquido"
        )

        registrar_perda_diaria(
            abs(
                lucro_liquido
            )
        )

        registrar_operacao(
            cofre,
            "SEM_LUCRO",
            (
                f"callReward={usd(call_reward_usd)} | "
                f"recompensa_real={usd(resultado['recompensa_bruta_usd'])} | "
                f"gas={usd(gas_real_usd)}"
            ),
            lucro_liquido,
            gas_real_usd,
            tx_hash_hex
        )

        return {
            "ok": False,
            "status": "SEM_LUCRO",
            "motivo":
                "TX confirmou, mas não houve lucro líquido",
            "tx_hash":
                tx_hash_hex,
            "resultado":
                resultado,
        }

    # --------------------------------------------------------
    # SUCESSO REAL
    # --------------------------------------------------------

    limpar_falhas_cofre(
        cofre
    )

    registrar_confirmacao_confiavel(
        cofre
    )

    registrar_operacao(
        cofre,
        "LUCRO_REAL",
        (
            f"callReward={usd(call_reward_usd)} | "
            f"recompensa_real={usd(resultado['recompensa_bruta_usd'])} | "
            f"realização={percentual * 100:.2f}% | "
            f"gas={usd(gas_real_usd)} | "
            f"ETH Δ={resultado['delta_eth']:.8f} | "
            f"WETH Δ={resultado['delta_weth']:.8f}"
        ),
        lucro_liquido,
        gas_real_usd,
        tx_hash_hex
    )

    return {
        "ok": True,
        "status": "LUCRO_REAL",
        "motivo":
            "harvest confirmado e lucro real positivo",
        "tx_hash":
            tx_hash_hex,
        "resultado":
            resultado,
        "percentual":
            percentual,
    }
