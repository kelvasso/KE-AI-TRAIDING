
import streamlit as st
import pandas as pd
import numpy as np
import requests
from datetime import datetime, timedelta, timezone

# =====================================================
# KE AI TRADING 5.5 - LAYOUT MOBILE
# =====================================================

st.set_page_config(
    page_title="KE AI TRADING",
    page_icon="📊",
    layout="centered"
)

st.markdown("""
<style>
.block-container {
    max-width: 760px !important;
    padding-top: 1rem !important;
    padding-left: 0.8rem !important;
    padding-right: 0.8rem !important;
    padding-bottom: 2rem !important;
}
div[data-testid="stVerticalBlock"] {
    gap: 0.65rem;
}
div[data-testid="stMetric"] {
    background: rgba(128,128,128,0.08);
    border: 1px solid rgba(128,128,128,0.18);
    border-radius: 12px;
    padding: 8px 10px;
}
div[data-testid="stDataFrame"] {
    max-width: 100%;
}
</style>
""", unsafe_allow_html=True)

st.title("📊 KE AI TRADING")
st.caption("Versão 5.5 | Scanner, padrões de velas e monitor compacto")

BASE_URL = "https://api.kraken.com/0/public"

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


# =====================================================
# NORMALIZAÇÃO DOS PARES KRAKEN
# =====================================================

def normalizar_par(par):
    par = str(par).upper().replace("/", "")

    if par.startswith("XXBT"):
        par = par[1:]

    elif par.startswith("X") and par.endswith("ZUSD"):
        par = par[1:]

    par = par.replace("ZUSD", "USD")

    if par in ("XDGUSD", "DGUSD", "XDGZUSD"):
        par = "DOGEUSD"

    return par


def obter_preco(precos, par):
    procurado = normalizar_par(par)

    for chave, valor in precos.items():
        if normalizar_par(chave) == procurado:
            return float(valor)

    return None


# =====================================================
# DADOS KRAKEN
# =====================================================

@st.cache_data(ttl=20)
def buscar_candles(par):
    resposta = requests.get(
        f"{BASE_URL}/OHLC",
        params={"pair": par, "interval": 1},
        timeout=15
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
        df[coluna] = pd.to_numeric(df[coluna], errors="coerce")

    df["time"] = pd.to_datetime(
        pd.to_numeric(df["time"]),
        unit="s",
        utc=True
    )

    df = df.set_index("time")
    df = df[["open", "high", "low", "close", "volume"]]
    df = df.dropna()

    # Remove a vela M1 em formação
    if len(df) > 1:
        df = df.iloc[:-1]

    return df


@st.cache_data(ttl=3)
def buscar_precos(pares):
    resposta = requests.get(
        f"{BASE_URL}/Ticker",
        params={"pair": ",".join(pares)},
        timeout=15
    )
    resposta.raise_for_status()

    dados = resposta.json()

    if dados.get("error"):
        raise ValueError(str(dados["error"]))

    return {
        chave: float(valor["c"][0])
        for chave, valor in dados["result"].items()
    }


# =====================================================
# INDICADORES
# =====================================================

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

    return (100 - 100 / (1 + rs)).fillna(50)


# =====================================================
# PADRÕES DE VELAS
# =====================================================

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
        return {
            "Padrao": "Indefinido",
            "Acao": "Sem amplitude",
            "Direcao": "Neutra",
            "Corpo": "Indefinido",
            "Pavio": "Indefinido"
        }

    pavio_superior = maxima - max(abertura, fechamento)
    pavio_inferior = min(abertura, fechamento) - minima

    corpo_relativo = corpo / amplitude
    sup_relativo = pavio_superior / amplitude
    inf_relativo = pavio_inferior / amplitude

    alta = fechamento > abertura
    baixa = fechamento < abertura

    ant_abertura = float(anterior["open"])
    ant_fechamento = float(anterior["close"])

    ant_alta = ant_fechamento > ant_abertura
    ant_baixa = ant_fechamento < ant_abertura

    padrao = "Vela comum"
    direcao = "Neutra"
    acao = "Sem padrão específico"

    if (
        baixa is False
        and ant_baixa
        and abertura <= ant_fechamento
        and fechamento >= ant_abertura
        and corpo > abs(ant_fechamento - ant_abertura)
    ):
        padrao = "Engolfo de alta"
        direcao = "Altista"
        acao = "Pressão compradora"

    elif (
        baixa
        and ant_alta
        and abertura >= ant_fechamento
        and fechamento <= ant_abertura
        and corpo > abs(ant_fechamento - ant_abertura)
    ):
        padrao = "Engolfo de baixa"
        direcao = "Baixista"
        acao = "Pressão vendedora"

    elif corpo_relativo <= 0.10:
        padrao = "Doji"
        direcao = "Indefinida"
        acao = "Indecisão do mercado"

    elif (
        inf_relativo >= 0.55
        and sup_relativo <= 0.15
        and corpo_relativo <= 0.35
    ):
        padrao = "Martelo"
        direcao = "Possível alta"
        acao = "Rejeição de preços baixos"

    elif (
        sup_relativo >= 0.55
        and inf_relativo <= 0.15
        and corpo_relativo <= 0.35
    ):
        padrao = "Estrela cadente"
        direcao = "Possível baixa"
        acao = "Rejeição de preços altos"

    elif (
        ant_baixa
        and alta
        and abertura > ant_fechamento
        and fechamento < ant_abertura
    ):
        padrao = "Harami de alta"
        direcao = "Possível alta"
        acao = "Possível perda de força vendedora"

    elif (
        ant_alta
        and baixa
        and abertura < ant_fechamento
        and fechamento > ant_abertura
    ):
        padrao = "Harami de baixa"
        direcao = "Possível baixa"
        acao = "Possível perda de força compradora"

    elif corpo_relativo >= 0.85 and alta:
        padrao = "Marubozu de alta"
        direcao = "Altista"
        acao = "Domínio comprador"

    elif corpo_relativo >= 0.85 and baixa:
        padrao = "Marubozu de baixa"
        direcao = "Baixista"
        acao = "Domínio vendedor"

    elif alta:
        acao = "Compradores dominaram a vela"
        direcao = "Altista"

    elif baixa:
        acao = "Vendedores dominaram a vela"
        direcao = "Baixista"

    if corpo_relativo >= 0.65:
        tamanho_corpo = "Grande"
    elif corpo_relativo <= 0.20:
        tamanho_corpo = "Pequeno"
    else:
        tamanho_corpo = "Médio"

    if sup_relativo > inf_relativo * 1.5:
        pavio = "Superior predominante"
    elif inf_relativo > sup_relativo * 1.5:
        pavio = "Inferior predominante"
    else:
        pavio = "Pavios equilibrados"

    return {
        "Padrao": padrao,
        "Acao": acao,
        "Direcao": direcao,
        "Corpo": tamanho_corpo,
        "Pavio": pavio
    }


# =====================================================
# ANÁLISE DO ATIVO
# =====================================================

def analisar_ativo(nome, par, periodo):

    df = buscar_candles(par)

    if len(df) < 60:
        raise ValueError("Histórico insuficiente")

    if periodo > 1:

        df = df.resample(f"{periodo}min").agg({
            "open": "first",
            "high": "max",
            "low": "min",
            "close": "last",
            "volume": "sum"
        }).dropna()

        agora = pd.Timestamp.now(tz="UTC")
        inicio = agora.floor(f"{periodo}min")

        df = df[df.index < inicio]

    if len(df) < 45:
        raise ValueError("Poucas velas completas")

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

    ultima = df.iloc[-1]
    compra = 0
    venda = 0

    if ultima["ema20"] > ultima["ema40"]:
        compra += 2
    elif ultima["ema20"] < ultima["ema40"]:
        venda += 2

    if ultima["macd"] > ultima["macd_signal"]:
        compra += 1
    elif ultima["macd"] < ultima["macd_signal"]:
        venda += 1

    if 50 <= ultima["rsi"] <= 68:
        compra += 1
    elif 32 <= ultima["rsi"] < 50:
        venda += 1

    if ultima["close"] > df.iloc[-2]["close"]:
        compra += 1
    elif ultima["close"] < df.iloc[-2]["close"]:
        venda += 1

    vela = identificar_vela(df)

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
        "Ativo": nome,
        "Par": par,
        "Sinal": sinal,
        "Força": forca,
        "RSI": round(float(ultima["rsi"]), 2),
        "Preço da vela": float(ultima["close"]),
        "Padrão": vela["Padrao"],
        "AÇÃO DA VELA": vela["Acao"],
        "Direção da vela": vela["Direcao"],
        "Corpo": vela["Corpo"],
        "Pavio": vela["Pavio"],
        "Horário": ultima.name
    }


# =====================================================
# ESTADO DA SESSÃO
# =====================================================

if "sinais_monitorados" not in st.session_state:
    st.session_state.sinais_monitorados = []

if "ultimo_scanner" not in st.session_state:
    st.session_state.ultimo_scanner = []

if "historico_resultados" not in st.session_state:
    st.session_state.historico_resultados = []

if "contador_sinal" not in st.session_state:
    st.session_state.contador_sinal = 0


# =====================================================
# SCANNER
# =====================================================

st.subheader("1. Scanner de oportunidades")

periodo_escolhido = st.radio(
    "Escolha o período:",
    ["M1", "M5", "M15"],
    horizontal=True
)

minutos = PERIODOS[periodo_escolhido]

if st.button(
    "🔎 ANALISAR MERCADO",
    type="primary",
    use_container_width=True
):

    resultados = []
    erros = []

    barra = st.progress(0)
    status = st.empty()

    for i, (nome, par) in enumerate(ATIVOS.items()):

        status.write(f"Analisando {nome}...")

        try:
            resultado = analisar_ativo(
                nome, par, minutos
            )
            resultados.append(resultado)

        except Exception as erro:
            erros.append(f"{nome}: {erro}")

        barra.progress((i + 1) / len(ATIVOS))

    barra.empty()
    status.empty()

    resultados.sort(
        key=lambda x: x["Força"],
        reverse=True
    )

    melhores = resultados[:3]

    st.session_state.ultimo_scanner = melhores

    for item in melhores:

        if item["Sinal"] not in ["COMPRA", "VENDA"]:
            continue

        st.session_state.contador_sinal += 1

        st.session_state.sinais_monitorados.append({
            "ID": st.session_state.contador_sinal,
            "Ativo": item["Ativo"],
            "Par": item["Par"],
            "Período": periodo_escolhido,
            "Direção": item["Sinal"],
            "Força": item["Força"],
            "Padrão": item["Padrão"],
            "Entrada": None,
            "Preço atual": None,
            "Horário de entrada": None,
            "Vencimento": None,
            "Status": "AGUARDANDO ENTRADA",
            "Resultado": None
        })

    st.success("Análise concluída.")

    if erros:
        with st.expander("Avisos de consulta"):
            for erro in erros:
                st.write(erro)


# =====================================================
# RESULTADO DO SCANNER - CARTÕES
# =====================================================

st.subheader("2. Melhores ativos encontrados")

if st.session_state.ultimo_scanner:

    for item in st.session_state.ultimo_scanner:

        with st.container(border=True):

            topo = st.columns([2, 1])
            topo[0].markdown(f"### {item['Ativo']}")
            topo[1].metric("Força", item["Força"])

            if item["Sinal"] == "COMPRA":
                st.success("🟢 COMPRA")
            elif item["Sinal"] == "VENDA":
                st.error("🔴 VENDA")
            else:
                st.warning("🟡 AGUARDAR")

            c1, c2 = st.columns(2)

            c1.markdown(f"**Timeframe:** {periodo_escolhido}")
            c2.markdown(f"**RSI:** {item['RSI']}")

            st.markdown(f"**Padrão:** {item['Padrão']}")
            st.markdown(f"**Ação da vela:** {item['AÇÃO DA VELA']}")

            c3, c4 = st.columns(2)

            c3.markdown(f"**Direção:** {item['Direção da vela']}")
            c4.markdown(
                f"**Corpo / pavio:** {item['Corpo']} / {item['Pavio']}"
            )

            st.caption(
                f"Preço de fechamento da vela: {item['Preço da vela']:.8f}"
            )

else:
    st.info("Clique em ANALISAR MERCADO.")


# =====================================================
# REGISTRAR ENTRADA
# =====================================================

st.divider()
st.subheader("3. Iniciar acompanhamento")

pendentes = [
    s for s in st.session_state.sinais_monitorados
    if s["Status"] == "AGUARDANDO ENTRADA"
]

if pendentes:

    opcoes = {
        f'{s["ID"]} | {s["Ativo"]} | {s["Período"]} | {s["Direção"]}': s["ID"]
        for s in pendentes
    }

    escolha = st.selectbox(
        "Selecione o sinal:",
        list(opcoes.keys())
    )

    if st.button(
        "▶️ INICIAR ACOMPANHAMENTO",
        use_container_width=True
    ):

        sinal_id = opcoes[escolha]

        sinal = next(
            s for s in st.session_state.sinais_monitorados
            if s["ID"] == sinal_id
        )

        try:

            precos = buscar_precos(
                list(ATIVOS.values())
            )

            preco = obter_preco(
                precos,
                sinal["Par"]
            )

            if preco is None:
                st.error(
                    f'Preço não localizado para {sinal["Ativo"]}.'
                )

            else:

                agora = datetime.now(timezone.utc)

                sinal["Entrada"] = preco
                sinal["Preço atual"] = preco
                sinal["Horário de entrada"] = agora

                sinal["Vencimento"] = agora + timedelta(
                    minutes=PERIODOS[sinal["Período"]]
                )

                sinal["Status"] = "EM ACOMPANHAMENTO"

                st.success(
                    f'Acompanhamento iniciado: {sinal["Ativo"]}'
                )

                st.rerun()

        except Exception as erro:
            st.error(f"Erro ao consultar preço: {erro}")

else:
    st.info("Nenhum sinal aguardando entrada.")


# =====================================================
# MONITOR AUTOMÁTICO - CARTÕES
# =====================================================

st.divider()
st.subheader("4. Monitoramento dos sinais")

st.caption(
    "Atualização a cada 5 segundos enquanto a página estiver aberta."
)


@st.fragment(run_every="5s")
def monitorar_sinais():

    em_andamento = [
        s for s in st.session_state.sinais_monitorados
        if s["Status"] == "EM ACOMPANHAMENTO"
    ]

    if not em_andamento:
        st.info("Nenhum sinal em acompanhamento.")
        return

    try:

        pares = list(set(
            s["Par"] for s in em_andamento
        ))

        precos = buscar_precos(pares)

        agora = datetime.now(timezone.utc)

        for sinal in em_andamento:

            preco = obter_preco(
                precos,
                sinal["Par"]
            )

            if preco is None:
                continue

            sinal["Preço atual"] = preco

            if agora >= sinal["Vencimento"]:

                entrada = sinal["Entrada"]

                if sinal["Direção"] == "COMPRA":
                    variacao = preco - entrada
                else:
                    variacao = entrada - preco

                percentual = variacao / entrada * 100

                if percentual > 0:
                    resultado = "WIN"
                elif percentual < 0:
                    resultado = "LOSS"
                else:
                    resultado = "EMPATE"

                sinal["Resultado"] = resultado
                sinal["Preço final"] = preco
                sinal["Variação (%)"] = round(
                    percentual, 5
                )
                sinal["Horário final"] = agora
                sinal["Status"] = "FINALIZADO"

                st.session_state.historico_resultados.append({
                    "ID": sinal["ID"],
                    "Ativo": sinal["Ativo"],
                    "Período": sinal["Período"],
                    "Direção": sinal["Direção"],
                    "Entrada": entrada,
                    "Saída": preco,
                    "Variação (%)": round(
                        percentual, 5
                    ),
                    "Resultado": resultado
                })

        em_andamento = [
            s for s in st.session_state.sinais_monitorados
            if s["Status"] == "EM ACOMPANHAMENTO"
        ]

        if em_andamento:

            for sinal in em_andamento:

                restante = max(
                    0,
                    int(
                        (
                            sinal["Vencimento"] - agora
                        ).total_seconds()
                    )
                )

                tempo = (
                    f"{restante // 60:02d}:"
                    f"{restante % 60:02d}"
                )

                with st.container(border=True):

                    topo = st.columns([2, 1])

                    topo[0].markdown(f"### {sinal['Ativo']}")

                    topo[1].markdown(
                        f"**{sinal['Período']} · {sinal['Direção']}**"
                    )

                    c1, c2 = st.columns(2)

                    c1.metric(
                        "Preço de entrada",
                        f"{sinal['Entrada']:.8f}"
                    )

                    c2.metric(
                        "Preço atual",
                        f"{sinal['Preço atual']:.8f}"
                    )

                    st.info(
                        f"⏱️ Tempo restante: **{tempo}**"
                    )

        else:
            st.success("Todos os sinais foram finalizados.")

    except Exception as erro:
        st.warning(f"Falha na atualização: {erro}")


monitorar_sinais()


# =====================================================
# HISTÓRICO - CARTÕES
# =====================================================

st.divider()
st.subheader("5. Histórico de resultados")

if st.session_state.historico_resultados:

    historico = pd.DataFrame(
        st.session_state.historico_resultados
    )

    total = len(historico)

    wins = len(
        historico[historico["Resultado"] == "WIN"]
    )

    losses = len(
        historico[historico["Resultado"] == "LOSS"]
    )

    empates = len(
        historico[historico["Resultado"] == "EMPATE"]
    )

    taxa = wins / total * 100 if total else 0

    st.markdown(
        f"**Operações:** {total} · **WIN:** {wins} · "
        f"**LOSS:** {losses} · **EMPATE:** {empates}"
    )

    st.metric("Taxa de WIN", f"{taxa:.1f}%")

    for item in reversed(st.session_state.historico_resultados):

        with st.container(border=True):

            topo = st.columns([2, 1])

            topo[0].markdown(
                f"**{item['Ativo']} · {item['Período']}**"
            )

            if item["Resultado"] == "WIN":
                topo[1].success("WIN")
            elif item["Resultado"] == "LOSS":
                topo[1].error("LOSS")
            else:
                topo[1].warning("EMPATE")

            st.caption(
                f"{item['Direção']} · Entrada: {item['Entrada']:.8f} · "
                f"Saída: {item['Saída']:.8f}"
            )

            st.caption(
                f"Variação: {item['Variação (%)']:.5f}%"
            )

else:
    st.info("Nenhum resultado finalizado ainda.")


# =====================================================
# AVISOS
# =====================================================

st.divider()

st.warning(
    "Dados da Kraken: mercado cripto, não cotações OTC. "
    "Os resultados são simulações direcionais e não "
    "operações executadas em corretora."
)

st.caption(
    "Os padrões são identificados em velas fechadas. "
    "Um padrão isolado não garante reversão ou continuidade."
)

st.caption(
    "Os registros ficam na sessão atual e podem ser "
    "perdidos ao fechar a página ou reiniciar o aplicativo."
)
