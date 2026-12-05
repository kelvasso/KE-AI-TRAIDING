
import streamlit as st
import streamlit.components.v1 as components
import pandas as pd
import numpy as np
import requests
import time
from datetime import datetime, timezone

st.set_page_config(
    page_title="KE AI TRADING 5.1",
    page_icon="📊",
    layout="wide"
)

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

PERIODOS = {"M1": 1, "M5": 5, "M15": 15}
DURACOES = {"M1": 60, "M5": 300, "M15": 900}


# =========================
# DADOS
# =========================

@st.cache_data(ttl=30)
def buscar_candles(par):
    try:
        r = requests.get(
            f"{API}/OHLC",
            params={"pair": par, "interval": 1},
            timeout=12
        )
        r.raise_for_status()
        dados = r.json()

        if dados.get("error"):
            return None

        chave = next(
            k for k in dados["result"] if k != "last"
        )

        df = pd.DataFrame(
            dados["result"][chave],
            columns=[
                "time", "open", "high", "low",
                "close", "vwap", "volume", "count"
            ]
        )

        for c in ["open", "high", "low", "close", "volume"]:
            df[c] = pd.to_numeric(df[c], errors="coerce")

        df["time"] = pd.to_datetime(
            df["time"], unit="s", utc=True
        )

        df = df.set_index("time").sort_index()

        return df[[
            "open", "high", "low", "close", "volume"
        ]].dropna()

    except Exception:
        return None


def buscar_preco(par):
    try:
        r = requests.get(
            f"{API}/Ticker",
            params={"pair": par},
            timeout=8
        )
        r.raise_for_status()
        dados = r.json()

        if dados.get("error"):
            return None

        chave = next(iter(dados["result"]))
        return float(dados["result"][chave]["c"][0])

    except Exception:
        return None


def converter_tempo(df, tempo):
    if df is None or df.empty:
        return None

    minutos = PERIODOS[tempo]

    if minutos == 1:
        convertido = df.copy()
    else:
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

    # Retira a vela que ainda não fechou
    agora = pd.Timestamp.now(tz="UTC")
    inicio_atual = agora.floor(f"{minutos}min")
    convertido = convertido[convertido.index < inicio_atual]

    return convertido


# =========================
# INDICADORES
# =========================

def calcular_indicadores(df):
    d = df.copy()

    d["ema20"] = d["close"].ewm(
        span=20, adjust=False
    ).mean()

    d["ema40"] = d["close"].ewm(
        span=40, adjust=False
    ).mean()

    delta = d["close"].diff()
    ganhos = delta.clip(lower=0)
    perdas = -delta.clip(upper=0)

    media_ganho = ganhos.ewm(
        alpha=1/14, adjust=False
    ).mean()

    media_perda = perdas.ewm(
        alpha=1/14, adjust=False
    ).mean()

    rs = media_ganho / media_perda.replace(0, np.nan)
    d["rsi"] = (100 - (100 / (1 + rs))).fillna(50)

    ema12 = d["close"].ewm(
        span=12, adjust=False
    ).mean()

    ema26 = d["close"].ewm(
        span=26, adjust=False
    ).mean()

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
    d["volume_media"] = d["volume"].rolling(20).mean()

    return d


# =========================
# PADRÕES DE CANDLE
# =========================

def identificar_candle(d):
    if len(d) < 2:
        return "Nenhum"

    a = d.iloc[-1]
    b = d.iloc[-2]

    corpo = abs(a["close"] - a["open"])
    amplitude = max(a["high"] - a["low"], 1e-10)

    superior = a["high"] - max(a["open"], a["close"])
    inferior = min(a["open"], a["close"]) - a["low"]

    if corpo / amplitude < 0.10:
        return "Doji"

    if (
        b["close"] < b["open"]
        and a["close"] > a["open"]
        and a["open"] <= b["close"]
        and a["close"] >= b["open"]
    ):
        return "Engolfo de alta"

    if (
        b["close"] > b["open"]
        and a["close"] < a["open"]
        and a["open"] >= b["close"]
        and a["close"] <= b["open"]
    ):
        return "Engolfo de baixa"

    if (
        inferior >= corpo * 2
        and superior <= corpo
        and a["close"] > a["open"]
    ):
        return "Martelo"

    if (
        superior >= corpo * 2
        and inferior <= corpo
        and a["close"] < a["open"]
    ):
        return "Estrela cadente"

    return "Nenhum"


# =========================
# ANÁLISE
# =========================

def analisar_ativo(df):
    if df is None or len(df) < 42:
        return None

    d = calcular_indicadores(df)
    a = d.iloc[-1]

    if pd.isna(a["atr"]) or pd.isna(a["volume_media"]):
        return None

    compra = 0
    venda = 0

    if a["ema20"] > a["ema40"]:
        compra += 20
    elif a["ema20"] < a["ema40"]:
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

    volume_ratio = (
        a["volume"] / a["volume_media"]
        if a["volume_media"] > 0 else 0
    )

    if volume_ratio >= 0.8:
        if compra > venda:
            compra += 10
        elif venda > compra:
            venda += 10

    padrao = identificar_candle(d)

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
        "volume": round(float(volume_ratio), 2),
        "candle": padrao,
        "preco": float(a["close"]),
        "atr": float(a["atr"])
    }


# =========================
# CONTADOR INDEPENDENTE
# =========================

def mostrar_contador(tempo):
    segundos = DURACOES[tempo]
    agora = time.time()
    fechamento = (int(agora // segundos) + 1) * segundos

    html = f"""
    <div style="
        font-family:Arial,sans-serif;
        background:#151922;
        color:white;
        border-radius:12px;
        padding:14px;
        text-align:center;
    ">
      <div style="font-size:13px;color:#aab4c3;">
        CONTAGEM REGRESSIVA DA VELA {tempo}
      </div>
      <div id="contador" style="
          font-size:38px;
          font-weight:bold;
          color:#42d392;
          margin-top:5px;
      ">--:--</div>
      <div style="font-size:11px;color:#aab4c3;">
        Atualização independente da análise
      </div>
    </div>

    <script>
      const fechamento = {fechamento};
      function atualizarContador() {{
        const restante = Math.max(
          0, Math.ceil(fechamento - Date.now()/1000)
        );
        const m = Math.floor(restante / 60);
        const s = restante % 60;
        document.getElementById("contador").textContent =
          String(m).padStart(2,"0") + ":" +
          String(s).padStart(2,"0");
      }}
      atualizarContador();
      setInterval(atualizarContador, 250);
    </script>
    """

    components.html(html, height=125)


# =========================
# INTERFACE
# =========================

st.title("📊 KE AI TRADING 5.1")
st.caption(
    "Scanner de criptomoedas | Análise sob comando | "
    "M1, M5 e M15"
)

st.info(
    "Escolha um único tempo gráfico. "
    "A análise só será executada quando você clicar no botão."
)

tempo = st.radio(
    "ESCOLHA O TEMPO GRÁFICO",
    ["M1", "M5", "M15"],
    horizontal=True
)

mostrar_contador(tempo)

st.divider()

# =========================
# ANÁLISE SOB COMANDO
# =========================

if st.button(
    "🔎 ANALISAR MERCADO",
    type="primary",
    use_container_width=True
):
    st.cache_data.clear()

    resultados = []

    progresso = st.progress(0)
    status = st.empty()

    for i, (nome, par) in enumerate(ATIVOS.items()):

        status.write(f"Analisando {nome}...")

        candles = buscar_candles(par)

        if candles is not None:
            df_tempo = converter_tempo(candles, tempo)
            resultado = analisar_ativo(df_tempo)

            if resultado and resultado["direcao"] != "AGUARDAR":
                resultados.append({
                    "Ativo": nome,
                    "Tempo": tempo,
                    "Direção": resultado["direcao"],
                    "Pontuação": resultado["score"],
                    "RSI": resultado["rsi"],
                    "Volume": resultado["volume"],
                    "Padrão": resultado["candle"],
                    "Preço da última vela fechada": resultado["preco"]
                })

        progresso.progress((i + 1) / len(ATIVOS))

    status.empty()
    progresso.empty()

    resultados.sort(
        key=lambda x: x["Pontuação"],
        reverse=True
    )

    st.session_state["resultado_scanner"] = resultados[:3]
    st.session_state["tempo_analisado"] = tempo
    st.session_state["horario_analise"] = datetime.now().strftime(
        "%d/%m/%Y %H:%M:%S"
    )


# =========================
# RESULTADO TOP 3
# =========================

st.subheader("🏆 TOP 3 DO TEMPO SELECIONADO")

if "resultado_scanner" in st.session_state:

    st.caption(
        f"Período analisado: {st.session_state['tempo_analisado']} | "
        f"Análise: {st.session_state['horario_analise']}"
    )

    top3 = st.session_state["resultado_scanner"]

    if top3:
        st.dataframe(
            pd.DataFrame(top3),
            use_container_width=True,
            hide_index=True
        )
    else:
        st.warning(
            "Nenhum sinal técnico passou pelos critérios. "
            "Isso é preferível a inventar oportunidades."
        )

else:
    st.caption("Aguardando sua primeira análise.")


# =========================
# MONITOR DE OPERAÇÕES
# =========================

st.divider()
st.subheader("🎯 MONITOR DE OPERAÇÕES SIMULADAS")

if "operacoes" not in st.session_state:
    st.session_state["operacoes"] = []

st.warning(
    "O registro é simulado. Nenhuma ordem é enviada à corretora."
)

with st.form("nova_operacao"):

    ativo_op = st.selectbox(
        "Ativo",
        list(ATIVOS.keys())
    )

    tempo_op = st.selectbox(
        "Tempo gráfico",
        ["M1", "M5", "M15"]
    )

    direcao_op = st.radio(
        "Direção",
        ["COMPRA", "VENDA"],
        horizontal=True
    )

    vencimento = st.selectbox(
        "Vencimento",
        ["1 minuto", "5 minutos", "15 minutos"]
    )

    registrar = st.form_submit_button(
        "REGISTRAR ENTRADA SIMULADA"
    )

if registrar:

    preco = buscar_preco(ATIVOS[ativo_op])

    if preco is None:
        st.error("Não foi possível consultar o preço.")
    else:
        duracao = {
            "1 minuto": 60,
            "5 minutos": 300,
            "15 minutos": 900
        }[vencimento]

        st.session_state["operacoes"].append({
            "ativo": ativo_op,
            "tempo": tempo_op,
            "direcao": direcao_op,
            "entrada": preco,
            "inicio": time.time(),
            "duracao": duracao,
            "resultado": "EM ANDAMENTO"
        })

        st.success(
            f"Entrada simulada registrada: {preco:.8f}"
        )


if st.session_state["operacoes"]:

    st.write("### Operações")

    if st.button("🔄 ATUALIZAR COTAÇÕES DAS OPERAÇÕES"):
        st.session_state["atualizar_operacoes"] = time.time()

    if "atualizar_operacoes" in st.session_state:

        for op in st.session_state["operacoes"]:

            preco_atual = buscar_preco(ATIVOS[op["ativo"]])

            if preco_atual is None:
                st.warning(
                    f"{op['ativo']}: cotação indisponível."
                )
                continue

            decorrido = time.time() - op["inicio"]
            restante = op["duracao"] - decorrido

            if op["direcao"] == "COMPRA":
                variacao = (
                    preco_atual / op["entrada"] - 1
                ) * 100
            else:
                variacao = (
                    op["entrada"] / preco_atual - 1
                ) * 100

            if restante <= 0 and op["resultado"] == "EM ANDAMENTO":
                if abs(variacao) <= 0.01:
                    op["resultado"] = "EMPATE"
                elif variacao > 0:
                    op["resultado"] = "WIN"
                else:
                    op["resultado"] = "LOSS"

            with st.container(border=True):

                st.write(
                    f"**{op['ativo']} | {op['direcao']} | {op['tempo']}**"
                )

                st.write(f"Entrada: {op['entrada']:.8f}")
                st.write(f"Preço consultado: {preco_atual:.8f}")
                st.write(f"Variação indicativa: {variacao:.4f}%")

                if op["resultado"] == "EM ANDAMENTO":
                    st.info(
                        "Em andamento. Tempo restante: "
                        + str(max(0, int(restante))) + " segundos"
                    )
                elif op["resultado"] == "WIN":
                    st.success("RESULTADO SIMULADO: WIN")
                elif op["resultado"] == "LOSS":
                    st.error("RESULTADO SIMULADO: LOSS")
                else:
                    st.warning("RESULTADO SIMULADO: EMPATE")

    if st.button("LIMPAR HISTÓRICO"):
        st.session_state["operacoes"] = []
        st.session_state.pop("atualizar_operacoes", None)
        st.rerun()


# =========================
# INFORMAÇÕES
# =========================

st.divider()

st.caption(
    "KE AI TRADING 5.1 | Dados públicos da Kraken. "
    "Não representa cotações OTC. "
    "A pontuação técnica não é probabilidade de lucro. "
    "As operações são simuladas e exigem atualização manual."
)
