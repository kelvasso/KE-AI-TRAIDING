
import streamlit as st
import pandas as pd
import numpy as np
import requests
import websocket
import threading
import json
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# =========================================================
# KE AI TRADING 6.1
# WebSocket + pré-sinal + confirmação antecipada
# =========================================================

st.set_page_config(
    page_title="KE AI TRADING",
    page_icon="📊",
    layout="centered"
)

st.markdown("""
<style>
.block-container {
    max-width: 720px !important;
    padding: 1rem 0.65rem 2rem 0.65rem !important;
}
div[data-testid="stVerticalBlock"] {
    gap: 0.5rem;
}
div.stButton > button {
    width: 100%;
    min-height: 42px;
    border-radius: 10px;
}
</style>
""", unsafe_allow_html=True)

st.title("📊 KE AI TRADING")
st.caption("Versão 6.1 | WebSocket em tempo real")

BASE_URL = "https://api.kraken.com/0/public"
WS_URL = "wss://ws.kraken.com/v2"
FUSO = ZoneInfo("America/Sao_Paulo")

ATIVOS = {
    "BTC/USD": "XBTUSD",
    "ETH/USD": "ETHUSD",
    "SOL/USD": "SOLUSD",
    "XRP/USD": "XRPUSD",
    "ADA/USD": "ADAUSD",
    "DOGE/USD": "XDGUSD",
    "LTC/USD": "LTCUSD",
    "LINK/USD": "LINKUSD"
}

PERIODOS = {"M1": 1, "M5": 5, "M15": 15}

ANTECEDENCIA_CONFIRMACAO = 2.5
FRESCOR_MAXIMO_SEGUNDOS = 2.0
DURACAO_FRAGMENTO = 1

# =========================================================
# WEBSOCKET GLOBAL
# =========================================================

WS_CACHE = {}
WS_LOCK = threading.Lock()
WS_THREAD_STARTED = False
WS_STATUS = {"conectado": False, "mensagem": "Aguardando conexão"}


def receber_mensagem(ws, mensagem):
    try:
        dados = json.loads(mensagem)

        if dados.get("channel") != "trade":
            return

        for trade in dados.get("data", []):
            simbolo = trade.get("symbol")
            preco = float(trade.get("price"))
            horario = datetime.fromisoformat(
                trade["timestamp"].replace("Z", "+00:00")
            )

            with WS_LOCK:
                WS_CACHE[simbolo] = {
                    "preco": preco,
                    "horario": horario
                }

    except Exception:
        pass


def abrir_websocket():
    def ao_abrir(ws):
        with WS_LOCK:
            WS_STATUS["conectado"] = True
            WS_STATUS["mensagem"] = "Conectado"

        ws.send(json.dumps({
            "method": "subscribe",
            "params": {
                "channel": "trade",
                "symbol": list(ATIVOS.keys()),
                "snapshot": True
            }
        }))

    def ao_fechar(ws, codigo, motivo):
        with WS_LOCK:
            WS_STATUS["conectado"] = False
            WS_STATUS["mensagem"] = "Conexão encerrada"

    def ao_erro(ws, erro):
        with WS_LOCK:
            WS_STATUS["conectado"] = False
            WS_STATUS["mensagem"] = str(erro)[:120]

    while True:
        try:
            app = websocket.WebSocketApp(
                WS_URL,
                on_open=ao_abrir,
                on_message=receber_mensagem,
                on_close=ao_fechar,
                on_error=ao_erro
            )

            app.run_forever(
                ping_interval=20,
                ping_timeout=10
            )

        except Exception as erro:
            with WS_LOCK:
                WS_STATUS["conectado"] = False
                WS_STATUS["mensagem"] = str(erro)[:120]

        time.sleep(3)


def iniciar_websocket():
    global WS_THREAD_STARTED

    if not WS_THREAD_STARTED:
        thread = threading.Thread(
            target=abrir_websocket,
            daemon=True
        )
        thread.start()
        WS_THREAD_STARTED = True


def obter_tick(simbolo):
    with WS_LOCK:
        tick = WS_CACHE.get(simbolo)
        conectado = WS_STATUS["conectado"]
        mensagem = WS_STATUS["mensagem"]

    return tick, conectado, mensagem


iniciar_websocket()

# =========================================================
# DATA E HORA
# =========================================================

def agora_utc():
    return datetime.now(timezone.utc)


def horario_br(data):
    if data is None:
        return "--:--:--"

    return data.astimezone(FUSO).strftime("%H:%M:%S")


def idade_tick(tick):
    if tick is None:
        return 9999

    return max(
        0,
        (agora_utc() - tick["horario"]).total_seconds()
    )


def inicio_periodo(data, minutos):
    timestamp = pd.Timestamp(data).floor(f"{minutos}min")
    return timestamp.to_pydatetime()


# =========================================================
# HISTÓRICO KRAKEN
# =========================================================

def buscar_historico(par):
    resposta = requests.get(
        f"{BASE_URL}/OHLC",
        params={"pair": par, "interval": 1},
        timeout=12
    )

    resposta.raise_for_status()
    dados = resposta.json()

    if dados.get("error"):
        raise ValueError(str(dados["error"]))

    resultado = dados["result"]
    chave = next(k for k in resultado if k != "last")

    df = pd.DataFrame(
        resultado[chave],
        columns=[
            "time", "open", "high", "low",
            "close", "vwap", "volume", "count"
        ]
    )

    for coluna in ["open", "high", "low", "close", "volume"]:
        df[coluna] = pd.to_numeric(
            df[coluna],
            errors="coerce"
        )

    df["time"] = pd.to_datetime(
        pd.to_numeric(df["time"]),
        unit="s",
        utc=True
    )

    df = df.set_index("time")
    df = df[["open", "high", "low", "close", "volume"]]
    df = df.dropna()

    if len(df) < 60:
        raise ValueError("Histórico insuficiente")

    return df.copy()


# =========================================================
# ATUALIZAÇÃO DA VELA M1 COM O WEBSOCKET
# =========================================================

def atualizar_vela_m1(item):
    df = item["m1_df"].copy()

    tick, conectado, mensagem = obter_tick(item["par"])

    if tick is None:
        return df, None, False, "Aguardando primeiro negócio no WebSocket"

    agora = agora_utc()
    minuto_atual = pd.Timestamp(agora).floor("min")
    ultimo_minuto = df.index[-1]

    # Cria velas intermediárias se houve mudança de minuto.
    while ultimo_minuto < minuto_atual:
        ultimo_preco = float(df.iloc[-1]["close"])
        proximo = ultimo_minuto + pd.Timedelta(minutes=1)

        df.loc[proximo] = {
            "open": ultimo_preco,
            "high": ultimo_preco,
            "low": ultimo_preco,
            "close": ultimo_preco,
            "volume": 0.0
        }

        ultimo_minuto = proximo

    # Atualiza a vela em formação com o último negócio recebido.
    if ultimo_minuto == minuto_atual:
        preco = tick["preco"]

        df.loc[ultimo_minuto, "high"] = max(
            float(df.loc[ultimo_minuto, "high"]),
            preco
        )

        df.loc[ultimo_minuto, "low"] = min(
            float(df.loc[ultimo_minuto, "low"]),
            preco
        )

        df.loc[ultimo_minuto, "close"] = preco

    df = df.tail(500)

    fresco = (
        conectado
        and idade_tick(tick) <= FRESCOR_MAXIMO_SEGUNDOS
    )

    return df, tick["preco"], fresco, mensagem


# =========================================================
# TIMEFRAME E INDICADORES
# =========================================================

def preparar_timeframe(df, minutos):
    if minutos == 1:
        return df.copy()

    agrupado = df.resample(
        f"{minutos}min",
        label="left",
        closed="left"
    ).agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum"
    }).dropna()

    return agrupado


def calcular_rsi(serie, periodo=14):
    delta = serie.diff()

    ganhos = delta.clip(lower=0)
    perdas = -delta.clip(upper=0)

    media_ganhos = ganhos.ewm(
        alpha=1 / periodo,
        min_periods=periodo,
        adjust=False
    ).mean()

    media_perdas = perdas.ewm(
        alpha=1 / periodo,
        min_periods=periodo,
        adjust=False
    ).mean()

    rs = media_ganhos / media_perdas.replace(0, np.nan)

    return (
        100 - 100 / (1 + rs)
    ).fillna(50)


def identificar_vela(df):
    atual = df.iloc[-1]
    anterior = df.iloc[-2]

    abertura = float(atual["open"])
    fechamento = float(atual["close"])
    maxima = float(atual["high"])
    minima = float(atual["low"])

    corpo = abs(fechamento - abertura)
    amplitude = maxima - minima

    if amplitude <= 0:
        return "Vela indefinida", "Neutra"

    sup = maxima - max(abertura, fechamento)
    inf = min(abertura, fechamento) - minima

    corpo_rel = corpo / amplitude
    sup_rel = sup / amplitude
    inf_rel = inf / amplitude

    alta = fechamento > abertura
    baixa = fechamento < abertura

    ant_abertura = float(anterior["open"])
    ant_fechamento = float(anterior["close"])

    ant_alta = ant_fechamento > ant_abertura
    ant_baixa = ant_fechamento < ant_abertura

    if alta and ant_baixa and abertura <= ant_fechamento \
            and fechamento >= ant_abertura:
        return "Engolfo de alta", "Altista"

    if baixa and ant_alta and abertura >= ant_fechamento \
            and fechamento <= ant_abertura:
        return "Engolfo de baixa", "Baixista"

    if corpo_rel <= 0.10:
        return "Doji", "Indefinida"

    if inf_rel >= 0.55 and sup_rel <= 0.15 and corpo_rel <= 0.35:
        return "Martelo", "Possível alta"

    if sup_rel >= 0.55 and inf_rel <= 0.15 and corpo_rel <= 0.35:
        return "Estrela cadente", "Possível baixa"

    if corpo_rel >= 0.85 and alta:
        return "Marubozu de alta", "Altista"

    if corpo_rel >= 0.85 and baixa:
        return "Marubozu de baixa", "Baixista"

    if alta:
        return "Vela de alta", "Altista"

    if baixa:
        return "Vela de baixa", "Baixista"

    return "Vela neutra", "Neutra"


def analisar_dataframe(df_m1, minutos):
    df = preparar_timeframe(df_m1, minutos)

    if len(df) < 45:
        raise ValueError("Poucas velas para análise")

    df["ema20"] = df["close"].ewm(
        span=20, adjust=False
    ).mean()

    df["ema40"] = df["close"].ewm(
        span=40, adjust=False
    ).mean()

    df["rsi"] = calcular_rsi(df["close"])

    ema12 = df["close"].ewm(
        span=12, adjust=False
    ).mean()

    ema26 = df["close"].ewm(
        span=26, adjust=False
    ).mean()

    df["macd"] = ema12 - ema26

    df["macd_signal"] = df["macd"].ewm(
        span=9, adjust=False
    ).mean()

    atual = df.iloc[-1]
    anterior = df.iloc[-2]

    compra = 0
    venda = 0

    if atual["ema20"] > atual["ema40"]:
        compra += 2
    elif atual["ema20"] < atual["ema40"]:
        venda += 2

    if atual["macd"] > atual["macd_signal"]:
        compra += 1
    elif atual["macd"] < atual["macd_signal"]:
        venda += 1

    if 50 <= atual["rsi"] <= 68:
        compra += 1
    elif 32 <= atual["rsi"] < 50:
        venda += 1

    if atual["close"] > anterior["close"]:
        compra += 1
    elif atual["close"] < anterior["close"]:
        venda += 1

    padrao, direcao_vela = identificar_vela(df)

    if padrao in ["Engolfo de alta", "Marubozu de alta"]:
        compra += 1

    if padrao in ["Engolfo de baixa", "Marubozu de baixa"]:
        venda += 1

    if compra > venda and compra >= 3:
        sinal = "COMPRA"
        forca = compra
    elif venda > compra and venda >= 3:
        sinal = "VENDA"
        forca = venda
    else:
        sinal = "AGUARDAR"
        forca = max(compra, venda)

    return {
        "sinal": sinal,
        "forca": int(forca),
        "compra": int(compra),
        "venda": int(venda),
        "rsi": round(float(atual["rsi"]), 2),
        "padrao": padrao,
        "direcao_vela": direcao_vela,
        "hora_vela": df.index[-1].to_pydatetime(),
        "preco": float(atual["close"])
    }


# =========================================================
# SCANNER
# =========================================================

st.subheader("1. Scanner de oportunidades")

periodo = st.radio(
    "Período de análise",
    ["M1", "M5", "M15"],
    horizontal=True
)

minutos = PERIODOS[periodo]

if st.button("🔎 ANALISAR MERCADO E SELECIONAR TOP 3", type="primary"):
    resultados = []
    erros = []

    barra = st.progress(0)
    mensagem = st.empty()

    for i, (nome, par) in enumerate(ATIVOS.items()):
        mensagem.write(f"Analisando {nome}...")

        try:
            df = buscar_historico(par)
            analise = analisar_dataframe(df, minutos)

            resultados.append({
                **analise,
                "ativo": nome,
                "par": par,
                "m1_df": df
            })

        except Exception as erro:
            erros.append(f"{nome}: {erro}")

        barra.progress((i + 1) / len(ATIVOS))
        time.sleep(0.2)

    barra.empty()
    mensagem.empty()

    resultados.sort(
        key=lambda x: (
            x["forca"],
            abs(x["compra"] - x["venda"])
        ),
        reverse=True
    )

    melhores = resultados[:3]

    st.session_state.monitor = []

    for item in melhores:
        st.session_state.monitor.append({
            "ativo": item["ativo"],
            "par": item["par"],
            "periodo": periodo,
            "minutos": minutos,
            "m1_df": item["m1_df"],
            "status": "AGUARDAR",
            "direcao": "AGUARDAR",
            "pre_sinal": "AGUARDAR",
            "forca": item["forca"],
            "rsi": item["rsi"],
            "padrao": item["padrao"],
            "direcao_vela": item["direcao_vela"],
            "preco": item["preco"],
            "bucket": None,
            "entrada_programada": None,
            "preco_entrada": None,
            "entrada": None,
            "vencimento": None,
            "resultado": None,
            "preco_final": None,
            "mensagem": "Aguardando leitura em tempo real"
        })

    if erros:
        with st.expander("Avisos do scanner"):
            for erro in erros:
                st.write(erro)

    st.success(
        f"{len(melhores)} ativos selecionados. "
        "Acompanhamento iniciado."
    )

    st.rerun()


# =========================================================
# MOTOR DE SINAIS ANTECIPADOS
# =========================================================

def atualizar_monitor(item):
    agora = agora_utc()
    minutos = item["minutos"]

    df, preco, fresco, ws_msg = atualizar_vela_m1(item)

    if preco is not None:
        item["preco"] = preco

    analise = analisar_dataframe(df, minutos)

    item["m1_df"] = df
    item["forca"] = analise["forca"]
    item["rsi"] = analise["rsi"]
    item["padrao"] = analise["padrao"]
    item["direcao_vela"] = analise["direcao_vela"]

    inicio = inicio_periodo(agora, minutos)
    abertura_seguinte = inicio + timedelta(minutes=minutos)
    restante = (abertura_seguinte - agora).total_seconds()

    # Uma nova vela começa um novo ciclo de sinal.
    if item["bucket"] != inicio:
        item["bucket"] = inicio
        item["status"] = "AGUARDAR"
        item["direcao"] = "AGUARDAR"
        item["pre_sinal"] = "AGUARDAR"
        item["entrada_programada"] = abertura_seguinte
        item["mensagem"] = "Analisando a vela em formação"

    # Se já existe operação simulada, acompanha até o vencimento.
    if item["status"] == "EM OPERAÇÃO":
        if agora >= item["vencimento"]:
            entrada = item["preco_entrada"]
            saida = item["preco"]

            if entrada and entrada > 0:
                if item["direcao"] == "COMPRA":
                    variacao = (saida - entrada) / entrada * 100
                else:
                    variacao = (entrada - saida) / entrada * 100

                item["resultado"] = (
                    "WIN" if variacao > 0
                    else "LOSS" if variacao < 0
                    else "EMPATE"
                )

                item["variacao"] = round(variacao, 5)
                item["preco_final"] = saida

                st.session_state.historico.append({
                    "ativo": item["ativo"],
                    "periodo": item["periodo"],
                    "direcao": item["direcao"],
                    "entrada": entrada,
                    "saida": saida,
                    "variacao": round(variacao, 5),
                    "resultado": item["resultado"],
                    "horario": horario_br(agora)
                })

            item["status"] = "FINALIZADO"
            item["mensagem"] = "Acompanhamento teórico finalizado."

        return

    if item["status"] == "FINALIZADO":
        return

    # Nunca confirma usando cotação antiga.
    if not fresco:
        item["mensagem"] = (
            "COTAÇÃO DESATUALIZADA — aguardando dados em tempo real. "
            + ws_msg
        )

        if restante <= 2:
            item["status"] = "CANCELADO"
            item["direcao"] = "AGUARDAR"
            item["mensagem"] = (
                "ENTRADA CANCELADA: não houve dados atualizados "
                "com antecedência suficiente."
            )

        return

    sinal = analise["sinal"]

    # Pré-sinal durante a formação da vela.
    if restante > ANTECEDENCIA_CONFIRMACAO:
        item["pre_sinal"] = sinal

        if sinal in ["COMPRA", "VENDA"]:
            item["status"] = "PRÉ-SINAL"
            item["direcao"] = sinal
            item["mensagem"] = (
                f"Possível {sinal}. Aguardando validação final."
            )
        else:
            item["status"] = "AGUARDAR"
            item["direcao"] = "AGUARDAR"
            item["mensagem"] = "Sem pré-sinal válido neste momento."

        return

    # Janela final: precisa confirmar com pelo menos 2 segundos.
    if 2.0 <= restante <= ANTECEDENCIA_CONFIRMACAO:
        if sinal in ["COMPRA", "VENDA"]:
            item["status"] = "CONFIRMADO"
            item["direcao"] = sinal
            item["entrada_programada"] = abertura_seguinte
            item["mensagem"] = (
                f"{sinal} CONFIRMADA. "
                "Prepare a entrada para a abertura indicada."
            )
        else:
            item["status"] = "CANCELADO"
            item["direcao"] = "AGUARDAR"
            item["mensagem"] = (
                "Pré-sinal perdeu força na validação final. "
                "Entrada cancelada."
            )

        return

    # Se a janela de confirmação foi perdida, não entra atrasado.
    if restante < 2.0:
        if item["status"] != "CONFIRMADO":
            item["status"] = "CANCELADO"
            item["direcao"] = "AGUARDAR"
            item["mensagem"] = (
                "ENTRADA CANCELADA: não foi possível confirmar "
                "com 2 segundos de antecedência."
            )
            return

    # Entrada simulada na abertura programada.
    if item["status"] == "CONFIRMADO" and agora >= abertura_seguinte:
        item["status"] = "EM OPERAÇÃO"
        item["entrada"] = abertura_seguinte
        item["preco_entrada"] = item["preco"]
        item["vencimento"] = (
            abertura_seguinte + timedelta(minutes=minutos)
        )
        item["mensagem"] = (
            "Janela de entrada iniciada. "
            "Preço de referência teórico registrado."
        )


# =========================================================
# MONITOR VISUAL
# =========================================================

st.divider()
st.subheader("2. Monitoramento dos três ativos")

tick_exemplo, conectado, ws_mensagem = obter_tick("BTC/USD")

if conectado:
    st.success("WebSocket conectado")
else:
    st.warning(f"WebSocket: {ws_mensagem}")

st.caption(
    "O monitor atualiza a tela a cada segundo. "
    "A confirmação depende da chegada de negócios recentes."
)


@st.fragment(run_every="1s")
def monitor_automatico():
    if not st.session_state.get("monitor"):
        st.info("Faça uma análise do mercado para iniciar.")
        return

    for item in st.session_state.monitor:
        try:
            atualizar_monitor(item)
        except Exception as erro:
            item["mensagem"] = f"Erro de análise: {str(erro)[:150]}"

    for item in st.session_state.monitor:
        with st.container(border=True):

            topo = st.columns([2, 1])
            topo[0].markdown(f"### {item['ativo']}")
            topo[1].markdown(f"**{item['periodo']}**")

            status = item["status"]

            if status == "PRÉ-SINAL":
                st.warning(f"👀 PRÉ-SINAL: {item['direcao']}")

            elif status == "CONFIRMADO":
                st.success(f"✅ CONFIRMADO: {item['direcao']}")

            elif status == "EM OPERAÇÃO":
                st.success(f"🟢 EM ACOMPANHAMENTO: {item['direcao']}")

            elif status == "FINALIZADO":
                resultado = item.get("resultado")
                if resultado == "WIN":
                    st.success("WIN — resultado teórico")
                elif resultado == "LOSS":
                    st.error("LOSS — resultado teórico")
                else:
                    st.info(f"Resultado: {resultado}")

            elif status == "CANCELADO":
                st.error("ENTRADA CANCELADA")

            else:
                st.info("AGUARDAR")

            c1, c2 = st.columns(2)
            c1.metric("Preço de referência", f"{item['preco']:.8f}")
            c2.metric("Força", item["forca"])

            c3, c4 = st.columns(2)
            c3.markdown(f"**RSI:** {item['rsi']}")
            c4.markdown(f"**Vela:** {item['direcao_vela']}")

            st.markdown(f"**Padrão:** {item['padrao']}")

            if item["entrada_programada"]:
                alvo = item["entrada_programada"]
                restante = max(
                    0,
                    int((alvo - agora_utc()).total_seconds())
                )

                st.markdown(
                    f"**Horário previsto:** {horario_br(alvo)} Brasília"
                )

                if status in ["PRÉ-SINAL", "CONFIRMADO"]:
                    st.info(
                        f"⏱️ Abertura em {restante} segundo(s)"
                    )

            if status == "EM OPERAÇÃO":
                st.markdown(
                    f"**Entrada de referência:** "
                    f"{horario_br(item['entrada'])}"
                )
                st.markdown(
                    f"**Vencimento:** "
                    f"{horario_br(item['vencimento'])}"
                )

            if status == "FINALIZADO":
                if item.get("variacao") is not None:
                    st.markdown(
                        f"**Variação teórica:** "
                        f"{item['variacao']:.5f}%"
                    )

            st.caption(item["mensagem"])


monitor_automatico()


# =========================================================
# HISTÓRICO
# =========================================================

st.divider()
st.subheader("3. Histórico")

historico = st.session_state.get("historico", [])

if historico:
    total = len(historico)
    wins = sum(x["resultado"] == "WIN" for x in historico)
    losses = sum(x["resultado"] == "LOSS" for x in historico)
    empates = sum(x["resultado"] == "EMPATE" for x in historico)

    st.markdown(
        f"**Total:** {total} · **WIN:** {wins} · "
        f"**LOSS:** {losses} · **EMPATE:** {empates}"
    )

    taxa = wins / total * 100
    st.metric("Taxa de WIN teórica", f"{taxa:.1f}%")

    for item in reversed(historico):
        with st.container(border=True):
            st.markdown(
                f"**{item['ativo']} · {item['periodo']} · "
                f"{item['direcao']} · {item['resultado']}**"
            )
            st.caption(
                f"Entrada: {item['entrada']:.8f} · "
                f"Saída: {item['saida']:.8f}"
            )
            st.caption(
                f"Variação: {item['variacao']:.5f}% · "
                f"{item['horario']}"
            )
else:
    st.info("Nenhuma operação teórica finalizada nesta sessão.")


# =========================================================
# AVISOS
# =========================================================

st.divider()

st.warning(
    "Este aplicativo utiliza dados da Kraken, mercado de criptomoedas. "
    "Não fornece cotações OTC da sua corretora."
)

st.caption(
    "O pré-sinal é uma indicação provisória calculada com a vela em formação. "
    "O candle pode mudar de direção antes da abertura."
)

st.caption(
    "A confirmação só é exibida quando há cotação recente e a leitura "
    "ocorre dentro da janela de 2 a 2,5 segundos antes da abertura. "
    "Atrasos de rede ou do navegador podem fazer a janela ser perdida."
)

st.caption(
    "O preço de entrada e os resultados são referências teóricas. "
    "Não representam execução real, payout, spread ou slippage."
)

st.caption(
    "O aplicativo não envia ordens à corretora. "
    "Os resultados ficam apenas na sessão atual."
)
