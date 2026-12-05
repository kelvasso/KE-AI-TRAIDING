
import streamlit as st
import pandas as pd
import numpy as np
import requests
import time
from datetime import datetime, timezone

try:
    from streamlit_autorefresh import st_autorefresh
except ImportError:
    st.error("Falta instalar streamlit-autorefresh no requirements.txt.")
    st.stop()

st.set_page_config(
    page_title="KE AI TRADING 5.0",
    page_icon="📊",
    layout="wide"
)

# =========================
# CONFIGURAÇÕES
# =========================

API = "https://api.kraken.com/0/public"
ATIVOS = {
    "BTC/USD": "XBTUSD",
    "ETH/USD": "ETHUSD",
    "SOL/USD": "SOLUSD",
    "XRP/USD": "XRPUSD",
    "ADA/USD": "ADAUSD",
    "DOGE/USD": "DOGEUSD",
    "LTC/USD": "LTCUSD",
    "LINK/USD": "LINKUSD"
}

TEMPOS = {
    "M1": 60,
    "M5": 300,
    "M15": 900
}

st_autorefresh(interval=1000, key="relogio")

# =========================
# DADOS DA KRAKEN
# =========================

@st.cache_data(ttl=20)
def buscar_candles(par):
    try:
        resposta = requests.get(
            f"{API}/OHLC",
            params={"pair": par, "interval": 1},
            timeout=12
        )
        resposta.raise_for_status()
        dados = resposta.json()

        if dados.get("error"):
            return None

        chave = [k for k in dados["result"].keys() if k != "last"][0]
        linhas = dados["result"][chave]

        df = pd.DataFrame(
            linhas,
            columns=[
                "time", "open", "high", "low",
                "close", "vwap", "volume", "count"
            ]
        )

        for coluna in ["open", "high", "low", "close", "volume"]:
            df[coluna] = pd.to_numeric(df[coluna])

        df["time"] = pd.to_datetime(df["time"], unit="s", utc=True)
        df = df.set_index("time").sort_index()

        # Remove a vela M1 ainda em formação
        if len(df) > 1:
            df = df.iloc[:-1]

        return df

    except Exception:
        return None


@st.cache_data(ttl=5)
def buscar_preco(par):
    try:
        resposta = requests.get(
            f"{API}/Ticker",
            params={"pair": par},
            timeout=8
        )
        resposta.raise_for_status()
        dados = resposta.json()

        if dados.get("error"):
            return None

        chave = list(dados["result"].keys())[0]
        return float(dados["result"][chave]["c"][0])

    except Exception:
        return None


# =========================
# INDICADORES
# =========================

def indicadores(df):
    d = df.copy()

    d["ema20"] = d["close"].ewm(span=20, adjust=False).mean()
    d["ema50"] = d["close"].ewm(span=50, adjust=False).mean()

    delta = d["close"].diff()
    ganho = delta.clip(lower=0)
    perda = -delta.clip(upper=0)

    media_ganho = ganho.ewm(
        alpha=1/14, adjust=False, min_periods=14
    ).mean()

    media_perda = perda.ewm(
        alpha=1/14, adjust=False, min_periods=14
    ).mean()

    rs = media_ganho / media_perda.replace(0, np.nan)
    d["rsi"] = 100 - (100 / (1 + rs))
    d["rsi"] = d["rsi"].fillna(50)

    ema12 = d["close"].ewm(span=12, adjust=False).mean()
    ema26 = d["close"].ewm(span=26, adjust=False).mean()

    d["macd"] = ema12 - ema26
    d["macd_signal"] = d["macd"].ewm(
        span=9, adjust=False
    ).mean()

    anterior = d["close"].shift(1)

    tr = pd.concat([
        d["high"] - d["low"],
        (d["high"] - anterior).abs(),
        (d["low"] - anterior).abs()
    ], axis=1).max(axis=1)

    d["atr"] = tr.rolling(14).mean()

    volume_medio = d["volume"].rolling(20).mean()
    d["volume_ratio"] = (
        d["volume"] / volume_medio.replace(0, np.nan)
    )

    return d.dropna()


# =========================
# PADRÕES DE CANDLE
# =========================

def padrao_candle(d):
    if len(d) < 3:
        return "Nenhum"

    a = d.iloc[-1]
    b = d.iloc[-2]

    corpo = abs(a["close"] - a["open"])
    amplitude = max(a["high"] - a["low"], 0.00000001)

    pavio_superior = a["high"] - max(a["open"], a["close"])
    pavio_inferior = min(a["open"], a["close"]) - a["low"]

    doji = corpo / amplitude < 0.10

    engolfo_alta = (
        b["close"] < b["open"]
        and a["close"] > a["open"]
        and a["open"] <= b["close"]
        and a["close"] >= b["open"]
    )

    engolfo_baixa = (
        b["close"] > b["open"]
        and a["close"] < a["open"]
        and a["open"] >= b["close"]
        and a["close"] <= b["open"]
    )

    martelo = (
        pavio_inferior >= corpo * 2
        and pavio_superior <= corpo
        and a["close"] > a["open"]
    )

    estrela_cadente = (
        pavio_superior >= corpo * 2
        and pavio_inferior <= corpo
        and a["close"] < a["open"]
    )

    if engolfo_alta:
        return "Engolfo de alta"
    if engolfo_baixa:
        return "Engolfo de baixa"
    if martelo:
        return "Martelo"
    if estrela_cadente:
        return "Estrela cadente"
    if doji:
        return "Doji"

    return "Nenhum"


# =========================
# ANÁLISE TÉCNICA
# =========================

def analisar(df):
    if df is None or len(df) < 60:
        return None

    d = indicadores(df)

    if len(d) < 3:
        return None

    a = d.iloc[-1]
    padrao = padrao_candle(d)

    compra = 0
    venda = 0

    if a["ema20"] > a["ema50"]:
        compra += 20
    elif a["ema20"] < a["ema50"]:
        venda += 20

    if a["close"] > a["ema20"]:
        compra += 10
    elif a["close"] < a["ema20"]:
        venda += 10

    if 50 <= a["rsi"] <= 68:
        compra += 15
    elif 32 <= a["rsi"] <= 50:
        venda += 15

    if a["macd"] > a["macd_signal"]:
        compra += 15
    elif a["macd"] < a["macd_signal"]:
        venda += 15

    if a["volume_ratio"] >= 0.8:
        if compra > venda:
            compra += 10
        elif venda > compra:
            venda += 10

    if padrao in ["Engolfo de alta", "Martelo"]:
        compra += 15

    if padrao in ["Engolfo de baixa", "Estrela cadente"]:
        venda += 15

    if compra > venda:
        direcao = "COMPRA"
        score = compra
    elif venda > compra:
        direcao = "VENDA"
        score = venda
    else:
        direcao = "AGUARDAR"
        score = max(compra, venda)

    return {
        "direcao": direcao,
        "score": int(score),
        "rsi": round(float(a["rsi"]), 1),
        "macd": float(a["macd"]),
        "atr": float(a["atr"]),
        "volume": round(float(a["volume_ratio"]), 2),
        "padrao": padrao,
        "close": float(a["close"]),
        "ema20": float(a["ema20"]),
        "ema50": float(a["ema50"])
    }


# =========================
# CONVERSÃO DE TEMPOS
# =========================

def converter_tempo(df, tempo):
    if tempo == "M1":
        return df

    minutos = 5 if tempo == "M5" else 15

    convertido = df.resample(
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

    # Descarta o último intervalo, que pode estar incompleto
    if len(convertido) > 1:
        convertido = convertido.iloc[:-1]

    return convertido


def segundos_ate_fechamento(tempo):
    agora = time.time()
    periodo = TEMPOS[tempo]
    restante = periodo - (int(agora) % periodo)
    return restante


def formatar_tempo(segundos):
    minutos, segundos = divmod(max(0, int(segundos)), 60)
    return f"{minutos:02d}:{segundos:02d}"


# =========================
# TÍTULO
# =========================

st.title("📊 KE AI TRADING 5.0")
st.caption(
    "Scanner técnico de criptomoedas | M1, M5 e M15 | "
    "Monitoramento simulado"
)

agora = datetime.now(timezone.utc)
st.caption(f"Atualização da tela: {agora.strftime('%H:%M:%S')} UTC")

# =========================
# CONFIGURAÇÕES DO SCANNER
# =========================

col1, col2 = st.columns(2)

with col1:
    tempo_escolhido = st.selectbox(
        "Tempo gráfico principal",
        ["M1", "M5", "M15"]
    )

with col2:
    filtro_volume = st.slider(
        "Volume mínimo relativo",
        0.5, 2.0, 0.8, 0.1
    )

st.info(
    "O scanner avalia os ativos disponíveis e apresenta "
    "as três maiores pontuações técnicas."
)

# =========================
# SCANNER
# =========================

resultados = []
precos = {}

with st.spinner("Analisando os mercados..."):

    for nome, par in ATIVOS.items():

        candles = buscar_candles(par)
        preco = buscar_preco(par)
        precos[nome] = preco

        if candles is None:
            continue

        for tempo in ["M1", "M5", "M15"]:

            df_tempo = converter_tempo(candles, tempo)
            resultado = analisar(df_tempo)

            if resultado is None:
                continue

            if resultado["volume"] < filtro_volume:
                continue

            # Confirmação pelo tempo gráfico superior
            superior = None

            if tempo == "M1":
                superior = analisar(converter_tempo(candles, "M5"))
            elif tempo == "M5":
                superior = analisar(converter_tempo(candles, "M15"))

            confirmado = (
                resultado["score"] >= 70
                and resultado["direcao"] in ["COMPRA", "VENDA"]
                and superior is not None
                and superior["direcao"] == resultado["direcao"]
            )

            pre_sinal = (
                resultado["score"] >= 50
                and resultado["direcao"] in ["COMPRA", "VENDA"]
            )

            if confirmado:
                status = "ENTRADA CONFIRMADA"
            elif pre_sinal:
                status = "PRÉ-SINAL"
            else:
                status = "AGUARDAR"

            resultados.append({
                "Ativo": nome,
                "Tempo": tempo,
                "Direção": resultado["direcao"],
                "Pontuação": resultado["score"],
                "Status": status,
                "RSI": resultado["rsi"],
                "Volume": resultado["volume"],
                "Candle": resultado["padrao"],
                "Preço": preco
            })


# =========================
# TOP 3
# =========================

st.subheader("🏆 TOP 3 OPORTUNIDADES")

if resultados:

    tabela = pd.DataFrame(resultados)

    prioridade = {
        "ENTRADA CONFIRMADA": 2,
        "PRÉ-SINAL": 1,
        "AGUARDAR": 0
    }

    tabela["prioridade"] = tabela["Status"].map(prioridade)

    tabela = tabela.sort_values(
        ["prioridade", "Pontuação"],
        ascending=False
    )

    top3 = tabela.head(3).drop(columns=["prioridade"])

    st.dataframe(
        top3,
        use_container_width=True,
        hide_index=True
    )

else:
    st.warning(
        "Ainda não foi possível encontrar oportunidades. "
        "Verifique a conexão ou aguarde a próxima atualização."
    )


# =========================
# CONTADORES
# =========================

st.subheader("⏱️ CONTADOR DAS VELAS")

c1, c2, c3 = st.columns(3)

for coluna, tempo in zip([c1, c2, c3], ["M1", "M5", "M15"]):
    with coluna:
        st.metric(
            tempo,
            formatar_tempo(segundos_ate_fechamento(tempo)),
            "para fechar a vela"
        )


# =========================
# DETALHES DO ATIVO
# =========================

st.subheader("🔎 Análise detalhada")

ativo_detalhe = st.selectbox(
    "Escolha um ativo",
    list(ATIVOS.keys())
)

tempo_detalhe = st.selectbox(
    "Escolha o tempo gráfico",
    ["M1", "M5", "M15"],
    key="tempo_detalhe"
)

candles_detalhe = buscar_candles(ATIVOS[ativo_detalhe])

if candles_detalhe is not None:

    df_detalhe = converter_tempo(
        candles_detalhe,
        tempo_detalhe
    )

    detalhe = analisar(df_detalhe)

    if detalhe:

        st.write(f"**Direção:** {detalhe['direcao']}")
        st.write(f"**Pontuação técnica:** {detalhe['score']}/100")
        st.write(f"**RSI:** {detalhe['rsi']}")
        st.write(f"**Padrão de candle:** {detalhe['padrao']}")
        st.write(f"**Volume relativo:** {detalhe['volume']}")

        st.line_chart(
            df_detalhe[["close", "ema20", "ema50"]].tail(100)
        )

    else:
        st.warning("Dados insuficientes para esta análise.")


# =========================
# REGISTRO DE OPERAÇÃO SIMULADA
# =========================

st.divider()
st.subheader("🎯 MONITOR DE OPERAÇÕES")

if "operacoes" not in st.session_state:
    st.session_state.operacoes = []

st.warning(
    "Este painel registra operações simuladas. "
    "Não envia ordens para nenhuma corretora."
)

with st.form("form_operacao"):

    ativo_op = st.selectbox(
        "Ativo da operação",
        list(ATIVOS.keys()),
        key="ativo_op"
    )

    tempo_op = st.selectbox(
        "Tempo gráfico da operação",
        ["M1", "M5", "M15"],
        key="tempo_op"
    )

    direcao_op = st.radio(
        "Direção",
        ["COMPRA", "VENDA"],
        horizontal=True
    )

    vencimento = st.selectbox(
        "Vencimento simulado",
        ["1 minuto", "5 minutos", "15 minutos"]
    )

    enviar = st.form_submit_button("REGISTRAR MINHA ENTRADA")

if enviar:

    preco_entrada = buscar_preco(ATIVOS[ativo_op])

    if preco_entrada is None:
        st.error("Não foi possível obter o preço atual.")
    else:

        duracao = {
            "1 minuto": 60,
            "5 minutos": 300,
            "15 minutos": 900
        }[vencimento]

        operacao = {
            "ativo": ativo_op,
            "tempo": tempo_op,
            "direcao": direcao_op,
            "entrada": preco_entrada,
            "inicio": time.time(),
            "duracao": duracao,
            "status": "EM ANDAMENTO",
            "resultado": "PENDENTE"
        }

        st.session_state.operacoes.append(operacao)

        st.success(
            f"Entrada simulada registrada em {preco_entrada:.8f}"
        )


# =========================
# ACOMPANHAMENTO
# =========================

if st.session_state.operacoes:

    st.write("### Operações registradas")

    for indice, op in enumerate(st.session_state.operacoes):

        preco_atual = buscar_preco(ATIVOS[op["ativo"]])

        if preco_atual is None:
            st.warning(f"{op['ativo']}: aguardando cotação.")
            continue

        decorrido = time.time() - op["inicio"]
        restante = op["duracao"] - decorrido

        if op["direcao"] == "COMPRA":
            favoravel = preco_atual > op["entrada"]
        else:
            favoravel = preco_atual < op["entrada"]

        variacao = (
            (preco_atual / op["entrada"]) - 1
        ) * 100

        if op["direcao"] == "VENDA":
            variacao = -variacao

        if restante <= 0 and op["status"] == "EM ANDAMENTO":

            op["status"] = "FINALIZADA"

            if abs(variacao) <= 0.01:
                op["resultado"] = "EMPATE"
            elif favoravel:
                op["resultado"] = "WIN"
            else:
                op["resultado"] = "LOSS"

        with st.container(border=True):

            st.write(
                f"**{op['ativo']} | {op['direcao']} | {op['tempo']}**"
            )

            st.write(
                f"Entrada: {op['entrada']:.8f} | "
                f"Atual: {preco_atual:.8f}"
            )

            st.write(f"Variação favorável: {variacao:.4f}%")

            if op["status"] == "EM ANDAMENTO":

                if favoravel:
                    st.success("MOVIMENTO FAVORÁVEL")
                else:
                    st.warning("MOVIMENTO CONTRÁRIO")

                st.metric(
                    "Tempo restante",
                    formatar_tempo(restante)
                )

            else:

                if op["resultado"] == "WIN":
                    st.success("RESULTADO FINAL: WIN")
                elif op["resultado"] == "LOSS":
                    st.error("RESULTADO FINAL: LOSS")
                else:
                    st.info("RESULTADO FINAL: EMPATE")

    if st.button("Limpar histórico de operações"):
        st.session_state.operacoes = []
        st.rerun()


# =========================
# AVISOS
# =========================

st.divider()

st.caption(
    "KE AI TRADING 5.0 | Ferramenta experimental de análise técnica. "
    "Pontuação não representa probabilidade de lucro. "
    "Dados públicos da Kraken podem ter atraso e não representam cotações OTC. "
    "Operações deste painel são simuladas."
)
