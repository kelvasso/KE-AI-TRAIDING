
import streamlit as st
import pandas as pd
import requests

st.set_page_config(
    page_title="KE AI Trading",
    page_icon="📈",
    layout="wide"
)

st.title("📈 KE AI TRADING")
st.caption("Inteligência de mercado | BTC e ETH")

ativo = st.selectbox(
    "Escolha o ativo",
    ["BTCUSDT", "ETHUSDT"]
)

periodo = st.selectbox(
    "Período de análise",
    ["15m", "1h"]
)

if st.button("ANALISAR MERCADO"):
    url = "https://api.binance.com/api/v3/klines"

    parametros = {
        "symbol": ativo,
        "interval": periodo,
        "limit": 100
    }

    try:
        resposta = requests.get(
            url,
            params=parametros,
            timeout=15
        )
        resposta.raise_for_status()

        dados = resposta.json()
        df = pd.DataFrame(dados)

        df["close"] = pd.to_numeric(df[4])
        df["ema20"] = df["close"].ewm(
            span=20, adjust=False
        ).mean()
        df["ema50"] = df["close"].ewm(
            span=50, adjust=False
        ).mean()

        ultimo = df.iloc[-2]

        st.metric(
            "Último fechamento",
            f'{ultimo["close"]:,.2f}'
        )

        if ultimo["ema20"] > ultimo["ema50"]:
            st.success("TENDÊNCIA DE ALTA")
        elif ultimo["ema20"] < ultimo["ema50"]:
            st.error("TENDÊNCIA DE BAIXA")
        else:
            st.info("TENDÊNCIA INDEFINIDA")

        st.line_chart(
            df.set_index(0)[["close", "ema20", "ema50"]]
        )

    except Exception as erro:
        st.error(f"Erro na análise: {erro}")

st.warning(
    "Sistema experimental. Não executa operações financeiras."
)
