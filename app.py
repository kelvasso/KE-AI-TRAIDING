
import streamlit as st
import pandas as pd
import numpy as np
import requests
import time
from datetime import datetime, timedelta, timezone

# =========================================================
# KE AI TRADING 5.2
# Scanner separado do monitor de sinais
# Fonte de dados: Kraken (mercado cripto, não OTC)
# =========================================================

st.set_page_config(
    page_title="KE AI TRADING",
    page_icon="📊",
    layout="wide"
)

st.title("📊 KE AI TRADING")
st.caption("Versão 5.2 | Scanner e acompanhamento independentes")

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

PERIODOS = {
    "M1": 1,
    "M5": 5,
    "M15": 15
}


# =========================================================
# FUNÇÕES DE DADOS
# =========================================================

@st.cache_data(ttl=20)
def buscar_candles(par):
    url = f"{BASE_URL}/OHLC"
    resposta = requests.get(
        url,
        params={"pair": par, "interval": 1},
        timeout=15
    )
    resposta.raise_for_status()
    dados = resposta.json()

    if dados.get("error"):
        raise ValueError(str(dados["error"]))

    resultado = dados["result"]
    chave = next(k for k in resultado if k != "last")
    linhas = resultado[chave]

    df = pd.DataFrame(
        linhas,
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

    # Remove a vela M1 ainda em formação
    if len(df) > 1:
        df = df.iloc[:-1]

    return df


@st.cache_data(ttl=3)
def buscar_precos(pars):
    url = f"{BASE_URL}/Ticker"
    resposta = requests.get(
        url,
        params={"pair": ",".join(pars)},
        timeout=15
    )
    resposta.raise_for_status()
    dados = resposta.json()

    if dados.get("error"):
        raise ValueError(str(dados["error"]))

    resultado = dados["result"]
    precos = {}

    for chave, valor in resultado.items():
        precos[chave] = float(valor["c"][0])

    return precos


def obter_preco(precos, par):
    if par in precos:
        return precos[par]

    # Tenta localizar a chave equivalente retornada pela Kraken
    for chave, valor in precos.items():
        if chave.replace("/", "").upper() == par.upper():
            return valor

    return None


# =========================================================
# INDICADORES
# =========================================================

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
    rsi = 100 - (100 / (1 + rs))

    return rsi.fillna(50)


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

        # Remove o intervalo que ainda pode estar em formação
        agora = pd.Timestamp.now(tz="UTC")
        inicio_intervalo = agora.floor(f"{periodo}min")
        df = df[df.index < inicio_intervalo]

    if len(df) < 45:
        raise ValueError("Poucas velas completas para análise")

    df["ema20"] = df["close"].ewm(span=20, adjust=False).mean()
    df["ema40"] = df["close"].ewm(span=40, adjust=False).mean()
    df["rsi"] = calcular_rsi(df["close"])

    ema12 = df["close"].ewm(span=12, adjust=False).mean()
    ema26 = df["close"].ewm(span=26, adjust=False).mean()
    df["macd"] = ema12 - ema26
    df["macd_signal"] = df["macd"].ewm(
        span=9,
        adjust=False
    ).mean()

    ultima = df.iloc[-1]
    anterior = df.iloc[-2]

    pontos_compra = 0
    pontos_venda = 0

    if ultima["ema20"] > ultima["ema40"]:
        pontos_compra += 2
    elif ultima["ema20"] < ultima["ema40"]:
        pontos_venda += 2

    if ultima["macd"] > ultima["macd_signal"]:
        pontos_compra += 1
    elif ultima["macd"] < ultima["macd_signal"]:
        pontos_venda += 1

    if 50 <= ultima["rsi"] <= 68:
        pontos_compra += 1
    elif 32 <= ultima["rsi"] < 50:
        pontos_venda += 1

    if ultima["close"] > anterior["close"]:
        pontos_compra += 1
    elif ultima["close"] < anterior["close"]:
        pontos_venda += 1

    if pontos_compra > pontos_venda and pontos_compra >= 3:
        sinal = "COMPRA"
        forca = pontos_compra
    elif pontos_venda > pontos_compra and pontos_venda >= 3:
        sinal = "VENDA"
        forca = pontos_venda
    else:
        sinal = "AGUARDAR"
        forca = max(pontos_compra, pontos_venda)

    return {
        "Ativo": nome,
        "Par": par,
        "Sinal": sinal,
        "Força": forca,
        "RSI": round(float(ultima["rsi"]), 2),
        "Preço da última vela": float(ultima["close"]),
        "Horário da vela": ultima.name
    }


# =========================================================
# ESTADO DA SESSÃO
# =========================================================

if "sinais_monitorados" not in st.session_state:
    st.session_state.sinais_monitorados = []

if "ultimo_scanner" not in st.session_state:
    st.session_state.ultimo_scanner = []

if "historico_resultados" not in st.session_state:
    st.session_state.historico_resultados = []

if "contador_sinal" not in st.session_state:
    st.session_state.contador_sinal = 0


# =========================================================
# ESCOLHA DO PERÍODO
# =========================================================

st.subheader("1. Scanner de oportunidades")

periodo_escolhido = st.radio(
    "Escolha o período que deseja analisar:",
    ["M1", "M5", "M15"],
    horizontal=True
)

minutos = PERIODOS[periodo_escolhido]

st.caption(
    f"O scanner analisará os ativos somente no período {periodo_escolhido}."
)

if st.button("🔎 ANALISAR MERCADO", type="primary", use_container_width=True):

    resultados = []
    erros = []

    barra = st.progress(0)
    status = st.empty()

    total = len(ATIVOS)

    for i, (nome, par) in enumerate(ATIVOS.items()):
        status.write(f"Analisando {nome}...")

        try:
            resultado = analisar_ativo(nome, par, minutos)
            resultados.append(resultado)
        except Exception as erro:
            erros.append(f"{nome}: {erro}")

        barra.progress((i + 1) / total)

    status.empty()
    barra.empty()

    resultados.sort(
        key=lambda x: x["Força"],
        reverse=True
    )

    melhores = resultados[:3]

    st.session_state.ultimo_scanner = melhores

    # Registra os sinais sem apagar os anteriores
    for item in melhores:
        if item["Sinal"] not in ["COMPRA", "VENDA"]:
            continue

        st.session_state.contador_sinal += 1

        novo_sinal = {
            "ID": st.session_state.contador_sinal,
            "Ativo": item["Ativo"],
            "Par": item["Par"],
            "Período": periodo_escolhido,
            "Direção": item["Sinal"],
            "Força": item["Força"],
            "RSI": item["RSI"],
            "Entrada": None,
            "Preço atual": None,
            "Horário de entrada": None,
            "Vencimento": None,
            "Status": "AGUARDANDO ENTRADA",
            "Resultado": None
        }

        st.session_state.sinais_monitorados.append(novo_sinal)

    if erros:
        with st.expander("Avisos de consulta"):
            for erro in erros:
                st.write(erro)

    st.success("Análise concluída.")


# =========================================================
# RESULTADO DO SCANNER
# =========================================================

st.subheader("2. Melhores ativos encontrados")

if st.session_state.ultimo_scanner:

    tabela = pd.DataFrame(st.session_state.ultimo_scanner)

    tabela = tabela[
        ["Ativo", "Sinal", "Força", "RSI", "Preço da última vela"]
    ]

    st.dataframe(
        tabela,
        use_container_width=True,
        hide_index=True
    )

else:
    st.info("Clique em ANALISAR MERCADO para encontrar oportunidades.")


# =========================================================
# REGISTRO DE ENTRADA TEÓRICA
# =========================================================

st.divider()
st.subheader("3. Registrar entrada teórica")

st.write(
    "Quando decidir acompanhar um sinal, registre a entrada. "
    "O sistema usará o preço de mercado consultado nesse momento."
)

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

    if st.button("▶️ INICIAR ACOMPANHAMENTO", use_container_width=True):

        sinal_id = opcoes[escolha]
        sinal = next(
            s for s in st.session_state.sinais_monitorados
            if s["ID"] == sinal_id
        )

        try:
            precos = buscar_precos(list(ATIVOS.values()))
            preco = obter_preco(precos, sinal["Par"])

            if preco is None:
                st.error("Não foi possível localizar o preço desse ativo.")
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
                    f"Acompanhamento iniciado para {sinal['Ativo']}."
                )
                st.rerun()

        except Exception as erro:
            st.error(f"Erro ao consultar preço: {erro}")

else:
    st.info("Não há sinais aguardando entrada.")


# =========================================================
# MONITOR AUTOMÁTICO
# =========================================================

st.divider()
st.subheader("4. Monitoramento dos sinais")

st.caption(
    "O monitor atualiza a cada 5 segundos enquanto esta página estiver aberta."
)


@st.fragment(run_every="5s")
def monitorar_sinais():

    ativos_em_andamento = [
        s for s in st.session_state.sinais_monitorados
        if s["Status"] == "EM ACOMPANHAMENTO"
    ]

    if not ativos_em_andamento:
        st.info("Nenhum sinal está em acompanhamento neste momento.")
    else:
        try:
            pares = list(set(s["Par"] for s in ativos_em_andamento))
            precos = buscar_precos(pares)

            agora = datetime.now(timezone.utc)

            for sinal in ativos_em_andamento:
                preco = obter_preco(precos, sinal["Par"])

                if preco is None:
                    continue

                sinal["Preço atual"] = preco

                if agora >= sinal["Vencimento"]:

                    entrada = sinal["Entrada"]
                    direcao = sinal["Direção"]

                    if direcao == "COMPRA":
                        variacao = preco - entrada
                    else:
                        variacao = entrada - preco

                    percentual = (variacao / entrada) * 100

                    # Resultado direcional teórico
                    if percentual > 0:
                        resultado = "WIN"
                    elif percentual < 0:
                        resultado = "LOSS"
                    else:
                        resultado = "EMPATE"

                    sinal["Resultado"] = resultado
                    sinal["Variação (%)"] = round(percentual, 5)
                    sinal["Preço final"] = preco
                    sinal["Horário final"] = agora
                    sinal["Status"] = "FINALIZADO"

                    st.session_state.historico_resultados.append({
                        "ID": sinal["ID"],
                        "Ativo": sinal["Ativo"],
                        "Período": sinal["Período"],
                        "Direção": sinal["Direção"],
                        "Entrada": entrada,
                        "Saída": preco,
                        "Variação (%)": round(percentual, 5),
                        "Resultado": resultado
                    })

            ativos_em_andamento = [
                s for s in st.session_state.sinais_monitorados
                if s["Status"] == "EM ACOMPANHAMENTO"
            ]

            if ativos_em_andamento:
                linhas = []

                for sinal in ativos_em_andamento:
                    restante = max(
                        0,
                        int(
                            (
                                sinal["Vencimento"] - agora
                            ).total_seconds()
                        )
                    )

                    minutos_restantes = restante // 60
                    segundos_restantes = restante % 60

                    linhas.append({
                        "Ativo": sinal["Ativo"],
                        "Período": sinal["Período"],
                        "Direção": sinal["Direção"],
                        "Entrada": sinal["Entrada"],
                        "Preço atual": sinal["Preço atual"],
                        "Vencimento em": (
                            f"{minutos_restantes:02d}:"
                            f"{segundos_restantes:02d}"
                        )
                    })

                st.dataframe(
                    pd.DataFrame(linhas),
                    use_container_width=True,
                    hide_index=True
                )
            else:
                st.success("Todos os sinais acompanhados foram finalizados.")

        except Exception as erro:
            st.warning(f"Não foi possível atualizar os preços: {erro}")


monitorar_sinais()


# =========================================================
# HISTÓRICO
# =========================================================

st.divider()
st.subheader("5. Histórico de resultados")

if st.session_state.historico_resultados:

    historico = pd.DataFrame(
        st.session_state.historico_resultados
    )

    st.dataframe(
        historico,
        use_container_width=True,
        hide_index=True
    )

    total = len(historico)
    wins = len(historico[historico["Resultado"] == "WIN"])
    losses = len(historico[historico["Resultado"] == "LOSS"])
    empates = len(historico[historico["Resultado"] == "EMPATE"])

    taxa = (wins / total * 100) if total else 0

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("Total", total)
    c2.metric("WIN", wins)
    c3.metric("LOSS", losses)
    c4.metric("Taxa de WIN", f"{taxa:.1f}%")

else:
    st.info("Ainda não existem resultados finalizados.")


# =========================================================
# AVISOS
# =========================================================

st.divider()

st.caption(
    "ATENÇÃO: os dados são obtidos da Kraken e representam mercado "
    "de criptomoedas. Não são cotações OTC de corretoras de opções "
    "binárias. Os resultados são simulações direcionais, não operações "
    "executadas em uma corretora. O preço final é o primeiro preço "
    "consultado após o vencimento, não necessariamente o preço exato "
    "no segundo do vencimento. Não há garantia de acerto."
)

st.caption(
    "Os sinais e o histórico ficam guardados na sessão atual. "
    "Ao fechar a página, perder a sessão ou reiniciar o aplicativo, "
    "esses registros podem ser perdidos."
)
