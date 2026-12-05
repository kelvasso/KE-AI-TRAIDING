
import streamlit as st
import pandas as pd
import requests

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


# =====================================
# BUSCAR DADOS
# =====================================

@st.cache_data(ttl=30)
def buscar_dados(par, intervalo):

    resposta = requests.get(
        API_URL,
        params={
            "pair": par,
            "interval": intervalo
        },
        timeout=20
    )

    resposta.raise_for_status()

    dados = resposta.json()

    if dados.get("error"):
        raise ValueError(str(dados["error"]))

    resultado = dados["result"]

    chave = next(
        k for k in resultado if k != "last"
    )

    df = pd.DataFrame(
        resultado[chave],
        columns=[
            "timestamp",
            "open",
            "high",
            "low",
            "close",
            "vwap",
            "volume",
            "count"
        ]
    )

    for coluna in [
        "open", "high", "low",
        "close", "vwap", "volume"
    ]:
        df[coluna] = pd.to_numeric(
            df[coluna],
            errors="coerce"
        )

    df["timestamp"] = pd.to_datetime(
        pd.to_numeric(df["timestamp"]),
        unit="s",
        utc=True
    )

    df = df.dropna(
        subset=["open", "high", "low", "close", "volume"]
    )

    df = df.sort_values(
        "timestamp"
    ).reset_index(drop=True)

    # Exclui o candle ainda em formação
    if len(df) > 1:
        df = df.iloc[:-1].copy()

    return df.reset_index(drop=True)


# =====================================
# INDICADORES
# =====================================

def calcular_indicadores(df):

    df = df.copy()

    df["ema20"] = df["close"].ewm(
        span=20,
        adjust=False
    ).mean()

    df["ema50"] = df["close"].ewm(
        span=50,
        adjust=False
    ).mean()

    # RSI 14 - cálculo corrigido
    delta = df["close"].diff()

    ganhos = delta.clip(lower=0)
    perdas = -delta.clip(upper=0)

    media_ganhos = ganhos.ewm(
        alpha=1/14,
        adjust=False
    ).mean()

    media_perdas = perdas.ewm(
        alpha=1/14,
        adjust=False
    ).mean()

    rs = media_ganhos.div(
        media_perdas.replace(0, float("nan"))
    )

    df["rsi"] = 100 - (100 / (1 + rs))

    # Quando não há perdas, RSI = 100
    df["rsi"] = df["rsi"].where(
        media_perdas != 0,
        100
    )

    # Quando não há ganhos nem perdas, RSI = 50
    df["rsi"] = df["rsi"].where(
        ~((media_ganhos == 0) & (media_perdas == 0)),
        50
    )

    df["rsi"] = df["rsi"].fillna(50)

    # MACD
    ema12 = df["close"].ewm(
        span=12,
        adjust=False
    ).mean()

    ema26 = df["close"].ewm(
        span=26,
        adjust=False
    ).mean()

    df["macd"] = ema12 - ema26

    df["macd_signal"] = df["macd"].ewm(
        span=9,
        adjust=False
    ).mean()

    df["macd_hist"] = (
        df["macd"] - df["macd_signal"]
    )

    # ATR 14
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
        alpha=1/14,
        adjust=False
    ).mean()

    # Volume
    df["volume_media"] = df["volume"].rolling(
        20
    ).mean()

    df["volume_ratio"] = (
        df["volume"] /
        df["volume_media"].replace(0, float("nan"))
    )

    return df


# =====================================
# SINAIS
# =====================================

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


# =====================================
# BACKTEST
# =====================================

def executar_backtest(
    df,
    volume_minimo,
    custo_percentual
):

    compra, venda = gerar_condicoes(
        df,
        volume_minimo
    )

    operacoes = []

    for i in range(50, len(df) - 1):

        direcao = None

        if bool(compra.iloc[i]):
            direcao = "COMPRA"

        elif bool(venda.iloc[i]):
            direcao = "VENDA"

        if direcao is None:
            continue

        # Entrada na abertura do candle seguinte
        entrada = float(df.iloc[i + 1]["open"])

        # Saída no fechamento do mesmo candle
        saida = float(df.iloc[i + 1]["close"])

        if entrada <= 0 or saida <= 0:
            continue

        if direcao == "COMPRA":

            retorno_bruto = (
                (saida / entrada) - 1
            ) * 100

        else:

            retorno_bruto = (
                (entrada / saida) - 1
            ) * 100

        retorno_liquido = (
            retorno_bruto - custo_percentual
        )

        operacoes.append({
            "Data": df.iloc[i + 1]["timestamp"],
            "Sinal": direcao,
            "Entrada": entrada,
            "Saída": saida,
            "Retorno líquido (%)": retorno_liquido,
            "Resultado": (
                "ACERTO"
                if retorno_liquido > 0
                else "ERRO"
            )
        })

    return pd.DataFrame(operacoes)


# =====================================
# INTERFACE PRINCIPAL
# =====================================

st.subheader("⚙️ Configurações da análise")

# Seletores visíveis na tela principal
col1, col2 = st.columns(2)

with col1:
    ativo = st.selectbox(
        "Escolha a criptomoeda",
        list(ATIVOS.keys())
    )

with col2:
    periodo = st.selectbox(
        "Escolha o período",
        list(PERIODOS.keys())
    )

col3, col4 = st.columns(2)

with col3:
    volume_minimo = st.slider(
        "Volume mínimo em relação à média",
        min_value=0.5,
        max_value=2.0,
        value=0.8,
        step=0.1
    )

with col4:
    custo_percentual = st.number_input(
        "Custo estimado por operação completa (%)",
        min_value=0.0,
        max_value=2.0,
        value=0.30,
        step=0.05
    )

st.caption(
    "O custo é uma estimativa configurável. "
    "Considere taxas, spread e execução da corretora."
)

st.divider()

analisar = st.button(
    "🔎 ANALISAR MERCADO",
    type="primary",
    use_container_width=True
)


# =====================================
# EXECUTAR ANÁLISE
# =====================================

if analisar:

    try:

        with st.spinner(
            "Consultando mercado e calculando indicadores..."
        ):

            par = ATIVOS[ativo]

            intervalo = PERIODOS[periodo]

            df = buscar_dados(
                par,
                intervalo
            )

            if len(df) < 60:
                raise ValueError(
                    "Histórico insuficiente para análise."
                )

            df = calcular_indicadores(df)

            # Período maior para confirmação
            intervalo_maior = (
                60 if periodo == "M15" else 240
            )

            df_maior = buscar_dados(
                par,
                intervalo_maior
            )

            if len(df_maior) < 60:
                raise ValueError(
                    "Histórico insuficiente para confirmação."
                )

            df_maior = calcular_indicadores(
                df_maior
            )

            candle = df.iloc[-1]

            candle_maior = df_maior.iloc[-1]

            compra, venda = gerar_condicoes(
                df,
                volume_minimo
            )

            tendencia_alta = (
                candle_maior["ema20"] >
                candle_maior["ema50"]
            )

            tendencia_baixa = (
                candle_maior["ema20"] <
                candle_maior["ema50"]
            )

            sinal = "AGUARDAR"

            motivo = (
                "Não há confirmação suficiente "
                "para uma entrada."
            )

            if (
                bool(compra.iloc[-1])
                and tendencia_alta
            ):

                sinal = "COMPRA"

                motivo = (
                    "Indicadores técnicos e "
                    "tendência maior alinhados."
                )

            elif (
                bool(venda.iloc[-1])
                and tendencia_baixa
            ):

                sinal = "VENDA"

                motivo = (
                    "Indicadores técnicos e "
                    "tendência maior alinhados."
                )

            elif (
                bool(compra.iloc[-1])
                or bool(venda.iloc[-1])
            ):

                motivo = (
                    "Existe sinal técnico, mas "
                    "sem confirmação do período maior."
                )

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

            backtest = executar_backtest(
                df,
                volume_minimo,
                custo_percentual
            )

        # =================================
        # RESULTADO
        # =================================

        st.success("Análise concluída.")

        st.subheader("📊 Indicadores do mercado")

        c1, c2, c3 = st.columns(3)

        c1.metric(
            "Preço",
            f"US$ {preco:,.2f}"
        )

        c2.metric(
            "RSI 14",
            f"{candle['rsi']:.2f}"
        )

        c3.metric(
            "ATR 14",
            f"{atr:.4f}"
        )

        c4, c5, c6 = st.columns(3)

        c4.metric(
            "EMA 20",
            f"US$ {candle['ema20']:,.2f}"
        )

        c5.metric(
            "EMA 50",
            f"US$ {candle['ema50']:,.2f}"
        )

        c6.metric(
            "Volume / média",
            f"{candle['volume_ratio']:.2f}x"
        )

        st.divider()

        st.subheader("📈 Confirmação de tendência")

        periodo_confirmacao = (
            "H1" if periodo == "M15" else "H4"
        )

        st.write(
            f"Período principal: **{periodo}**"
        )

        st.write(
            f"Período de confirmação: "
            f"**{periodo_confirmacao}**"
        )

        if tendencia_alta:

            st.success(
                "Tendência do período maior: ALTA"
            )

        elif tendencia_baixa:

            st.error(
                "Tendência do período maior: BAIXA"
            )

        else:

            st.warning(
                "Tendência do período maior: INDEFINIDA"
            )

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

            r1.metric(
                "Entrada de referência",
                f"US$ {preco:,.2f}"
            )

            r2.metric(
                "Stop técnico",
                f"US$ {stop:,.2f}"
            )

            r3.metric(
                "Alvo técnico",
                f"US$ {alvo:,.2f}"
            )

            st.caption(
                "Valores estimados pelo ATR. "
                "Não são ordens enviadas à corretora."
            )

        st.divider()

        # =================================
        # GRÁFICOS
        # =================================

        st.subheader("📉 Gráfico de preços")

        grafico = df.set_index(
            "timestamp"
        )[["close", "ema20", "ema50"]]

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

        # =================================
        # BACKTEST
        # =================================

        st.divider()

        st.subheader("🧪 Backtest histórico")

        if backtest.empty:

            st.warning(
                "Nenhuma operação encontrada "
                "com os filtros atuais."
            )

        else:

            total = len(backtest)

            acertos = int(
                (backtest["Resultado"] == "ACERTO").sum()
            )

            erros = total - acertos

            taxa = (
                acertos / total
            ) * 100

            retorno_medio = backtest[
                "Retorno líquido (%)"
            ].mean()

            retorno_acumulado = (
                (
                    1 +
                    backtest["Retorno líquido (%)"] / 100
                ).prod() - 1
            ) * 100

            b1, b2, b3 = st.columns(3)

            b1.metric(
                "Operações",
                total
            )

            b2.metric(
                "Acertos",
                acertos
            )

            b3.metric(
                "Taxa de acerto",
                f"{taxa:.2f}%"
            )

            b4, b5, b6 = st.columns(3)

            b4.metric(
                "Erros",
                erros
            )

            b5.metric(
                "Retorno médio",
                f"{retorno_medio:.3f}%"
            )

            b6.metric(
                "Retorno acumulado",
                f"{retorno_acumulado:.2f}%"
            )

            st.write("### Resultado por tipo de sinal")

            for tipo in ["COMPRA", "VENDA"]:

                parte = backtest[
                    backtest["Sinal"] == tipo
                ]

                if len(parte) > 0:

                    acertos_tipo = int(
                        (
                            parte["Resultado"] == "ACERTO"
                        ).sum()
                    )

                    taxa_tipo = (
                        acertos_tipo / len(parte)
                    ) * 100

                    st.write(
                        f"**{tipo}:** "
                        f"{acertos_tipo}/{len(parte)} "
                        f"acertos — {taxa_tipo:.2f}%"
                    )

            st.write("### Últimas operações")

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
                "do candle seguinte e saída no fechamento "
                "desse candle. Não simula execução real, "
                "liquidez, stop ou alvo. O custo configurado "
                "é descontado do retorno. Resultados passados "
                "não garantem resultados futuros."
            )

    except Exception as erro:

        st.error(
            f"Erro na análise: {erro}"
        )

else:

    st.info(
        "Escolha a criptomoeda e o período acima. "
        "Depois clique em ANALISAR MERCADO."
    )


st.divider()

st.caption(
    "KE AI TRADING 4.0 | Sistema experimental "
    "de análise técnica. Não executa operações financeiras."
)
