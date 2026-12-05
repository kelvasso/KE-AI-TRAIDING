
import streamlit as st
import pandas as pd
import requests

st.set_page_config(
    page_title="KE AI TRADING",
    page_icon="📈",
    layout="wide"
)

st.title("📈 KE AI TRADING")
st.caption("Análise técnica de criptomoedas | Fonte: Kraken")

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

if st.button("ANALISAR MERCADO", type="primary"):

    url = "https://api.kraken.com/0/public/OHLC"

    parametros = {
        "pair": ativos[ativo_nome],
        "interval": periodos[periodo_nome]
    }

    try:
        resposta = requests.get(
            url,
            params=parametros,
            timeout=20
        )

        resposta.raise_for_status()
        dados = resposta.json()

        if dados.get("error"):
            raise Exception(", ".join(dados["error"]))

        resultado = dados["result"]
        chave = next(k for k in resultado if k != "last")
        velas = resultado[chave]

        if len(velas) < 51:
            raise Exception("Dados insuficientes para análise.")

        df = pd.DataFrame(
            velas,
            columns=[
                "timestamp", "open", "high", "low",
                "close", "vwap", "volume", "trades"
            ]
        )

        for coluna in ["open", "high", "low", "close",
                       "vwap", "volume"]:
            df[coluna] = pd.to_numeric(df[coluna])

        df["data"] = pd.to_datetime(
            df["timestamp"], unit="s", utc=True
        )

        df["ema20"] = df["close"].ewm(
            span=20, adjust=False
        ).mean()

        df["ema50"] = df["close"].ewm(
            span=50, adjust=False
        ).mean()

        # A última vela pode ainda estar em formação.
        # Usamos a anterior para evitar sinal baseado nela.
        ultimo = df.iloc[-2]

        st.subheader(f"Resultado: {ativo_nome}")

        st.metric(
            "Último fechamento confirmado",
            f'{ultimo["close"]:,.2f} USD'
        )

        st.metric(
            "EMA 20",
            f'{ultimo["ema20"]:,.2f}'
        )

        st.metric(
            "EMA 50",
            f'{ultimo["ema50"]:,.2f}'
        )

        if ultimo["ema20"] > ultimo["ema50"]:
            st.success("TENDÊNCIA DE ALTA")
            st.write(
                "A EMA 20 está acima da EMA 50. "
                "O cenário indica predominância compradora."
            )

        elif ultimo["ema20"] < ultimo["ema50"]:
            st.error("TENDÊNCIA DE BAIXA")
            st.write(
                "A EMA 20 está abaixo da EMA 50. "
                "O cenário indica predominância vendedora."
            )

        else:
            st.info("TENDÊNCIA INDEFINIDA")

        grafico = df.tail(100).set_index("data")[
            ["close", "ema20", "ema50"]
        ]

        st.subheader("Gráfico de preços e médias")
        st.line_chart(grafico)

        st.caption(
            "Análise baseada em candles fechados. "
            "Não representa garantia de resultado."
        )

    except Exception as erro:
        st.error(f"Erro na análise: {erro}")

st.warning(
    "Sistema experimental. Não executa operações financeiras."
)
