
import streamlit as st
import pandas as pd
import numpy as np
import requests
import time

st.set_page_config(
    page_title="KE AI TRADING 4.0",
    page_icon="📈",
    layout="wide"
)

st.title("📈 KE AI TRADING 4.0")
st.caption("Análise técnica de criptomoedas | Kraken")

API_URL = "https://api.kraken.com/0/public/OHLC"

ATIVOS = {
    "Bitcoin (BTC)": "XBTUSD",
    "Ethereum (ETH)": "ETHUSD"
}

PERIODOS = {
    "M15": 15,
    "H1": 60
}


@st.cache_data(ttl=30)
def buscar_dados(par, intervalo):
    resposta = requests.get(
        API_URL,
        params={"pair": par, "interval": intervalo},
        timeout=20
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
            "timestamp", "open", "high", "low",
            "close", "vwap", "volume", "count"
        ]
    )

    for coluna in [
        "open", "high", "low", "close",
        "volume", "vwap"
    ]:
        df[coluna] = pd.to_numeric(df[coluna])

    df["timestamp"] = pd.to_datetime(
        pd.to_numeric(df["timestamp"]),
        unit="s",
        utc=True
    )

    df = df.sort_values("timestamp").reset_index(drop=True)

    # Exclui o candle ainda em formação
    if len(df) > 1:
        df = df.iloc[:-1].copy()

    return df.reset_index(drop=True)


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
        alpha=1/14, adjust=False
    ).mean()

    media_perdas = perdas.ewm(
        alpha=1/14, adjust=False
    ).mean()

    rs = media_ganhos / media_perdas.replace(0, np.nan)

    df["rsi"] = 100 - (100 / (1 + rs))

    df["rsi"] = df["rsi"].fillna(
        np.where(media_ganhos == 0, 0, 100)
    )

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

    fechamento_anterior = df["close"].shift(1)

    tr = pd.concat(
        [
            df["high"] - df["low"],
            (df["high"] - fechamento_anterior).abs(),
            (df["low"] - fechamento_anterior).abs()
        ],
        axis=1
    ).max(axis=1)

    df["atr"] = tr.ewm(
        alpha=1/14, adjust=False
    ).mean()

    df["volume_media"] = df["volume"].rolling(20).mean()

    df["volume_ratio"] = (
        df["volume"] / df["volume_media"].replace(0, np.nan)
    )

    return df


def gerar_condicoes(df, volume_minimo):
    compra = (
        (df["ema20"] > df["ema50"]) &
        (df["rsi"] > 50) &
        (df["rsi"] < 70) &
        (df["macd"] > df["macd_signal"]) &
        (df["macd_hist"] > 0) &
        (df["volume_ratio"] >= volume_minimo)
    )

    venda = (
        (df["ema20"] < df["ema50"]) &
        (df["rsi"] < 50) &
        (df["rsi"] > 30) &
        (df["macd"] < df["macd_signal"]) &
        (df["macd_hist"] < 0) &
        (df["volume_ratio"] >= volume_minimo)
    )

    return compra, venda


def executar_backtest(df, volume_minimo, custo_percentual):
    compra, venda = gerar_condicoes(df, volume_minimo)

    operacoes = []

    # Sinal no fechamento de i; entrada na abertura de i+1.
    # Saída no fechamento de i+1.
    for i in range(50, len(df) - 1):
        direcao = None

        if bool(compra.iloc[i]):
            direcao = "COMPRA"
        elif bool(venda.iloc[i]):
            direcao = "VENDA"

        if direcao is None:
            continue

        entrada = float(df.iloc[i + 1]["open"])
        saida = float(df.iloc[i + 1]["close"])

        if entrada <= 0:
            continue

        if direcao == "COMPRA":
            retorno_bruto = (saida / entrada - 1) * 100
        else:
            retorno_bruto = (entrada / saida - 1) * 100

        retorno_liquido = retorno_bruto - custo_percentual

        operacoes.append({
            "Data": df.iloc[i + 1]["timestamp"],
            "Sinal": direcao,
            "Entrada": entrada,
            "Saída": saida,
            "Retorno líquido (%)": retorno_liquido,
            "Resultado": "ACERTO" if retorno_liquido > 0 else "ERRO"
        })

    return pd.DataFrame(operacoes)


def formatar_preco(valor):
    return f"US$ {valor:,.2f}"


# CONFIGURAÇÕES
st.sidebar.header("⚙️ Configurações")

ativo = st.sidebar.selectbox(
    "Criptomoeda",
    list(ATIVOS.keys())
)

periodo = st.sidebar.selectbox(
    "Período de análise",
    list(PERIODOS.keys())
)

volume_minimo = st.sidebar.slider(
    "Volume mínimo em relação à média",
    min_value=0.5,
    max_value=2.0,
    value=0.8,
    step=0.1
)

custo_percentual = st.sidebar.number_input(
    "Custo estimado por operação completa (%)",
    min_value=0.0,
    max_value=2.0,
    value=0.30,
    step=0.05
)

st.sidebar.caption(
    "O custo é uma estimativa configurável. "
    "Ajuste conforme taxas, spread e execução da sua corretora."
)

st.divider()

if st.button("🔎 ANALISAR MERCADO", type="primary", use_container_width=True):

    try:
        with st.spinner("Consultando mercado e calculando indicadores..."):

            par = ATIVOS[ativo]
            intervalo = PERIODOS[periodo]

            df = buscar_dados(par, intervalo)
            df = calcular_indicadores(df)

            intervalo_maior = 60 if periodo == "M15" else 240

            df_maior = buscar_dados(par, intervalo_maior)
            df_maior = calcular_indicadores(df_maior)

            if len(df) < 60 or len(df_maior) < 60:
                st.error("Histórico insuficiente para a análise.")
                st.stop()

            candle = df.iloc[-1]
            candle_maior = df_maior.iloc[-1]

            compra, venda = gerar_condicoes(
                df, volume_minimo
            )

            tendencia_maior_alta = (
                candle_maior["ema20"] > candle_maior["ema50"]
            )

            tendencia_maior_baixa = (
                candle_maior["ema20"] < candle_maior["ema50"]
            )

            sinal = "AGUARDAR"
            motivo = "Não há confirmação suficiente."

            if bool(compra.iloc[-1]) and tendencia_maior_alta:
                sinal = "COMPRA"
                motivo = "Indicadores e tendência maior alinhados."

            elif bool(venda.iloc[-1]) and tendencia_maior_baixa:
                sinal = "VENDA"
                motivo = "Indicadores e tendência maior alinhados."

            elif bool(compra.iloc[-1]) or bool(venda.iloc[-1]):
                motivo = "Sinal técnico sem confirmação do período maior."

            preco = float(candle["close"])
            atr = float(candle["atr"])

            if sinal == "COMPRA":
                stop = preco - (1.5 * atr)
                alvo = preco + (2.0 * atr)

            elif sinal == "VENDA":
                stop = preco + (1.5 * atr)
                alvo = preco - (2.0 * atr)

            else:
                stop = None
                alvo = None

            # Backtest do período escolhido
            backtest = executar_backtest(
                df,
                volume_minimo,
                custo_percentual
            )

            st.success("Análise concluída.")

            st.subheader("📊 Indicadores do mercado")

            c1, c2, c3 = st.columns(3)

            c1.metric("Preço", formatar_preco(preco))
            c2.metric("RSI 14", f"{candle['rsi']:.2f}")
            c3.metric("ATR 14", f"{atr:.4f}")

            c4, c5, c6 = st.columns(3)

            c4.metric("EMA 20", formatar_preco(candle["ema20"]))
            c5.metric("EMA 50", formatar_preco(candle["ema50"]))
            c6.metric(
                "Volume / média",
                f"{candle['volume_ratio']:.2f}x"
            )

            st.divider()

            st.subheader("📈 Confirmação de tendência")

            st.write(
                f"Período analisado: **{periodo}**"
            )

            st.write(
                f"Período de confirmação: **{'H1' if periodo == 'M15' else 'H4'}**"
            )

            if tendencia_maior_alta:
                st.success("Tendência maior: ALTA")
            elif tendencia_maior_baixa:
                st.error("Tendência maior: BAIXA")
            else:
                st.warning("Tendência maior: INDEFINIDA")

            st.divider()

            st.subheader("🎯 Sinal do sistema")

            if sinal == "COMPRA":
                st.success("🟢 COMPRA")

            elif sinal == "VENDA":
                st.error("🔴 VENDA")

            else:
                st.warning("🟡 AGUARDAR")

            st.write(motivo)

            if stop is not None:
                r1, r2, r3 = st.columns(3)

                r1.metric("Entrada de referência", formatar_preco(preco))
                r2.metric("Stop técnico", formatar_preco(stop))
                r3.metric("Alvo técnico", formatar_preco(alvo))

                st.caption(
                    "Stop e alvo são estimativas baseadas no ATR. "
                    "Não representam ordens enviadas à corretora."
                )

            st.divider()

            st.subheader("📉 Gráfico de preços")

            grafico = df.set_index("timestamp")[
                ["close", "ema20", "ema50"]
            ]

            st.line_chart(grafico)

            st.subheader("📊 MACD")

            st.line_chart(
                df.set_index("timestamp")[
                    ["macd", "macd_signal", "macd_hist"]
                ]
            )

            st.subheader("📊 Volatilidade - ATR")

            st.line_chart(
                df.set_index("timestamp")[["atr"]]
            )

            st.divider()

            st.subheader("🧪 Backtest histórico")

            if len(backtest) == 0:
                st.warning(
                    "Nenhuma operação foi identificada "
                    "com os filtros atuais."
                )
            else:
                total = len(backtest)

                acertos = int(
                    (backtest["Resultado"] == "ACERTO").sum()
                )

                erros = total - acertos

                taxa = acertos / total * 100

                retorno_medio = backtest[
                    "Retorno líquido (%)"
                ].mean()

                retorno_acumulado = (
                    (1 + backtest["Retorno líquido (%)"] / 100)
                    .prod() - 1
                ) * 100

                b1, b2, b3 = st.columns(3)

                b1.metric("Operações", total)
                b2.metric("Acertos", acertos)
                b3.metric("Taxa de acerto", f"{taxa:.2f}%")

                b4, b5, b6 = st.columns(3)

                b4.metric("Erros", erros)
                b5.metric(
                    "Retorno médio",
                    f"{retorno_medio:.3f}%"
                )
                b6.metric(
                    "Retorno acumulado",
                    f"{retorno_acumulado:.2f}%"
                )

                st.write("**Resultado por tipo de sinal**")

                for tipo in ["COMPRA", "VENDA"]:
                    parte = backtest[
                        backtest["Sinal"] == tipo
                    ]

                    if len(parte) > 0:
                        acertos_tipo = (
                            parte["Resultado"] == "ACERTO"
                        ).sum()

                        st.write(
                            f"{tipo}: {acertos_tipo}/{len(parte)} "
                            f"acertos — "
                            f"{acertos_tipo / len(parte) * 100:.2f}%"
                        )

                st.write("**Últimas operações avaliadas**")

                st.dataframe(
                    backtest.tail(30),
                    use_container_width=True
                )

                csv = backtest.to_csv(
                    index=False
                ).encode("utf-8-sig")

                st.download_button(
                    "📥 Baixar histórico do backtest",
                    data=csv,
                    file_name="ke_ai_trading_backtest.csv",
                    mime="text/csv"
                )

                st.caption(
                    "Backtest simplificado: entrada na abertura "
                    "do candle seguinte e saída no fechamento dele. "
                    "Não simula stop, alvo, liquidez ou slippage real. "
                    "O custo configurado é descontado do retorno. "
                    "Resultados passados não garantem resultados futuros."
                )

    except Exception as erro:
        st.error(f"Erro na análise: {erro}")

else:
    st.info(
        "Selecione a criptomoeda e o período. "
        "Depois clique em ANALISAR MERCADO."
    )

st.divider()

st.caption(
    "KE AI TRADING 4.0 | Sistema experimental de análise técnica. "
    "Não executa operações financeiras."
)
