
import streamlit as st
import pandas as pd
import requests

st.set_page_config(
    page_title="KE AI TRADING",
    page_icon="📈",
    layout="wide"
)

st.title("📈 KE AI TRADING")
st.caption("Análise técnica inteligente | Dados da Kraken")

ativos = {
    "Bitcoin (BTC)": "XBTUSD",
    "Ethereum (ETH)": "ETHUSD"
}

periodos = {
    "15 minutos (M15)": 15,
    "1 hora (H1)": 60
}

ativo_nome = st.selectbox("Escolha o ativo", list(ativos.keys()))
periodo_nome = st.selectbox("Período de análise", list(periodos.keys()))

def calcular_indicadores(df):
    df["ema20"] = df["close"].ewm(
        span=20, adjust=False
    ).mean()

    df["ema50"] = df["close"].ewm(
        span=50, adjust=False
    ).mean()

    # RSI de 14 períodos
    delta = df["close"].diff()
    ganhos = delta.clip(lower=0)
    perdas = -delta.clip(upper=0)

    media_ganhos = ganhos.ewm(
        alpha=1/14, adjust=False, min_periods=14
    ).mean()

    media_perdas = perdas.ewm(
        alpha=1/14, adjust=False, min_periods=14
    ).mean()

    rs = media_ganhos / media_perdas.replace(0, float("nan"))
    df["rsi"] = 100 - (100 / (1 + rs))
    df.loc[media_perdas == 0, "rsi"] = 100
    df.loc[(media_ganhos == 0) & (media_perdas == 0), "rsi"] = 50

    # MACD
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

    df["macd_hist"] = df["macd"] - df["macd_signal"]

    return df


def gerar_sinal(candle):
    alta = (
        candle["ema20"] > candle["ema50"]
        and candle["rsi"] > 50
        and candle["rsi"] < 70
        and candle["macd"] > candle["macd_signal"]
        and candle["macd_hist"] > 0
    )

    baixa = (
        candle["ema20"] < candle["ema50"]
        and candle["rsi"] < 50
        and candle["rsi"] > 30
        and candle["macd"] < candle["macd_signal"]
        and candle["macd_hist"] < 0
    )

    if alta:
        return "COMPRA"

    if baixa:
        return "VENDA"

    return "AGUARDAR"


if st.button("ANALISAR MERCADO", type="primary"):

    url = "https://api.kraken.com/0/public/OHLC"

    parametros = {
        "pair": ativos[ativo_nome],
        "interval": periodos[periodo_nome]
    }

    try:
        resposta = requests.get(
            url, params=parametros, timeout=20
        )
        resposta.raise_for_status()

        dados = resposta.json()

        if dados.get("error"):
            raise Exception(", ".join(dados["error"]))

        resultado = dados["result"]
        chave = next(k for k in resultado if k != "last")

        df = pd.DataFrame(
            resultado[chave],
            columns=[
                "timestamp", "open", "high", "low",
                "close", "vwap", "volume", "trades"
            ]
        )

        for coluna in [
            "open", "high", "low", "close", "volume"
        ]:
            df[coluna] = pd.to_numeric(df[coluna])

        df["data"] = pd.to_datetime(
            df["timestamp"], unit="s", utc=True
        )

        df = calcular_indicadores(df)

        # Ignora a vela que ainda está em formação
        candle = df.iloc[-2]

        if pd.isna(candle["rsi"]):
            raise Exception("Dados insuficientes para os indicadores.")

        sinal = gerar_sinal(candle)

        st.subheader(f"Análise: {ativo_nome}")

        st.metric(
            "Último fechamento confirmado",
            f'{candle["close"]:,.2f} USD'
        )

        col1, col2, col3 = st.columns(3)

        col1.metric("EMA 20", f'{candle["ema20"]:,.2f}')
        col2.metric("EMA 50", f'{candle["ema50"]:,.2f}')
        col3.metric("RSI 14", f'{candle["rsi"]:.2f}')

        st.subheader("MACD")

        col4, col5 = st.columns(2)

        col4.metric("MACD", f'{candle["macd"]:.4f}')
        col5.metric("Linha de sinal", f'{candle["macd_signal"]:.4f}')

        st.divider()
        st.subheader("SINAL DO KE AI TRADING")

        if sinal == "COMPRA":
            st.success("🟢 COMPRA")

        elif sinal == "VENDA":
            st.error("🔴 VENDA")

        else:
            st.warning("🟡 AGUARDAR")

        st.caption(
            "Sinal baseado na combinação de EMA 20/50, RSI e MACD."
        )

        st.subheader("Gráfico de preço")

        grafico = df.tail(100).set_index("data")[
            ["close", "ema20", "ema50"]
        ]

        st.line_chart(grafico)

        st.subheader("Gráfico MACD")

        grafico_macd = df.tail(100).set_index("data")[
            ["macd", "macd_signal"]
        ]

        st.line_chart(grafico_macd)

        st.caption(
            "Dados de candles fechados. Indicadores técnicos "
            "não garantem resultados futuros."
        )

    except Exception as erro:
        st.error(f"Erro na análise: {erro}")

st.warning(
    "Sistema experimental. Não executa operações financeiras."
)
