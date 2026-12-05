
import streamlit as st
import pandas as pd
import requests

st.set_page_config(
    page_title="KE AI TRADING 3.0",
    page_icon="📈",
    layout="wide"
)

st.title("📈 KE AI TRADING 3.0")
st.caption("Análise técnica, sinais e backtest | Kraken")

ATIVOS = {
    "Bitcoin (BTC)": "XBTUSD",
    "Ethereum (ETH)": "ETHUSD"
}

PERIODOS = {
    "15 minutos (M15)": 15,
    "1 hora (H1)": 60
}

if "historico" not in st.session_state:
    st.session_state.historico = []

def buscar_dados(ativo, periodo):
    url = "https://api.kraken.com/0/public/OHLC"
    resposta = requests.get(
        url,
        params={"pair": ativo, "interval": periodo},
        timeout=20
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

    return df


def calcular_indicadores(df):
    df = df.copy()

    df["ema20"] = df["close"].ewm(
        span=20, adjust=False
    ).mean()

    df["ema50"] = df["close"].ewm(
        span=50, adjust=False
    ).mean()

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
    df.loc[
        (media_ganhos == 0) & (media_perdas == 0),
        "rsi"
    ] = 50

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


def gerar_sinal(c):
    compra = (
        c["ema20"] > c["ema50"]
        and 50 < c["rsi"] < 70
        and c["macd"] > c["macd_signal"]
        and c["macd_hist"] > 0
    )

    venda = (
        c["ema20"] < c["ema50"]
        and 30 < c["rsi"] < 50
        and c["macd"] < c["macd_signal"]
        and c["macd_hist"] < 0
    )

    if compra:
        forca = (
            "FORTE"
            if c["rsi"] >= 58
            and c["macd_hist"] / c["close"] > 0.0005
            else "MODERADA"
        )
        return "COMPRA", forca

    if venda:
        forca = (
            "FORTE"
            if c["rsi"] <= 42
            and abs(c["macd_hist"]) / c["close"] > 0.0005
            else "MODERADA"
        )
        return "VENDA", forca

    return "AGUARDAR", "SEM CONFIRMAÇÃO"


def executar_backtest(df):
    resultados = []

    # Usa apenas candles fechados.
    # Sinal no candle i; avaliação no fechamento de i+1.
    for i in range(50, len(df) - 1):
        atual = df.iloc[i]
        seguinte = df.iloc[i + 1]

        sinal, forca = gerar_sinal(atual)

        if sinal == "AGUARDAR":
            continue

        variacao = (
            seguinte["close"] / atual["close"] - 1
        ) * 100

        if sinal == "COMPRA":
            acertou = variacao > 0
        else:
            acertou = variacao < 0

        resultados.append({
            "Data": seguinte["data"],
            "Sinal": sinal,
            "Força": forca,
            "Variação seguinte (%)": round(variacao, 3),
            "Resultado": "ACERTO" if acertou else "ERRO"
        })

    return pd.DataFrame(resultados)


ativo_nome = st.selectbox(
    "Escolha o ativo",
    list(ATIVOS.keys())
)

periodo_nome = st.selectbox(
    "Período de análise",
    list(PERIODOS.keys())
)

if st.button("ANALISAR MERCADO", type="primary"):

    try:
        bruto = buscar_dados(
            ATIVOS[ativo_nome],
            PERIODOS[periodo_nome]
        )

        df = calcular_indicadores(bruto)

        # Remove a vela ainda em formação.
        fechados = df.iloc[:-1].reset_index(drop=True)

        if len(fechados) < 52:
            raise Exception("Dados insuficientes.")

        candle = fechados.iloc[-1]

        sinal, forca = gerar_sinal(candle)

        st.subheader(f"Análise: {ativo_nome}")

        st.metric(
            "Último fechamento confirmado",
            f'{candle["close"]:,.2f} USD'
        )

        c1, c2, c3 = st.columns(3)
        c1.metric("EMA 20", f'{candle["ema20"]:,.2f}')
        c2.metric("EMA 50", f'{candle["ema50"]:,.2f}')
        c3.metric("RSI 14", f'{candle["rsi"]:.2f}')

        c4, c5 = st.columns(2)
        c4.metric("MACD", f'{candle["macd"]:.5f}')
        c5.metric(
            "Linha de sinal",
            f'{candle["macd_signal"]:.5f}'
        )

        st.divider()
        st.subheader("SINAL DO KE AI TRADING")

        if sinal == "COMPRA":
            st.success("🟢 COMPRA")
        elif sinal == "VENDA":
            st.error("🔴 VENDA")
        else:
            st.warning("🟡 AGUARDAR")

        st.write(f"Força técnica: **{forca}**")

        # Histórico da sessão
        registro = {
            "Data": candle["data"],
            "Ativo": ativo_nome,
            "Período": periodo_nome,
            "Sinal": sinal,
            "Força": forca,
            "Preço": round(candle["close"], 2)
        }

        if (
            not st.session_state.historico
            or st.session_state.historico[-1] != registro
        ):
            st.session_state.historico.append(registro)

        st.subheader("Gráfico de preços")

        st.line_chart(
            fechados.tail(100).set_index("data")[
                ["close", "ema20", "ema50"]
            ]
        )

        st.subheader("Gráfico MACD")

        st.line_chart(
            fechados.tail(100).set_index("data")[
                ["macd", "macd_signal"]
            ]
        )

        # Backtest
        st.divider()
        st.subheader("📊 Backtest histórico")

        bt = executar_backtest(fechados)

        if len(bt) > 0:
            total = len(bt)
            acertos = (bt["Resultado"] == "ACERTO").sum()
            erros = total - acertos
            taxa = acertos / total * 100

            a, b, c = st.columns(3)
            a.metric("Sinais avaliados", total)
            b.metric("Acertos", acertos)
            c.metric("Taxa de acerto", f"{taxa:.1f}%")

            compras = bt[bt["Sinal"] == "COMPRA"]
            vendas = bt[bt["Sinal"] == "VENDA"]

            st.write(
                f"Compras: {len(compras)} | "
                f"Vendas: {len(vendas)} | "
                f"Erros: {erros}"
            )

            st.dataframe(
                bt.tail(30),
                use_container_width=True
            )
        else:
            st.info(
                "Nenhum sinal confirmado no histórico disponível."
            )

        st.caption(
            "Backtest: compara o fechamento do candle seguinte "
            "com o preço do candle do sinal. Não inclui taxas, "
            "spread ou slippage. Resultados passados não garantem "
            "resultados futuros."
        )

    except Exception as erro:
        st.error(f"Erro na análise: {erro}")


st.divider()
st.subheader("📚 Histórico de sinais desta sessão")

if st.session_state.historico:
    historico_df = pd.DataFrame(
        st.session_state.historico
    )
    st.dataframe(
        historico_df,
        use_container_width=True
    )

    csv = historico_df.to_csv(index=False).encode("utf-8")

    st.download_button(
        "Baixar histórico CSV",
        data=csv,
        file_name="historico_ke_ai_trading.csv",
        mime="text/csv"
    )
else:
    st.info("Nenhum sinal registrado nesta sessão.")

st.warning(
    "Sistema experimental. Não executa operações financeiras."
)
