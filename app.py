
import streamlit as st
import pandas as pd
import numpy as np
import requests
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# =========================================================
# KE AI TRADING v6.0
# Monitoramento automático dos 3 melhores ativos
# =========================================================

st.set_page_config(
    page_title="KE AI TRADING",
    page_icon="📊",
    layout="centered"
)

st.markdown("""
<style>
.block-container {
    max-width: 720px !important;
    padding: 1rem 0.65rem 2rem 0.65rem !important;
}
div[data-testid="stVerticalBlock"] {
    gap: 0.55rem;
}
div[data-testid="stMetric"] {
    background: rgba(128,128,128,0.08);
    border: 1px solid rgba(128,128,128,0.18);
    border-radius: 12px;
    padding: 8px;
}
div.stButton > button {
    width: 100%;
    border-radius: 10px;
    min-height: 42px;
}
</style>
""", unsafe_allow_html=True)

st.title("📊 KE AI TRADING")
st.caption("Versão 6.0 | Scanner + confirmação + monitor automático")

BASE_URL = "https://api.kraken.com/0/public"
FUSO = ZoneInfo("America/Sao_Paulo")

ATIVOS = {
    "BTC/USD": "XBTUSD",
    "ETH/USD": "ETHUSD",
    "SOL/USD": "SOLUSD",
    "XRP/USD": "XRPUSD",
    "ADA/USD": "ADAUSD",
    "DOGE/USD": "XDGUSD",
    "LTC/USD": "LTCUSD",
    "LINK/USD": "LINKUSD"
}

PERIODOS = {
    "M1": 1,
    "M5": 5,
    "M15": 15
}

INTERVALO_ATUALIZACAO = 5
INTERVALO_CONSULTA_ATIVO = 8
TOLERANCIA_ENTRADA_SEGUNDOS = 10


# =========================================================
# FUNÇÕES DE DATA E HORA
# =========================================================

def agora_utc():
    return datetime.now(timezone.utc)


def horario_br(data):
    if data is None:
        return "--:--:--"

    return data.astimezone(FUSO).strftime("%H:%M:%S")


def converter_horario(data):
    if isinstance(data, pd.Timestamp):
        return data.to_pydatetime()

    return data


def segundos_restantes(data):
    if data is None:
        return 0

    return max(
        0,
        int((data - agora_utc()).total_seconds())
    )


# =========================================================
# CONSULTA À KRAKEN
# =========================================================

def buscar_candles(par):
    resposta = requests.get(
        f"{BASE_URL}/OHLC",
        params={
            "pair": par,
            "interval": 1
        },
        timeout=12
    )

    resposta.raise_for_status()
    dados = resposta.json()

    if dados.get("error"):
        raise ValueError(str(dados["error"]))

    resultado = dados["result"]
    chave = next(
        k for k in resultado
        if k != "last"
    )

    df = pd.DataFrame(
        resultado[chave],
        columns=[
            "time",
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
        "open",
        "high",
        "low",
        "close",
        "volume"
    ]:
        df[coluna] = pd.to_numeric(
            df[coluna],
            errors="coerce"
        )

    df["time"] = pd.to_datetime(
        pd.to_numeric(df["time"]),
        unit="s",
        utc=True
    )

    df = df.set_index("time")

    df = df[
        ["open", "high", "low", "close", "volume"]
    ].dropna()

    if len(df) < 60:
        raise ValueError("Histórico insuficiente")

    # A última linha representa a vela M1 em formação.
    preco_atual = float(df.iloc[-1]["close"])

    # Indicadores utilizam somente velas fechadas.
    fechadas = df.iloc[:-1].copy()

    return fechadas, preco_atual


# =========================================================
# CONSTRUÇÃO DOS TIMEFRAMES
# =========================================================

def preparar_timeframe(df, minutos):
    if minutos == 1:
        return df.copy()

    periodo = f"{minutos}min"

    agrupado = df.resample(
        periodo,
        label="left",
        closed="left"
    ).agg({
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum"
    }).dropna()

    agora = pd.Timestamp.now(tz="UTC")
    inicio_bloco_atual = agora.floor(periodo)

    # Retira qualquer bloco que ainda não terminou.
    agrupado = agrupado[
        agrupado.index < inicio_bloco_atual
    ]

    return agrupado


# =========================================================
# INDICADOR RSI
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

    return (
        100 - 100 / (1 + rs)
    ).fillna(50)


# =========================================================
# IDENTIFICAÇÃO DOS PADRÕES DE VELAS
# =========================================================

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
        return "Vela indefinida", "Neutra"

    pavio_sup = maxima - max(abertura, fechamento)
    pavio_inf = min(abertura, fechamento) - minima

    corpo_rel = corpo / amplitude
    sup_rel = pavio_sup / amplitude
    inf_rel = pavio_inf / amplitude

    alta = fechamento > abertura
    baixa = fechamento < abertura

    ant_abertura = float(anterior["open"])
    ant_fechamento = float(anterior["close"])

    ant_alta = ant_fechamento > ant_abertura
    ant_baixa = ant_fechamento < ant_abertura

    if (
        alta
        and ant_baixa
        and abertura <= ant_fechamento
        and fechamento >= ant_abertura
        and corpo > abs(ant_fechamento - ant_abertura)
    ):
        return "Engolfo de alta", "Altista"

    if (
        baixa
        and ant_alta
        and abertura >= ant_fechamento
        and fechamento <= ant_abertura
        and corpo > abs(ant_fechamento - ant_abertura)
    ):
        return "Engolfo de baixa", "Baixista"

    if corpo_rel <= 0.10:
        return "Doji", "Indefinida"

    if (
        inf_rel >= 0.55
        and sup_rel <= 0.15
        and corpo_rel <= 0.35
    ):
        return "Martelo", "Possível alta"

    if (
        sup_rel >= 0.55
        and inf_rel <= 0.15
        and corpo_rel <= 0.35
    ):
        return "Estrela cadente", "Possível baixa"

    if (
        ant_baixa
        and alta
        and abertura > ant_fechamento
        and fechamento < ant_abertura
    ):
        return "Harami de alta", "Possível alta"

    if (
        ant_alta
        and baixa
        and abertura < ant_fechamento
        and fechamento > ant_abertura
    ):
        return "Harami de baixa", "Possível baixa"

    if corpo_rel >= 0.85 and alta:
        return "Marubozu de alta", "Altista"

    if corpo_rel >= 0.85 and baixa:
        return "Marubozu de baixa", "Baixista"

    if alta:
        return "Vela de alta", "Altista"

    if baixa:
        return "Vela de baixa", "Baixista"

    return "Vela neutra", "Neutra"


# =========================================================
# ANÁLISE TÉCNICA
# =========================================================

def analisar_ativo(nome, par, minutos):
    df_m1, preco_atual = buscar_candles(par)

    df = preparar_timeframe(
        df_m1,
        minutos
    )

    if len(df) < 45:
        raise ValueError("Poucas velas completas")

    df["ema20"] = df["close"].ewm(
        span=20,
        adjust=False
    ).mean()

    df["ema40"] = df["close"].ewm(
        span=40,
        adjust=False
    ).mean()

    df["rsi"] = calcular_rsi(
        df["close"]
    )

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

    ultima = df.iloc[-1]
    anterior = df.iloc[-2]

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

    if ultima["close"] > anterior["close"]:
        compra += 1
    elif ultima["close"] < anterior["close"]:
        venda += 1

    padrao, direcao_vela = identificar_vela(df)

    if padrao in [
        "Engolfo de alta",
        "Marubozu de alta"
    ]:
        compra += 1

    elif padrao in [
        "Engolfo de baixa",
        "Marubozu de baixa"
    ]:
        venda += 1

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
        "ativo": nome,
        "par": par,
        "sinal": sinal,
        "forca": int(forca),
        "compra": int(compra),
        "venda": int(venda),
        "rsi": round(float(ultima["rsi"]), 2),
        "preco": preco_atual,
        "fechamento": float(ultima["close"]),
        "padrao": padrao,
        "direcao_vela": direcao_vela,
        "hora_vela": converter_horario(ultima.name)
    }


# =========================================================
# PRÓXIMO HORÁRIO DE ENTRADA
# =========================================================

def calcular_horario_entrada(hora_vela, minutos):
    # O horário-alvo é a abertura imediatamente posterior
    # à vela fechada que gerou o sinal.
    return hora_vela + timedelta(minutes=minutos)


# =========================================================
# ESTADO DA SESSÃO
# =========================================================

if "monitor" not in st.session_state:
    st.session_state.monitor = []

if "historico" not in st.session_state:
    st.session_state.historico = []

if "contador_id" not in st.session_state:
    st.session_state.contador_id = 0

if "periodo_monitor" not in st.session_state:
    st.session_state.periodo_monitor = "M1"

if "ultima_analise" not in st.session_state:
    st.session_state.ultima_analise = None


# =========================================================
# SCANNER DE OPORTUNIDADES
# =========================================================

st.subheader("1. Scanner de oportunidades")

periodo = st.radio(
    "Escolha o período:",
    ["M1", "M5", "M15"],
    horizontal=True
)

minutos = PERIODOS[periodo]

if st.button(
    "🔎 ANALISAR MERCADO E SELECIONAR TOP 3",
    type="primary",
    use_container_width=True
):
    resultados = []
    erros = []

    barra = st.progress(0)
    mensagem = st.empty()

    for i, (nome, par) in enumerate(ATIVOS.items()):
        mensagem.write(f"Analisando {nome}...")

        try:
            resultado = analisar_ativo(
                nome,
                par,
                minutos
            )

            resultados.append(resultado)

        except Exception as erro:
            erros.append(f"{nome}: {erro}")

        barra.progress((i + 1) / len(ATIVOS))

        # Pequena pausa para evitar excesso de consultas.
        time.sleep(0.25)

    barra.empty()
    mensagem.empty()

    resultados.sort(
        key=lambda x: (
            x["forca"],
            abs(x["compra"] - x["venda"])
        ),
        reverse=True
    )

    melhores = resultados[:3]

    st.session_state.monitor = []
    st.session_state.periodo_monitor = periodo
    st.session_state.ultima_analise = agora_utc()

    for item in melhores:
        st.session_state.contador_id += 1

        st.session_state.monitor.append({
            "id": st.session_state.contador_id,
            "ativo": item["ativo"],
            "par": item["par"],
            "periodo": periodo,
            "minutos": minutos,
            "direcao": item["sinal"],
            "forca": item["forca"],
            "rsi": item["rsi"],
            "padrao": item["padrao"],
            "direcao_vela": item["direcao_vela"],
            "preco": item["preco"],
            "status": "AGUARDAR",
            "mensagem": "Aguardando leitura de confirmação",
            "entrada_programada": None,
            "hora_vela_sinal": None,
            "ultima_vela_processada": None,
            "entrada": None,
            "preco_entrada": None,
            "vencimento": None,
            "ultimo_poll": 0,
            "resultado": None,
            "preco_final": None
        })

    if erros:
        with st.expander("Avisos da consulta"):
            for erro in erros:
                st.write(erro)

    st.success(
        f"{len(melhores)} ativos selecionados. "
        "Acompanhamento automático iniciado."
    )

    st.rerun()


# =========================================================
# MOTOR DE ACOMPANHAMENTO DE CADA ATIVO
# =========================================================

def atualizar_sinal(item):
    agora = agora_utc()
    minutos = item["minutos"]

    analise = analisar_ativo(
        item["ativo"],
        item["par"],
        minutos
    )

    item["preco"] = analise["preco"]
    item["rsi"] = analise["rsi"]
    item["padrao"] = analise["padrao"]
    item["direcao_vela"] = analise["direcao_vela"]
    item["forca"] = analise["forca"]

    sinal_atual = analise["sinal"]
    hora_vela = analise["hora_vela"]

    # -----------------------------------------------------
    # SINAL JÁ EM OPERAÇÃO
    # -----------------------------------------------------

    if item["status"] == "EM OPERAÇÃO":
        if agora >= item["vencimento"]:
            entrada = item["preco_entrada"]
            saida = item["preco"]

            if entrada <= 0:
                item["status"] = "FINALIZADO"
                item["resultado"] = "SEM DADOS"
                item["mensagem"] = "Preço de entrada inválido."
                return

            if item["direcao"] == "COMPRA":
                variacao = (saida - entrada) / entrada * 100
            else:
                variacao = (entrada - saida) / entrada * 100

            if variacao > 0:
                resultado = "WIN"
            elif variacao < 0:
                resultado = "LOSS"
            else:
                resultado = "EMPATE"

            item["resultado"] = resultado
            item["preco_final"] = saida
            item["variacao"] = round(variacao, 5)
            item["status"] = "FINALIZADO"
            item["mensagem"] = "Leitura finalizada."

            st.session_state.historico.append({
                "ativo": item["ativo"],
                "periodo": item["periodo"],
                "direcao": item["direcao"],
                "entrada": entrada,
                "saida": saida,
                "variacao": round(variacao, 5),
                "resultado": resultado,
                "horario": horario_br(agora)
            })

        return

    # -----------------------------------------------------
    # NÃO REABRE SINAIS FINALIZADOS
    # -----------------------------------------------------

    if item["status"] == "FINALIZADO":
        return

    # -----------------------------------------------------
    # SINAL JÁ PROGRAMADO
    # -----------------------------------------------------

    if item["status"] == "ENTRADA PROGRAMADA":
        if sinal_atual != item["direcao"]:
            item["status"] = "AGUARDAR"
            item["mensagem"] = (
                "Confirmação mudou. "
                "Oportunidade cancelada; nova leitura em andamento."
            )
            item["entrada_programada"] = None
            item["hora_vela_sinal"] = None
            item["ultima_vela_processada"] = hora_vela
            return

        # Não aceita uma vela diferente da que originou o sinal.
        if hora_vela != item["hora_vela_sinal"]:
            item["status"] = "AGUARDAR"
            item["mensagem"] = (
                "Nova vela fechada. Reiniciando a confirmação."
            )
            item["entrada_programada"] = None
            item["hora_vela_sinal"] = None
            item["ultima_vela_processada"] = hora_vela
            return

        programada = item["entrada_programada"]
        atraso = (agora - programada).total_seconds()

        if atraso < 0:
            item["mensagem"] = "Aguardando a abertura programada."
            return

        if atraso > TOLERANCIA_ENTRADA_SEGUNDOS:
            item["status"] = "AGUARDAR"
            item["mensagem"] = (
                "ENTRADA PERDIDA. Horário passou; "
                "não entrar atrasado. Aguardando novo sinal."
            )
            item["ultima_vela_processada"] = hora_vela
            item["entrada_programada"] = None
            item["hora_vela_sinal"] = None
            return

        # Revalidação final da direção.
        if sinal_atual != item["direcao"]:
            item["status"] = "AGUARDAR"
            item["mensagem"] = (
                "Confirmação não permaneceu válida. "
                "Aguardando nova oportunidade."
            )
            item["ultima_vela_processada"] = hora_vela
            item["entrada_programada"] = None
            item["hora_vela_sinal"] = None
            return

        # Registra a referência de entrada.
        item["entrada"] = agora
        item["preco_entrada"] = item["preco"]
        item["vencimento"] = (
            programada + timedelta(minutes=minutos)
        )
        item["status"] = "EM OPERAÇÃO"
        item["mensagem"] = (
            "Entrada confirmada pelo sistema. "
            "Acompanhando até o fim do período."
        )
        return

    # -----------------------------------------------------
    # AGUARDANDO UM NOVO SINAL
    # -----------------------------------------------------

    if item["status"] == "AGUARDAR":
        if hora_vela == item["ultima_vela_processada"]:
            return

        if sinal_atual not in ["COMPRA", "VENDA"]:
            item["direcao"] = "AGUARDAR"
            item["mensagem"] = (
                "Sem confirmação suficiente. "
                "Analisando a próxima vela."
            )
            item["ultima_vela_processada"] = hora_vela
            return

        programada = calcular_horario_entrada(
            hora_vela,
            minutos
        )

        atraso = (agora - programada).total_seconds()

        # Se a abertura seguinte já passou, não sugere entrada atrasada.
        if atraso > TOLERANCIA_ENTRADA_SEGUNDOS:
            item["direcao"] = sinal_atual
            item["status"] = "AGUARDAR"
            item["mensagem"] = (
                "O horário da próxima abertura já passou. "
                "Esperando uma nova vela fechada."
            )
            item["ultima_vela_processada"] = hora_vela
            return

        item["direcao"] = sinal_atual
        item["entrada_programada"] = programada
        item["hora_vela_sinal"] = hora_vela
        item["status"] = "ENTRADA PROGRAMADA"
        item["mensagem"] = (
            "Sinal identificado em vela fechada. "
            "Aguardando a abertura programada."
        )

        return


# =========================================================
# MONITOR VISUAL
# =========================================================

st.divider()
st.subheader("2. Acompanhamento automático")

st.caption(
    "Os três ativos selecionados são acompanhados automaticamente. "
    "O monitor consulta cada ativo em intervalos de aproximadamente "
    "8 segundos enquanto a página estiver aberta."
)


@st.fragment(run_every=f"{INTERVALO_ATUALIZACAO}s")
def monitor_automatico():

    if not st.session_state.monitor:
        st.info(
            "Clique em ANALISAR MERCADO para selecionar os três ativos."
        )
        return

    for item in st.session_state.monitor:

        if item["status"] == "FINALIZADO":
            continue

        if (
            time.time() - item["ultimo_poll"]
            >= INTERVALO_CONSULTA_ATIVO
        ):
            try:
                atualizar_sinal(item)
                item["ultimo_poll"] = time.time()

            except Exception as erro:
                item["mensagem"] = (
                    f"Falha na consulta. Nova tentativa automática: {erro}"
                )

    for item in st.session_state.monitor:

        with st.container(border=True):

            topo = st.columns([2, 1])

            topo[0].markdown(f"### {item['ativo']}")
            topo[1].markdown(f"**{item['periodo']}**")

            status = item["status"]

            if status == "ENTRADA PROGRAMADA":
                st.info(
                    f"⏳ ENTRADA PROGRAMADA — {item['direcao']}"
                )

            elif status == "EM OPERAÇÃO":
                st.success(
                    f"🟢 EM OPERAÇÃO — {item['direcao']}"
                )

            elif status == "FINALIZADO":
                if item["resultado"] == "WIN":
                    st.success("WIN — leitura finalizada")
                elif item["resultado"] == "LOSS":
                    st.error("LOSS — leitura finalizada")
                else:
                    st.warning(
                        f"Resultado: {item['resultado']}"
                    )

            else:
                st.warning("AGUARDAR — buscando confirmação")

            c1, c2 = st.columns(2)

            c1.metric(
                "Preço atual",
                f"{item['preco']:.8f}"
            )

            c2.metric(
                "Força do sinal",
                item["forca"]
            )

            c3, c4 = st.columns(2)

            c3.markdown(f"**RSI:** {item['rsi']}")
            c4.markdown(
                f"**Direção da vela:** {item['direcao_vela']}"
            )

            st.markdown(
                f"**Padrão identificado:** {item['padrao']}"
            )

            if item["status"] == "ENTRADA PROGRAMADA":
                programada = item["entrada_programada"]

                st.markdown(
                    f"**Horário de entrada:** "
                    f"{horario_br(programada)} — Brasília"
                )

                restante = segundos_restantes(programada)

                st.info(
                    f"⏱️ Tempo até a abertura: "
                    f"{restante // 60:02d}:{restante % 60:02d}"
                )

            if item["status"] == "EM OPERAÇÃO":
                st.markdown(
                    f"**Entrada registrada:** "
                    f"{horario_br(item['entrada'])} — Brasília"
                )

                st.markdown(
                    f"**Preço de referência da entrada:** "
                    f"{item['preco_entrada']:.8f}"
                )

                st.markdown(
                    f"**Horário previsto de finalização:** "
                    f"{horario_br(item['vencimento'])} — Brasília"
                )

                restante = segundos_restantes(item["vencimento"])

                st.info(
                    f"⏱️ Tempo restante: "
                    f"{restante // 60:02d}:{restante % 60:02d}"
                )

            if item["status"] == "FINALIZADO":
                if item.get("preco_final") is not None:
                    st.markdown(
                        f"**Preço final:** {item['preco_final']:.8f}"
                    )

                if item.get("variacao") is not None:
                    st.markdown(
                        f"**Variação teórica:** "
                        f"{item['variacao']:.5f}%"
                    )

            st.caption(item["mensagem"])


monitor_automatico()


# =========================================================
# HISTÓRICO
# =========================================================

st.divider()
st.subheader("3. Histórico de resultados")

if st.session_state.historico:

    historico = st.session_state.historico

    total = len(historico)

    wins = sum(
        1 for x in historico
        if x["resultado"] == "WIN"
    )

    losses = sum(
        1 for x in historico
        if x["resultado"] == "LOSS"
    )

    empates = sum(
        1 for x in historico
        if x["resultado"] == "EMPATE"
    )

    taxa = wins / total * 100 if total else 0

    st.markdown(
        f"**Operações:** {total} · "
        f"**WIN:** {wins} · "
        f"**LOSS:** {losses} · "
        f"**EMPATE:** {empates}"
    )

    st.metric(
        "Taxa de WIN teórica",
        f"{taxa:.1f}%"
    )

    for item in reversed(historico):

        with st.container(border=True):

            topo = st.columns([2, 1])

            topo[0].markdown(
                f"**{item['ativo']} · {item['periodo']}**"
            )

            if item["resultado"] == "WIN":
                topo[1].success("WIN")
            elif item["resultado"] == "LOSS":
                topo[1].error("LOSS")
            else:
                topo[1].warning("EMPATE")

            st.caption(
                f"{item['direcao']} · "
                f"Entrada: {item['entrada']:.8f} · "
                f"Saída: {item['saida']:.8f}"
            )

            st.caption(
                f"Variação: {item['variacao']:.5f}% · "
                f"Horário: {item['horario']}"
            )

else:
    st.info("Nenhum resultado finalizado nesta sessão.")


# =========================================================
# AVISOS E LIMITAÇÕES
# =========================================================

st.divider()

st.warning(
    "A fonte de dados é a Kraken, mercado de criptomoedas. "
    "Não são cotações OTC da sua corretora."
)

st.caption(
    "O horário programado é calculado a partir da última vela fechada. "
    "A API, a conexão e a corretora podem apresentar atrasos. "
    "O sistema não garante execução no segundo indicado."
)

st.caption(
    "Os resultados WIN/LOSS são simulações pela variação de preço. "
    "Não consideram payout, spread, slippage, latência ou regras "
    "da corretora."
)

st.caption(
    "O aplicativo não envia ordens de compra ou venda. "
    "O acompanhamento depende de a página permanecer aberta."
)

st.caption(
    "Sinais e histórico ficam na sessão atual e podem ser perdidos "
    "ao reiniciar o aplicativo."
)
