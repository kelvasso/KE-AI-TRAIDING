import streamlit as st
import pandas as pd
import numpy as np
import requests
import websocket
import threading
import json
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

# ============================================================
# KE AI TRADING 7.5
# Leitura de estrutura + padrões + acompanhamento persistente
# Dados: Kraken spot (não OTC). Apenas simulação, sem ordens.
# ============================================================

st.set_page_config(page_title="KE AI TRADING", page_icon="📊", layout="centered")

st.markdown("""
<style>
.block-container {max-width: 760px !important; padding: 1rem .65rem 2rem !important;}
div.stButton > button {width:100%; min-height:42px; border-radius:10px;}
</style>
""", unsafe_allow_html=True)

st.title("📊 KE AI TRADING")
st.caption("Versão 7.5 | Previsão ao vivo, cronômetro corrigido e WIN/LOSS em tempo real")

BASE_URL = "https://api.kraken.com/0/public"
WS_URL = "wss://ws.kraken.com/v2"
FUSO = ZoneInfo("America/Sao_Paulo")

ATIVOS = {
    "BTC/USD": "XBTUSD", "ETH/USD": "ETHUSD", "SOL/USD": "SOLUSD",
    "XRP/USD": "XRPUSD", "ADA/USD": "ADAUSD", "DOGE/USD": "XDGUSD",
    "LTC/USD": "LTCUSD", "LINK/USD": "LINKUSD"
}
PERIODOS = {"M1": 1, "M5": 5, "M15": 15}
MAX_TICK_AGE = 8.0
JANELA_ARMAR_MIN = 2.0
JANELA_ARMAR_MAX = 8.0

# -------------------- Estado persistente do WebSocket --------------------
@st.cache_resource
def websocket_state():
    return {
        "cache": {}, "lock": threading.Lock(),
        "status": {"connected": False, "message": "Iniciando"},
        "thread": None
    }

WS_STATE = websocket_state()
WS_CACHE = WS_STATE["cache"]
WS_LOCK = WS_STATE["lock"]
WS_STATUS = WS_STATE["status"]

def ws_message(ws, message):
    try:
        data = json.loads(message)
        if data.get("channel") != "trade":
            return
        for trade in data.get("data", []):
            symbol = trade.get("symbol")
            stamp = datetime.fromisoformat(trade["timestamp"].replace("Z", "+00:00"))
            tick = {"price": float(trade["price"]), "time": stamp}
            with WS_LOCK:
                WS_CACHE[symbol] = tick
    except Exception:
        pass

def ws_loop():
    def on_open(ws):
        WS_STATUS["connected"] = True
        WS_STATUS["message"] = "Conectado"
        ws.send(json.dumps({
            "method": "subscribe",
            "params": {"channel": "trade", "symbol": list(ATIVOS.keys()), "snapshot": True}
        }))
    def on_close(ws, code, reason):
        WS_STATUS["connected"] = False
        WS_STATUS["message"] = "Conexão encerrada"
    def on_error(ws, error):
        WS_STATUS["connected"] = False
        WS_STATUS["message"] = str(error)[:140]
    while True:
        try:
            app = websocket.WebSocketApp(
                WS_URL, on_open=on_open, on_message=ws_message,
                on_close=on_close, on_error=on_error
            )
            app.run_forever(ping_interval=20, ping_timeout=10)
        except Exception as e:
            WS_STATUS["connected"] = False
            WS_STATUS["message"] = str(e)[:140]
        time.sleep(3)

if WS_STATE["thread"] is None or not WS_STATE["thread"].is_alive():
    WS_STATE["thread"] = threading.Thread(target=ws_loop, daemon=True)
    WS_STATE["thread"].start()

def get_tick(symbol):
    with WS_LOCK:
        tick = WS_CACHE.get(symbol)
        connected = WS_STATUS["connected"]
        message = WS_STATUS["message"]
    return tick, connected, message

def utcnow():
    return datetime.now(timezone.utc)

def br_time(dt):
    if dt is None:
        return "--:--:--"
    return dt.astimezone(FUSO).strftime("%d/%m %H:%M:%S")

def tick_age(tick):
    if tick is None:
        return 999999
    return max(0.0, (utcnow() - tick["time"]).total_seconds())

def period_start(dt, minutes):
    return pd.Timestamp(dt).floor(f"{minutes}min").to_pydatetime()


def candle_close_time(dt, minutes):
    """Próximo limite exato do timeframe, calculado pelo relógio UTC."""
    duration = int(minutes) * 60
    next_epoch = (int(dt.timestamp()) // duration + 1) * duration
    return datetime.fromtimestamp(next_epoch, tz=timezone.utc)

def seconds_remaining(target, now=None):
    now = now or utcnow()
    return max(0, int(np.ceil((target - now).total_seconds())))

# -------------------- Histórico e candles --------------------
@st.cache_data(ttl=20, show_spinner=False)
def fetch_ohlc(pair):
    response = requests.get(
        f"{BASE_URL}/OHLC", params={"pair": pair, "interval": 1}, timeout=12
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("error"):
        raise RuntimeError(str(payload["error"]))
    result = payload["result"]
    key = next(k for k in result if k != "last")
    df = pd.DataFrame(result[key], columns=[
        "time", "open", "high", "low", "close", "vwap", "volume", "count"
    ])
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["time"] = pd.to_datetime(pd.to_numeric(df["time"]), unit="s", utc=True)
    df = df.set_index("time")[["open", "high", "low", "close", "volume"]].dropna()
    return df.tail(720)

def update_m1_with_tick(df, symbol):
    tick, connected, message = get_tick(symbol)
    if tick is None:
        return df.copy(), None, False, message
    out = df.copy()
    now_minute = pd.Timestamp(utcnow()).floor("min")
    last = out.index[-1]
    last_close = float(out.iloc[-1]["close"])
    while last < now_minute:
        last = last + pd.Timedelta(minutes=1)
        out.loc[last] = {
            "open": last_close, "high": last_close, "low": last_close,
            "close": last_close, "volume": 0.0
        }
    idx = out.index[-1]
    price = float(tick["price"])
    out.loc[idx, "high"] = max(float(out.loc[idx, "high"]), price)
    out.loc[idx, "low"] = min(float(out.loc[idx, "low"]), price)
    out.loc[idx, "close"] = price
    fresh = connected and tick_age(tick) <= MAX_TICK_AGE
    return out.tail(720), price, fresh, message

def build_timeframe(m1, minutes):
    if minutes == 1:
        grouped = m1.copy()
    else:
        grouped = m1.resample(f"{minutes}min", label="left", closed="left").agg({
            "open": "first", "high": "max", "low": "min",
            "close": "last", "volume": "sum"
        }).dropna()
    # Nunca usar a vela ainda em formação para a previsão.
    current_bucket = period_start(utcnow(), minutes)
    grouped = grouped[grouped.index < pd.Timestamp(current_bucket)]
    return grouped.dropna()

# -------------------- Indicadores e padrões --------------------
def rsi(series, length=14):
    delta = series.diff()
    up = delta.clip(lower=0).ewm(alpha=1/length, adjust=False, min_periods=length).mean()
    down = (-delta.clip(upper=0)).ewm(alpha=1/length, adjust=False, min_periods=length).mean()
    rs = up / down.replace(0, np.nan)
    return (100 - 100/(1+rs)).fillna(50)

def candle_shape(row):
    o, h, l, c = map(float, (row.open, row.high, row.low, row.close))
    span = max(h-l, 1e-12)
    body = abs(c-o)
    upper = h-max(o,c)
    lower = min(o,c)-l
    return body/span, upper/span, lower/span

def detect_candles(df):
    if len(df) < 3:
        return "Histórico curto", "NEUTRO", 0
    a, b, c = df.iloc[-1], df.iloc[-2], df.iloc[-3]
    body, upper, lower = candle_shape(a)
    bbody, _, _ = candle_shape(b)
    bullish = a.close > a.open
    bearish = a.close < a.open
    prev_bull = b.close > b.open
    prev_bear = b.close < b.open
    name, direction, weight = "Sem padrão forte", "NEUTRO", 0

    if bullish and prev_bear and a.open <= b.close and a.close >= b.open:
        name, direction, weight = "Engolfo de alta", "ALTA", 3
    elif bearish and prev_bull and a.open >= b.close and a.close <= b.open:
        name, direction, weight = "Engolfo de baixa", "BAIXA", 3
    elif body < .12 and lower > .62 and upper < .12:
        name, direction, weight = "Doji libélula", "ALTA", 2
    elif body < .12 and upper > .62 and lower < .12:
        name, direction, weight = "Doji lápide", "BAIXA", 2
    elif lower > .55 and upper < .18 and body < .35:
        name, direction, weight = "Martelo / rejeição inferior", "ALTA", 2
    elif upper > .55 and lower < .18 and body < .35:
        name, direction, weight = "Estrela cadente / rejeição superior", "BAIXA", 2
    elif len(df) >= 3 and all(df.close.iloc[-i] > df.open.iloc[-i] for i in (1,2,3)) and df.close.iloc[-1] > df.close.iloc[-2] > df.close.iloc[-3]:
        name, direction, weight = "Três soldados brancos", "ALTA", 3
    elif len(df) >= 3 and all(df.close.iloc[-i] < df.open.iloc[-i] for i in (1,2,3)) and df.close.iloc[-1] < df.close.iloc[-2] < df.close.iloc[-3]:
        name, direction, weight = "Três corvos negros", "BAIXA", 3
    elif len(df) >= 3 and bearish and bbody < .25 and c.close < c.open and a.close > (c.open+c.close)/2:
        name, direction, weight = "Possível estrela da manhã", "ALTA", 2
    elif len(df) >= 3 and bullish and bbody < .25 and c.close > c.open and a.close < (c.open+c.close)/2:
        name, direction, weight = "Possível estrela da noite", "BAIXA", 2
    elif body > .82 and bullish:
        name, direction, weight = "Marubozu de alta", "ALTA", 2
    elif body > .82 and bearish:
        name, direction, weight = "Marubozu de baixa", "BAIXA", 2
    return name, direction, weight

def market_structure(df):
    # Compara topos/fundos recentes; aproximação algorítmica, não desenho manual.
    recent = df.tail(12)
    highs = recent.high.to_numpy()
    lows = recent.low.to_numpy()
    if len(recent) < 8:
        return "Dados insuficientes", 0
    high_slope = np.polyfit(np.arange(len(highs)), highs, 1)[0] / max(abs(np.mean(highs)), 1e-12)
    low_slope = np.polyfit(np.arange(len(lows)), lows, 1)[0] / max(abs(np.mean(lows)), 1e-12)
    close_change = (recent.close.iloc[-1] / recent.close.iloc[0]) - 1
    if high_slope > 0.00015 and low_slope > 0.00010 and close_change > 0.001:
        return "Tendência de alta (topos/fundos ascendentes)", 2
    if high_slope < -0.00015 and low_slope < -0.00010 and close_change < -0.001:
        return "Tendência de baixa (topos/fundos descendentes)", -2
    band = (recent.high.max()-recent.low.min()) / max(recent.close.mean(), 1e-12)
    if abs(close_change) < 0.003 and band < 0.025:
        return "Movimento lateral", 0
    if close_change > 0:
        return "Pressão de alta ainda sem estrutura clara", 1
    if close_change < 0:
        return "Pressão de baixa ainda sem estrutura clara", -1
    return "Mercado indefinido", 0

def analyze(df):
    if len(df) < 45:
        raise ValueError("Histórico insuficiente de velas fechadas")
    x = df.copy()
    x["ema20"] = x.close.ewm(span=20, adjust=False).mean()
    x["ema40"] = x.close.ewm(span=40, adjust=False).mean()
    x["rsi"] = rsi(x.close)
    macd = x.close.ewm(span=12, adjust=False).mean() - x.close.ewm(span=26, adjust=False).mean()
    signal = macd.ewm(span=9, adjust=False).mean()
    last, prev = x.iloc[-1], x.iloc[-2]

    structure, structure_score = market_structure(x)
    pattern, pattern_dir, pattern_score = detect_candles(x)
    buy = 0
    sell = 0
    reasons = []

    if structure_score > 0:
        buy += structure_score; reasons.append("Estrutura favorece alta")
    elif structure_score < 0:
        sell += abs(structure_score); reasons.append("Estrutura favorece baixa")

    if last.ema20 > last.ema40 and last.close > last.ema20:
        buy += 2; reasons.append("EMA20 acima da EMA40 e preço acima da EMA20")
    elif last.ema20 < last.ema40 and last.close < last.ema20:
        sell += 2; reasons.append("EMA20 abaixo da EMA40 e preço abaixo da EMA20")

    if macd.iloc[-1] > signal.iloc[-1] and macd.iloc[-1] > macd.iloc[-2]:
        buy += 1; reasons.append("MACD favorece alta")
    elif macd.iloc[-1] < signal.iloc[-1] and macd.iloc[-1] < macd.iloc[-2]:
        sell += 1; reasons.append("MACD favorece baixa")

    if 50 <= last.rsi <= 68:
        buy += 1; reasons.append("RSI em faixa de impulso comprador")
    elif 32 <= last.rsi < 50:
        sell += 1; reasons.append("RSI em faixa de impulso vendedor")

    if pattern_dir == "ALTA":
        buy += pattern_score; reasons.append(pattern)
    elif pattern_dir == "BAIXA":
        sell += pattern_score; reasons.append(pattern)

    # Proximidade de suporte/resistência com máximas/mínimas recentes.
    window = x.tail(20)
    support = float(window.low.min())
    resistance = float(window.high.max())
    price = float(last.close)
    dist_support = (price-support)/max(price, 1e-12)
    dist_resistance = (resistance-price)/max(price, 1e-12)
    if dist_support < 0.0025 and last.close > last.open:
        buy += 1; reasons.append("Reação próxima do suporte recente")
    if dist_resistance < 0.0025 and last.close < last.open:
        sell += 1; reasons.append("Rejeição próxima da resistência recente")

    # Evita operar diretamente contra a estrutura dominante.
    if structure_score >= 2:
        sell = max(0, sell-2)
    elif structure_score <= -2:
        buy = max(0, buy-2)

    difference = buy-sell
    if buy >= 6 and difference >= 3:
        signal_name = "COMPRA"
    elif sell >= 6 and difference <= -3:
        signal_name = "VENDA"
    else:
        signal_name = "AGUARDAR"

    # Normalização: o sistema tem no máximo 10 pontos direcionais.
    # Isto mede alinhamento técnico, não chance de acerto.
    directional_points = max(buy, sell)
    alignment = int(round(min(10, directional_points) * 10))
    if alignment < 40:
        alignment_label = "Fraco"
    elif alignment < 60:
        alignment_label = "Moderado"
    elif alignment < 75:
        alignment_label = "Bom"
    elif alignment < 90:
        alignment_label = "Forte"
    else:
        alignment_label = "Muito forte"
    return {
        "signal": signal_name, "buy": int(buy), "sell": int(sell),
        "confidence": alignment, "alignment_label": alignment_label,
        "structure": structure,
        "pattern": pattern, "pattern_dir": pattern_dir,
        "rsi": round(float(last.rsi), 1), "support": support,
        "resistance": resistance, "price": price,
        "reasons": reasons[-5:], "closed_candle": x.index[-1].to_pydatetime()
    }

# -------------------- Previsão da próxima vela com vela em formação --------------------
def get_live_timeframe_candle(m1, minutes):
    """Retorna OHLC da vela do timeframe que ainda está em formação."""
    if m1 is None or m1.empty:
        return None
    now = utcnow()
    bucket = pd.Timestamp(now).floor(f"{minutes}min")
    if minutes == 1:
        frame = m1.copy()
    else:
        frame = m1.resample(f"{minutes}min", label="left", closed="left").agg({
            "open": "first", "high": "max", "low": "min",
            "close": "last", "volume": "sum"
        }).dropna()
    if bucket not in frame.index:
        return None
    return frame.loc[bucket]


def analyze_next_candle(closed_df, live_candle):
    """Combina estrutura/indicadores históricos com a vela atual ainda aberta."""
    base = analyze(closed_df)
    if live_candle is None:
        base.update({
            "signal": "AGUARDAR",
            "live_description": "Vela em formação indisponível",
            "live_buy": 0,
            "live_sell": 0,
            "confidence": 0,
            "alignment_label": "Sem leitura ao vivo"
        })
        return base

    o = float(live_candle.open)
    h = float(live_candle.high)
    l = float(live_candle.low)
    c = float(live_candle.close)
    span = max(h-l, abs(c)*1e-10, 1e-12)
    body_ratio = abs(c-o)/span
    upper_ratio = (h-max(o,c))/span
    lower_ratio = (min(o,c)-l)/span
    close_position = (c-l)/span

    buy = int(base["buy"])
    sell = int(base["sell"])
    details = []

    # A vela atual só ajusta a previsão; não é tratada como vela fechada.
    if c > o and close_position >= 0.70 and body_ratio >= 0.35:
        buy += 2
        details.append("Vela atual com pressão compradora e fechamento próximo da máxima")
    elif c < o and close_position <= 0.30 and body_ratio >= 0.35:
        sell += 2
        details.append("Vela atual com pressão vendedora e preço próximo da mínima")

    if lower_ratio >= 0.45 and close_position >= 0.60:
        buy += 1
        details.append("Rejeição de preços baixos na vela em formação")
    if upper_ratio >= 0.45 and close_position <= 0.40:
        sell += 1
        details.append("Rejeição de preços altos na vela em formação")

    # Se a vela atual estiver contra a direção histórica, reduz a confiança.
    if c < o:
        buy = max(0, buy-1)
    elif c > o:
        sell = max(0, sell-1)

    difference = buy-sell
    if buy >= 7 and difference >= 3:
        signal_name = "COMPRA"
    elif sell >= 7 and difference <= -3:
        signal_name = "VENDA"
    else:
        signal_name = "AGUARDAR"

    directional = max(buy, sell)
    alignment = int(round(min(10, directional)*10))
    if alignment < 40:
        label = "Fraco"
    elif alignment < 60:
        label = "Moderado"
    elif alignment < 75:
        label = "Bom"
    elif alignment < 90:
        label = "Forte"
    else:
        label = "Muito forte"

    if c > o:
        live_desc = "Compradora" if close_position >= .60 else "Alta perdendo força / indecisão"
    elif c < o:
        live_desc = "Vendedora" if close_position <= .40 else "Baixa perdendo força / indecisão"
    else:
        live_desc = "Doji / equilíbrio momentâneo"

    base.update({
        "signal": signal_name,
        "buy": buy,
        "sell": sell,
        "confidence": alignment,
        "alignment_label": label,
        "live_description": live_desc,
        "live_buy": buy-int(base["buy"]),
        "live_sell": sell-int(base["sell"]),
        "live_open": o,
        "live_high": h,
        "live_low": l,
        "live_price": c,
        "live_body_ratio": round(body_ratio*100, 1),
        "live_close_position": round(close_position*100, 1),
        "reasons": (base.get("reasons", []) + details)[-6:]
    })
    return base


# -------------------- Backtest histórico por timeframe --------------------
@st.cache_data(ttl=900, show_spinner=False)
def fetch_backtest_ohlc(pair, interval):
    """Busca até 720 candles diretamente no timeframe solicitado."""
    response = requests.get(
        f"{BASE_URL}/OHLC",
        params={"pair": pair, "interval": interval},
        timeout=20
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("error"):
        raise RuntimeError(str(payload["error"]))
    result = payload["result"]
    key = next(k for k in result if k != "last")
    df = pd.DataFrame(result[key], columns=[
        "time", "open", "high", "low", "close", "vwap", "volume", "count"
    ])
    for col in ["open", "high", "low", "close", "volume"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["time"] = pd.to_datetime(pd.to_numeric(df["time"]), unit="s", utc=True)
    return df.set_index("time")[["open", "high", "low", "close", "volume"]].dropna().tail(720)


def run_backtest(pair, minutes):
    candles = fetch_backtest_ohlc(pair, minutes)
    # Remove candle final em formação.
    now_bucket = pd.Timestamp(utcnow()).floor(f"{minutes}min")
    candles = candles[candles.index < now_bucket]
    rows = []
    # A decisão usa somente candles anteriores; entrada é abertura da próxima vela.
    for i in range(45, len(candles)-1):
        sample = candles.iloc[:i+1]
        try:
            result = analyze(sample)
        except Exception:
            continue
        if result["signal"] not in ("COMPRA", "VENDA"):
            continue
        entry = float(candles.iloc[i+1]["open"])
        exit_price = float(candles.iloc[i+1]["close"])
        if entry <= 0:
            continue
        move = ((exit_price-entry)/entry*100)
        if result["signal"] == "VENDA":
            move = -move
        outcome = "WIN" if move > 0 else ("LOSS" if move < 0 else "EMPATE")
        rows.append({
            "Ativo": pair, "Período": f"M{minutes}",
            "Pontuação": result["confidence"],
            "Faixa": result["alignment_label"],
            "Sinal": result["signal"], "Resultado": outcome,
            "Variação %": round(move, 5),
            "Horário": candles.index[i+1]
        })
    return pd.DataFrame(rows)


def summarize_backtest(data):
    if data.empty:
        return pd.DataFrame()
    rows = []
    for band in ["Fraco", "Moderado", "Bom", "Forte", "Muito forte"]:
        part = data[data["Faixa"] == band]
        if part.empty:
            continue
        decisive = part[part["Resultado"].isin(["WIN", "LOSS"])]
        wins = int((decisive["Resultado"] == "WIN").sum())
        total = len(decisive)
        rows.append({
            "Faixa": band,
            "Operações": len(part),
            "WIN": wins,
            "LOSS": int((decisive["Resultado"] == "LOSS").sum()),
            "Empates": int((part["Resultado"] == "EMPATE").sum()),
            "Taxa de acerto": f"{(wins/total*100):.1f}%" if total else "--",
            "Variação média": f"{part['Variação %'].mean():.4f}%"
        })
    return pd.DataFrame(rows)


# -------------------- Inicialização de estado --------------------
for key, default in [
    ("monitor", []), ("history", []), ("scan_period", "M1"),
    ("scan_time", None), ("last_scan_errors", []), ("backtest_results", pd.DataFrame())
]:
    if key not in st.session_state:
        st.session_state[key] = default

# -------------------- Scanner: seleciona três e fixa --------------------
st.subheader("1. Scanner dos ativos")
period = st.radio("Período de análise", ["M1", "M5", "M15"], horizontal=True,
                  index=["M1","M5","M15"].index(st.session_state.scan_period))
minutes = PERIODOS[period]

if st.button("🔎 ANALISAR E FIXAR OS 3 MELHORES", type="primary"):
    candidates, errors = [], []
    progress = st.progress(0)
    status = st.empty()
    for i, (name, pair) in enumerate(ATIVOS.items()):
        status.write(f"Lendo histórico de {name}...")
        try:
            raw = fetch_ohlc(pair)
            closed = build_timeframe(raw, minutes)
            a = analyze(closed)
            # Ranqueia pela força alinhada, mas mantém AGUARDAR se não houver setup.
            rank = max(a["buy"], a["sell"]) + abs(a["buy"]-a["sell"])
            candidates.append({"name":name, "pair":name, "pair_rest":pair,
                               "minutes":minutes, "period":period,
                               "raw":raw, "analysis":a, "rank":rank})
        except Exception as e:
            errors.append(f"{name}: {str(e)[:120]}")
        progress.progress((i+1)/len(ATIVOS))
    progress.empty(); status.empty()
    candidates.sort(key=lambda z:z["rank"], reverse=True)
    selected = candidates[:3]
    # Não troca os ativos enquanto houver entrada armada ou operação em andamento.
    em_andamento = any(x.get("status") in ("SINAL FIXADO", "ARMADO", "EM OPERAÇÃO")
                       for x in st.session_state.monitor)
    if em_andamento:
        st.warning("Há operação armada/em andamento. Os três ativos atuais foram mantidos; o scanner não os substituiu.")
    else:
        new_items = []
        for c in selected:
            a = c["analysis"]
            new_items.append({
                "name":c["name"], "pair":c["pair"], "pair_rest":c["pair_rest"],
                "minutes":minutes, "period":period, "raw":c["raw"],
                "status":"AGUARDAR", "direction":"AGUARDAR",
                "signal_bucket":None, "entry_time":None, "entry_price":None,
                "expiry":None, "expiry_price":None, "result":None,
                "variation":None, "last_analysis":a,
                "message":"Ativo fixado. Lendo histórico e vela em formação.", "preview_direction":"AGUARDAR"
            })
        st.session_state.monitor = new_items
    st.session_state.scan_period = period
    st.session_state.scan_time = br_time(utcnow())
    st.session_state.last_scan_errors = errors
    st.rerun()

if st.session_state.last_scan_errors:
    with st.expander("Avisos do scanner"):
        for err in st.session_state.last_scan_errors:
            st.write(err)

# -------------------- Ciclo individual de cada ativo --------------------
def finish_trade(item, final_price, final_time):
    entry = item.get("entry_price")
    if entry is None or entry <= 0:
        item["result"] = "SEM PREÇO FINAL"
        item["status"] = "FINALIZADO"
        return
    if item["direction"] == "COMPRA":
        variation = (final_price-entry)/entry*100
    else:
        variation = (entry-final_price)/entry*100
    result = "WIN" if variation > 0 else ("LOSS" if variation < 0 else "EMPATE")
    item["expiry_price"] = float(final_price)
    item["variation"] = round(variation, 6)
    item["result"] = result
    item["status"] = "FINALIZADO"
    item["message"] = "Vencimento concluído. Resultado teórico registrado."
    st.session_state.history.append({
        "asset":item["name"], "period":item["period"], "direction":item["direction"],
        "entry_time":br_time(item["entry_time"]), "expiry_time":br_time(final_time),
        "entry":float(entry), "exit":float(final_price),
        "variation":round(variation,6), "result":result,
        "pattern":item.get("last_analysis",{}).get("pattern","")
    })

def update_item(item):
    now = utcnow()
    minutes = item["minutes"]

    # Uma entrada já iniciada permanece fixa até o vencimento.
    if item["status"] == "EM OPERAÇÃO":
        tick, connected, msg = get_tick(item["pair"])
        if tick:
            item["live_price"] = float(tick["price"])
            item["tick_age"] = tick_age(tick)
        if now >= item["expiry"]:
            if tick and tick["time"] >= item["expiry"] and tick_age(tick) <= MAX_TICK_AGE:
                finish_trade(item, float(tick["price"]), tick["time"])
            else:
                item["message"] = "Vencimento alcançado; aguardando cotação atualizada para registrar a saída."
        return

    if item["status"] in ("FINALIZADO", "CANCELADO"):
        return

    raw, live, fresh, ws_msg = update_m1_with_tick(item["raw"], item["pair"])
    item["raw"] = raw
    if live is not None:
        item["live_price"] = live

    # Sinal travado: não recalcula a direção após a janela de confirmação.
    if item["status"] in ("SINAL FIXADO", "ARMADO", "CONFIRMADO"):
        planned = item.get("planned_open")
        if planned is None:
            item["status"] = "AGUARDAR"
            item["message"] = "Sinal sem horário programado; retomando leitura."
            return
        if now < planned:
            left = max(0, int((planned-now).total_seconds()))
            item["message"] = f"{item['direction']} fixado. Entrada prevista em {left}s."
            return
        tick, connected, msg = get_tick(item["pair"])
        if tick and connected and tick_age(tick) <= MAX_TICK_AGE and tick["time"] >= planned:
            item["status"] = "EM OPERAÇÃO"
            item["entry_time"] = planned
            item["entry_price"] = float(tick["price"])
            item["expiry"] = planned + timedelta(minutes=minutes)
            item["message"] = "Entrada simulada registrada. Direção fixada até o vencimento."
        elif (now-planned).total_seconds() > MAX_TICK_AGE:
            item["status"] = "CANCELADO"
            item["message"] = "Entrada cancelada: não houve cotação válida na janela de abertura."
        else:
            item["message"] = "Aguardando primeiro tick válido na abertura."
        return

    closed = build_timeframe(raw, minutes)
    if len(closed) < 45:
        item["message"] = "Aguardando histórico suficiente de velas fechadas."
        return

    live_candle = get_live_timeframe_candle(raw, minutes)
    a = analyze_next_candle(closed, live_candle)
    item["last_analysis"] = a

    now_bucket = period_start(now, minutes)
    next_open = now_bucket + timedelta(minutes=minutes)
    seconds_to_open = (next_open-now).total_seconds()
    item["preview_direction"] = a["signal"]
    item["preview_bucket"] = now_bucket

    # Durante quase toda a vela, a previsão pode mudar com a leitura ao vivo.
    # Só congela nos últimos 2 a 8 segundos antes da próxima abertura.
    if JANELA_ARMAR_MIN <= seconds_to_open <= JANELA_ARMAR_MAX:
        if a["signal"] in ("COMPRA", "VENDA") and fresh:
            item["status"] = "SINAL FIXADO"
            item["direction"] = a["signal"]
            item["signal_bucket"] = now_bucket
            item["planned_open"] = next_open
            item["signal_time"] = now
            item["signal_score"] = a.get("confidence", 0)
            item["signal_label"] = a.get("alignment_label", "")
            item["message"] = f"{a['signal']} confirmado para a próxima vela e fixado até a entrada."
        else:
            item["status"] = "PREVISÃO"
            item["direction"] = a["signal"]
            item["message"] = "Janela de entrada: sem confirmação suficiente ou tick recente."
    else:
        item["status"] = "PREVISÃO"
        item["direction"] = a["signal"]
        item["message"] = (
            f"Leitura ao vivo da vela em formação. Próxima abertura em {max(0,int(seconds_to_open))}s. "
            "A previsão pode mudar até a confirmação final."
        )

# -------------------- Monitor visual --------------------
st.divider()
st.subheader("2. Acompanhamento fixo dos ativos")
ws_tick, ws_connected, ws_message_text = get_tick("BTC/USD")
if ws_connected:
    st.success("WebSocket conectado à Kraken")
else:
    st.warning(f"WebSocket: {ws_message_text}")

st.caption("Os ativos selecionados ficam fixos. Uma operação aberta não é substituída pelo scanner.")

@st.fragment(run_every="1s")
def live_monitor():
    items = st.session_state.get("monitor", [])
    if not items:
        st.info("Execute o scanner para fixar os três ativos.")
        return

    for item in items:
        try:
            update_item(item)
        except Exception as e:
            item["message"] = f"Falha nesta leitura: {str(e)[:130]}"

    for item in items:
        with st.container(border=True):
            head = st.columns([2,1])
            head[0].markdown(f"### {item['name']}")
            head[1].markdown(f"**{item['period']}**")
            status = item["status"]
            analysis = item.get("last_analysis", {})
            live = item.get("live_price", analysis.get("price"))
            now_local = utcnow()
            candle_close = candle_close_time(now_local, item["minutes"])
            candle_seconds = seconds_remaining(candle_close, now_local)

            if status in ("SINAL FIXADO", "ARMADO"):
                planned = item.get("planned_open")
                entry_seconds = max(0, int((planned-now_local).total_seconds())) if planned else 0
                st.markdown("**SINAL FIXADO — DIREÇÃO NÃO SERÁ ALTERADA**")
                st.write(f"**Direção:** {item['direction']}")
                st.write(f"**Horário previsto para entrada:** {br_time(planned)}")
                st.metric("Contagem regressiva para entrada", f"{entry_seconds//60:02d}:{entry_seconds%60:02d}")
                st.caption("A direção permanece fixada até a entrada. A entrada simulada depende de um tick válido no horário programado.")

            if status in ("PREVISÃO", "AGUARDAR"):
                st.markdown("**PREVISÃO PARA A PRÓXIMA VELA — PODE MUDAR**")
                st.write(f"**Direção prevista neste momento:** {item.get('preview_direction', item.get('direction', 'AGUARDAR'))}")

            if status not in ("EM OPERAÇÃO", "FINALIZADO", "ARMADO", "SINAL FIXADO"):
                st.write(f"**Próximo fechamento da vela {item['period']}:** {br_time(candle_close)}")
                st.metric("Tempo para fechar a vela atual", f"{candle_seconds//60:02d}:{candle_seconds%60:02d}")
                st.caption("O horário acima é o fechamento do candle em andamento, não uma ordem de entrada.")

            # Exibe novamente a leitura e a classificação em todos os estados.
            if analysis:
                score_cols = st.columns(2)
                score_cols[0].metric("Alinhamento técnico", f"{analysis.get('confidence', 0)}/100")
                score_cols[1].metric("Sinal atual", analysis.get("signal", "AGUARDAR"))
                st.markdown(f"**Classificação:** {analysis.get('alignment_label', 'Indisponível')}")
                st.write(f"**Estrutura:** {analysis.get('structure', '--')}")
                st.write(f"**Padrão histórico:** {analysis.get('pattern', '--')}")
                st.write(f"**Vela em formação:** {analysis.get('live_description', '--')}")
                if analysis.get("live_price") is not None:
                    st.write(f"**Preço da vela atual:** {analysis.get('live_price'):.8f} | Corpo: {analysis.get('live_body_ratio', 0):.1f}%")

            if status == "EM OPERAÇÃO":
                st.write(f"**Direção fixada:** {item['direction']}")
                st.write(f"**Entrada registrada:** {br_time(item['entry_time'])} | **Preço:** {item['entry_price']:.8f}")
                st.write(f"**Horário previsto de encerramento:** {br_time(item['expiry'])}")
                remain = seconds_remaining(item['expiry'])
                st.progress(min(1.0, max(0.0, 1-remain/(item['minutes']*60))))
                st.metric("Contagem regressiva para encerrar a operação", f"{remain//60:02d}:{remain%60:02d}")

                # Resultado flutuante calculado apenas com tick recente da Kraken.
                live_tick, live_connected, live_msg = get_tick(item["pair"])
                if (live_tick and live_connected and tick_age(live_tick) <= MAX_TICK_AGE
                        and item.get("entry_price")):
                    live = float(live_tick["price"])
                    item["live_price"] = live
                    live_variation = ((live-item['entry_price'])/item['entry_price']*100*
                                      (1 if item['direction']=='COMPRA' else -1))
                    if live_variation > 0:
                        st.success(f"🟢 WIN AO VIVO  |  +{live_variation:.5f}%")
                    elif live_variation < 0:
                        st.error(f"🔴 LOSS AO VIVO  |  {live_variation:.5f}%")
                    else:
                        st.info("⚪ EMPATE AO VIVO  |  0.00000%")
                    st.caption("Resultado flutuante da simulação; só será definitivo no encerramento da vela.")
                else:
                    st.warning("Aguardando cotação recente para calcular WIN/LOSS ao vivo.")
            if status == "FINALIZADO":
                st.write(f"**Resultado:** {item['result']} | **Variação:** {item.get('variation',0):.5f}%")
            st.caption(item.get("message",""))

live_monitor()

# -------------------- Validação histórica --------------------
st.divider()
st.subheader("3. Validação histórica da pontuação")
st.caption("Teste por candle: sinal no fechamento, entrada na abertura seguinte e saída no fechamento dessa mesma vela. Não inclui payout, spread ou execução OTC.")
backtest_assets = st.multiselect(
    "Ativos para testar", list(ATIVOS.keys()), default=["BTC/USD", "ETH/USD", "SOL/USD"]
)
if st.button("📊 EXECUTAR BACKTEST M1, M5 E M15"):
    if not backtest_assets:
        st.warning("Selecione pelo menos um ativo.")
    else:
        all_results = []
        progress = st.progress(0)
        status_box = st.empty()
        tasks = [(asset, mins) for asset in backtest_assets for mins in (1, 5, 15)]
        for idx, (asset, mins) in enumerate(tasks):
            status_box.write(f"Testando {asset} em M{mins}...")
            try:
                part = run_backtest(ATIVOS[asset], mins)
                if not part.empty:
                    all_results.append(part)
            except Exception as e:
                st.warning(f"{asset} M{mins}: {str(e)[:160]}")
            progress.progress((idx+1)/len(tasks))
        progress.empty()
        status_box.empty()
        st.session_state["backtest_results"] = (
            pd.concat(all_results, ignore_index=True)
            if all_results else pd.DataFrame()
        )

bt = st.session_state.get("backtest_results", pd.DataFrame())
if not bt.empty:
    st.markdown("**Desempenho por timeframe**")
    for mins in (1, 5, 15):
        part = bt[bt["Período"] == f"M{mins}"]
        if part.empty:
            st.write(f"M{mins}: nenhum sinal válido encontrado.")
            continue
        decisive = part[part["Resultado"].isin(["WIN", "LOSS"])]
        wins = int((decisive["Resultado"] == "WIN").sum())
        rate = wins/len(decisive)*100 if len(decisive) else 0
        st.write(f"**M{mins}:** {len(part)} operações | {rate:.1f}% de acerto em resultados WIN/LOSS")
        st.dataframe(summarize_backtest(part), use_container_width=True, hide_index=True)
    st.markdown("**Detalhamento das operações simuladas**")
    st.dataframe(bt.sort_values("Horário", ascending=False), use_container_width=True, hide_index=True)
    st.download_button("Baixar resultados CSV", bt.to_csv(index=False).encode("utf-8-sig"), "ke_backtest.csv", "text/csv")
elif "backtest_results" in st.session_state:
    st.warning("Nenhum sinal COMPRA/VENDA foi encontrado no histórico disponível. Isso não significa 0% de acerto; significa amostra sem operações.")
else:
    st.info("Execute o backtest para medir o desempenho por pontuação e período.")

# -------------------- Histórico --------------------
st.divider()
st.subheader("4. Histórico de operações")
history = st.session_state.history
if history:
    total = len(history)
    wins = sum(h["result"] == "WIN" for h in history)
    losses = sum(h["result"] == "LOSS" for h in history)
    draws = sum(h["result"] == "EMPATE" for h in history)
    st.write(f"**Total:** {total} | **WIN:** {wins} | **LOSS:** {losses} | **EMPATE:** {draws}")
    st.metric("Taxa de WIN teórica", f"{wins/total*100:.1f}%")
    st.dataframe(pd.DataFrame(history).iloc[::-1], use_container_width=True, hide_index=True)
else:
    st.info("Nenhuma operação concluída nesta sessão.")

st.divider()
st.warning("Dados da Kraken spot. Não são cotações OTC e não são necessariamente iguais às da corretora de opções.")
st.caption("A previsão combina candles fechados e vela em formação; pode mudar até ser fixada. A pontuação mede alinhamento técnico, não probabilidade de acerto. O backtest usa candles históricos da Kraken e não garante desempenho futuro.")
st.caption("Resultados são simulações por variação de preço; não incluem payout, spread, slippage ou latência da corretora. O app não envia ordens.")
st.caption("Conforme o e-book Professor Trader: identificar a estrutura primeiro, combinar padrões com a direção do mercado, esperar confirmação e registrar resultados. Padrões não garantem sucesso.")
