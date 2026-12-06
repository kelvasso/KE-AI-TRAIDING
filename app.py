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
# KE AI TRADING 8.1
# Leitura de estrutura + padrões + acompanhamento persistente
# Cripto: Kraken spot. OTC: exige fonte própria da corretora. Apenas simulação, sem ordens.
# ============================================================

st.set_page_config(page_title="KE AI TRADING 8.1", page_icon="📊", layout="wide")

st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Orbitron:wght@500;600;700;800&family=Inter:wght@400;500;600;700;800&display=swap');
:root { --ke-cyan:#39e7ff; --ke-blue:#527bff; --ke-violet:#a66bff; --ke-green:#32e6a1; --ke-red:#ff5577; }
.stApp { background: radial-gradient(ellipse at 12% 0%, rgba(42,92,160,.22), transparent 36%), radial-gradient(ellipse at 88% 8%, rgba(112,56,170,.18), transparent 32%), #070b14; color:#e9f2ff; }
.block-container {max-width: 1440px !important; padding: 1.2rem 1.4rem 3rem !important;}
html, body, [class*="css"] {font-family:'Inter',sans-serif;}
[data-testid="stHeader"] {background:rgba(7,11,20,.82);}
[data-testid="stToolbar"] {right:1rem;}
h1,h2,h3 {color:#eff8ff !important; letter-spacing:.02em;}
h1 {font-family:'Orbitron',sans-serif !important; font-size:clamp(1.55rem,3vw,2.35rem) !important;}
[data-testid="stMetric"] {background:linear-gradient(145deg,rgba(18,31,52,.92),rgba(11,18,32,.92)); border:1px solid rgba(57,231,255,.22); border-radius:14px; padding:14px 16px; box-shadow:0 0 22px rgba(30,150,220,.07), inset 0 1px rgba(255,255,255,.04);}
[data-testid="stMetricLabel"] {color:#91a9c8 !important;}
[data-testid="stMetricValue"] {color:#eafaff !important; font-family:'Orbitron',sans-serif;}
[data-testid="stVerticalBlockBorderWrapper"] > div {background:linear-gradient(145deg,rgba(17,29,49,.82),rgba(9,15,27,.92)); border:1px solid rgba(91,151,211,.22) !important; border-radius:16px !important; box-shadow:0 8px 28px rgba(0,0,0,.18);}
div.stButton > button, [data-testid="stDownloadButton"] button {width:100%; min-height:44px; border-radius:11px; border:1px solid rgba(57,231,255,.55); background:linear-gradient(100deg,#145d85,#384ca1); color:white; font-weight:700; box-shadow:0 0 18px rgba(57,231,255,.12); transition:all .18s ease;}
div.stButton > button:hover, [data-testid="stDownloadButton"] button:hover {border-color:#7af2ff; box-shadow:0 0 24px rgba(57,231,255,.28); color:white;}
[data-testid="stRadio"] label, [data-testid="stCaptionContainer"] {color:#9fb2cb;}
[data-testid="stDataFrame"] {border:1px solid rgba(57,231,255,.18); border-radius:12px; overflow:hidden;}
hr {border-color:rgba(91,151,211,.2);}
.ke-hero {padding:22px 24px; margin:0 0 18px; border-radius:18px; border:1px solid rgba(57,231,255,.32); background:linear-gradient(110deg,rgba(12,45,72,.96),rgba(24,24,57,.94) 62%,rgba(47,25,72,.9)); box-shadow:0 0 32px rgba(57,231,255,.09), inset 0 1px rgba(255,255,255,.06);}
.ke-kicker {font:600 11px 'Orbitron',sans-serif; letter-spacing:.22em; color:#63eaff; text-transform:uppercase;}
.ke-title {font:800 clamp(25px,4vw,39px) 'Orbitron',sans-serif; color:#f2fbff; margin:7px 0 5px;}
.ke-sub {color:#a9bed9; font-size:13px;}
.ke-status {display:inline-block; margin-top:12px; padding:6px 10px; border-radius:30px; border:1px solid rgba(50,230,161,.35); color:#69efbb; background:rgba(50,230,161,.08); font-size:11px; letter-spacing:.08em;}
</style>
<div class="ke-hero">
  <div class="ke-kicker">KE SYSTEMS · INTELLIGENT MARKET ANALYSIS</div>
  <div class="ke-title">KE AI TRADING <span style="color:#39e7ff">8.1</span></div>
  <div class="ke-sub">Leitura contextual · Scanner multiativos · Monitoramento em tempo real · Backtest</div>
  <div class="ke-status">● MOTOR DE ANÁLISE ATIVO · SIMULAÇÃO</div>
</div>
""", unsafe_allow_html=True)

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
PAYOUT = 0.85  # lucro líquido por unidade arriscada, informado pelo usuário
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


# -------------------- Motor contextual v8.1 --------------------
def analyze_v8(df):
    """
    Estratégia conservadora:
    - classifica regime antes de procurar entrada;
    - prioriza continuação após recuo em tendência;
    - só aceita reversão junto a suporte/resistência e com rejeição;
    - evita lateralização e entradas muito esticadas.
    Score é alinhamento técnico, não probabilidade.
    """
    if len(df) < 40:
        raise ValueError("Histórico insuficiente para a leitura contextual v8.1")

    x = df.copy()
    close = x.close.astype(float)
    high = x.high.astype(float)
    low = x.low.astype(float)
    opn = x.open.astype(float)

    x["ema20"] = close.ewm(span=20, adjust=False).mean()
    x["ema50"] = close.ewm(span=50, adjust=False).mean()
    x["rsi"] = rsi(close)

    prev_close = close.shift(1)
    tr = pd.concat([
        high-low, (high-prev_close).abs(), (low-prev_close).abs()
    ], axis=1).max(axis=1)
    x["atr"] = tr.rolling(14).mean()

    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0), index=x.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0), index=x.index)
    atr14 = x["atr"].replace(0, np.nan)
    plus_di = 100 * plus_dm.ewm(alpha=1/14, adjust=False).mean() / atr14
    minus_di = 100 * minus_dm.ewm(alpha=1/14, adjust=False).mean() / atr14
    dx = 100 * (plus_di-minus_di).abs() / (plus_di+minus_di).replace(0, np.nan)
    adx = dx.ewm(alpha=1/14, adjust=False).mean()

    last = x.iloc[-1]
    prev = x.iloc[-2]
    atr_value = float(last.atr) if pd.notna(last.atr) else 0.0
    price = float(last.close)
    if atr_value <= 0 or price <= 0:
        raise ValueError("ATR indisponível para filtrar volatilidade")

    structure, structure_score = market_structure(x)
    pattern, pattern_dir, pattern_score = detect_candles(x)
    body, upper, lower = candle_shape(last)
    close_pos = (float(last.close)-float(last.low))/max(float(last.high)-float(last.low), 1e-12)
    adx_value = float(adx.iloc[-1]) if pd.notna(adx.iloc[-1]) else 0.0
    rsi_value = float(last.rsi)

    ema_gap_atr = abs(float(last.ema20)-float(last.ema50))/atr_value
    dist_ema_atr = abs(price-float(last.ema20))/atr_value
    ema20_slope = (float(last.ema20)-float(x.ema20.iloc[-6]))/atr_value
    trend_up = (last.ema20 > last.ema50 and ema20_slope > 0.08 and
                price > last.ema50 and structure_score >= 1)
    trend_down = (last.ema20 < last.ema50 and ema20_slope < -0.08 and
                  price < last.ema50 and structure_score <= -1)

    recent = x.iloc[-20:-1]
    support = float(recent.low.min())
    resistance = float(recent.high.max())
    near_support = (price-support)/price <= 0.0035
    near_resistance = (resistance-price)/price <= 0.0035
    sideways = adx_value < 15 and ema_gap_atr < 0.35
    overextended = dist_ema_atr > 1.8

    buy = sell = 0
    reasons = []
    setup = "Sem configuração válida"

    # Continuação: tendência definida + recuo próximo da EMA20 + retomada.
    if not sideways and not overextended and trend_up:
        if (float(last.low) <= float(last.ema20) + 0.25*atr_value and
            price > float(last.ema20) and close_pos >= 0.62 and
            body >= 0.30 and 48 <= rsi_value <= 69):
            buy = 6
            setup = "Retomada de alta após recuo"
            reasons += ["Tendência de alta confirmada", "Recuo e retomada acima da EMA20",
                        "Fechamento comprador com RSI não extremo"]
            if pattern_dir == "ALTA":
                buy += min(2, pattern_score)
                reasons.append(pattern)

    if not sideways and not overextended and trend_down:
        if (float(last.high) >= float(last.ema20) - 0.25*atr_value and
            price < float(last.ema20) and close_pos <= 0.38 and
            body >= 0.30 and 31 <= rsi_value <= 52):
            sell = 6
            setup = "Retomada de baixa após repique"
            reasons += ["Tendência de baixa confirmada", "Repique rejeitado abaixo da EMA20",
                        "Fechamento vendedor com RSI não extremo"]
            if pattern_dir == "BAIXA":
                sell += min(2, pattern_score)
                reasons.append(pattern)

    # Reversões só contam em extremo local, com rejeição clara e padrão na direção.
    if buy == 0 and not sideways and near_support and lower >= 0.45 and close_pos >= 0.65:
        if pattern_dir == "ALTA" and body >= 0.12:
            buy = 6 + min(2, pattern_score)
            setup = "Reversão confirmada em suporte"
            reasons += ["Preço próximo do suporte recente", "Pavio inferior indica rejeição",
                        f"Padrão de reversão: {pattern}"]

    if sell == 0 and not sideways and near_resistance and upper >= 0.45 and close_pos <= 0.35:
        if pattern_dir == "BAIXA" and body >= 0.12:
            sell = 6 + min(2, pattern_score)
            setup = "Reversão confirmada em resistência"
            reasons += ["Preço próximo da resistência recente", "Pavio superior indica rejeição",
                        f"Padrão de reversão: {pattern}"]

    # Rompimento só é aceito com fechamento para além da faixa e ADX ativo.
    prior_high = float(x.high.iloc[-21:-1].max())
    prior_low = float(x.low.iloc[-21:-1].min())
    if buy == 0 and not sideways and adx_value >= 20 and price > prior_high and body >= 0.55 and close_pos >= 0.78:
        buy = 6
        setup = "Rompimento de resistência confirmado"
        reasons += ["Fechamento acima da máxima da faixa", "ADX confirma força do movimento"]
    if sell == 0 and not sideways and adx_value >= 20 and price < prior_low and body >= 0.55 and close_pos <= 0.22:
        sell = 6
        setup = "Rompimento de suporte confirmado"
        reasons += ["Fechamento abaixo da mínima da faixa", "ADX confirma força do movimento"]

    if sideways:
        reasons.append("Mercado lateral: entradas bloqueadas")
    elif overextended and buy == 0 and sell == 0:
        reasons.append("Preço distante da EMA20: evitar entrada atrasada")
    elif buy == 0 and sell == 0:
        reasons.append("Não houve confirmação suficiente do setup")

    if buy >= 6 and buy > sell:
        signal_name = "COMPRA"
        alignment = min(95, 70 + (buy-6)*8)
    elif sell >= 6 and sell > buy:
        signal_name = "VENDA"
        alignment = min(95, 70 + (sell-6)*8)
    else:
        signal_name = "AGUARDAR"
        alignment = 0 if sideways else min(49, int(max(buy, sell)*7))

    label = ("Fraco" if alignment < 40 else "Moderado" if alignment < 60 else
             "Bom" if alignment < 75 else "Forte" if alignment < 90 else "Muito forte")
    regime = ("Lateral" if sideways else "Tendência de alta" if trend_up else
              "Tendência de baixa" if trend_down else "Transição/indefinido")

    return {
        "signal": signal_name, "buy": int(buy), "sell": int(sell),
        "confidence": int(alignment), "alignment_label": label,
        "structure": structure, "regime": regime, "setup": setup,
        "pattern": pattern, "pattern_dir": pattern_dir,
        "rsi": round(rsi_value, 1), "adx": round(adx_value, 1),
        "atr": atr_value, "support": support, "resistance": resistance,
        "price": price, "reasons": reasons[-6:],
        "closed_candle": x.index[-1].to_pydatetime()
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
    base = analyze_v8(closed_df)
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

    # A vela em formação confirma ou invalida o setup histórico; não cria setup sozinha.
    if base["signal"] == "COMPRA":
        if c > o and close_position >= 0.68 and body_ratio >= 0.30:
            buy += 1
            details.append("Vela em formação confirma pressão compradora")
        else:
            buy = 0
            details.append("Setup de compra ainda sem confirmação na vela atual")
    elif base["signal"] == "VENDA":
        if c < o and close_position <= 0.32 and body_ratio >= 0.30:
            sell += 1
            details.append("Vela em formação confirma pressão vendedora")
        else:
            sell = 0
            details.append("Setup de venda ainda sem confirmação na vela atual")
    else:
        details.append("Sem setup contextual confirmado nas velas fechadas")

    signal_name = ("COMPRA" if buy >= 6 and buy > sell else
                   "VENDA" if sell >= 6 and sell > buy else "AGUARDAR")

    alignment = (min(95, int(base["confidence"]) + 5)
                 if signal_name in ("COMPRA", "VENDA") else int(base["confidence"]))
    label = ("Fraco" if alignment < 40 else "Moderado" if alignment < 60 else
             "Bom" if alignment < 75 else "Forte" if alignment < 90 else "Muito forte")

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


def run_backtest(pair, minutes, payout=PAYOUT):
    candles = fetch_backtest_ohlc(pair, minutes)
    now_bucket = pd.Timestamp(utcnow()).floor(f"{minutes}min")
    candles = candles[candles.index < now_bucket]
    rows = []
    # Sinal após fechamento; entrada na abertura seguinte; saída no fechamento seguinte.
    # Trades não se sobrepõem para não contar várias vezes o mesmo movimento.
    i = 40
    while i < len(candles)-1:
        sample = candles.iloc[:i+1]
        try:
            result = analyze_v8(sample)
        except Exception:
            i += 1
            continue
        if result["signal"] not in ("COMPRA", "VENDA"):
            i += 1
            continue
        entry_candle = candles.iloc[i+1]
        entry = float(entry_candle.open)
        exit_price = float(entry_candle.close)
        if entry <= 0:
            i += 1
            continue
        move = ((exit_price-entry)/entry*100)
        if result["signal"] == "VENDA":
            move = -move
        outcome = "WIN" if move > 0 else ("LOSS" if move < 0 else "EMPATE")
        net_units = payout if outcome == "WIN" else (-1.0 if outcome == "LOSS" else 0.0)
        rows.append({
            "Ativo": pair, "Período": f"M{minutes}",
            "Pontuação": result["confidence"], "Faixa": result["alignment_label"],
            "Regime": result.get("regime", ""), "Setup": result.get("setup", ""),
            "ADX": result.get("adx", 0), "RSI": result.get("rsi", 0),
            "Sinal": result["signal"], "Resultado": outcome,
            "Variação %": round(move, 5), "Resultado por 1 unidade": net_units,
            "Payout": payout*100, "Horário": candles.index[i+1]
        })
        i += 2
    data = pd.DataFrame(rows)
    if not data.empty:
        split_at = max(1, int(len(data)*0.70))
        data["Amostra"] = ["Desenvolvimento"]*min(split_at, len(data)) + ["Validação"]*max(0, len(data)-split_at)
    return data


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
market_mode = st.radio("Mercado", ["Criptomoedas (Kraken)", "OTC (fonte da corretora)"], horizontal=True)
if market_mode.startswith("OTC"):
    st.warning("OTC selecionado. O scanner OTC fica bloqueado até integrar a cotação e o histórico da corretora escolhida. Não será usado preço da Kraken como substituto.")
    broker_name = st.text_input("Nome da corretora OTC", placeholder="Informe a corretora para integrar a fonte correta")
    st.caption("O feed OTC pode ter preços e horários próprios. A fonte exata é necessária para backtest e confirmação.")
period = st.radio("Período de análise", ["M1", "M5", "M15"], horizontal=True,
                  index=["M1","M5","M15"].index(st.session_state.scan_period))
minutes = PERIODOS[period]

if st.button("🔎 ANALISAR E FIXAR OS 3 MELHORES", type="primary"):
    if market_mode.startswith("OTC"):
        st.error("Scanner OTC indisponível: informe a corretora e integre o feed oficial antes de gerar sinais.")
    else:
        candidates, errors = [], []
        progress = st.progress(0)
        status = st.empty()
        for i, (name, pair) in enumerate(ATIVOS.items()):
            status.write(f"Lendo histórico de {name}...")
            try:
                raw = fetch_ohlc(pair)
                closed = build_timeframe(raw, minutes)
                a = analyze_v8(closed)
                # Prioriza setups contextuais confirmados; não ranqueia só força de indicador.
                rank = (1000 if a["signal"] in ("COMPRA", "VENDA") else 0) + a["confidence"]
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
st.subheader("3. Validação histórica v8.1 e expectativa")
st.caption("Kraken spot apenas. Sinal após candle fechado; entrada na abertura seguinte e saída no fechamento. Trades sem sobreposição. A coluna de resultado por unidade aplica payout líquido de 85% informado, como aproximação binária; não replica execução nem liquidação da corretora.")
st.metric("Acerto mínimo para equilíbrio com payout de 85%", f"{100/(1+PAYOUT):.2f}%")
st.caption("Premissa: cada WIN rende +0,90 unidade e cada LOSS perde 1 unidade; empates ficam neutros. Se a corretora calcular o retorno de outra forma, o limite muda.")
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
        for split_name in ["Desenvolvimento", "Validação"]:
            sample_part = part[part["Amostra"] == split_name]
            decisive_part = sample_part[sample_part["Resultado"].isin(["WIN", "LOSS"])]
            if len(decisive_part):
                win_part = int((decisive_part["Resultado"] == "WIN").sum())
                net_part = float(sample_part["Resultado por 1 unidade"].sum())
                st.write(f"**{split_name}:** {len(decisive_part)} resultados | {win_part/len(decisive_part)*100:.1f}% WIN | saldo teórico: {net_part:+.2f} unidades por 1 unidade arriscada")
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
st.caption("Payout configurado para 85% de lucro líquido por acerto. O saldo econômico do backtest é apenas uma aproximação; não inclui spread, latência, divergência de cotação ou regras de empate da corretora. O app não envia ordens.")
st.caption("Conforme o e-book Professor Trader: identificar a estrutura primeiro, combinar padrões com a direção do mercado, esperar confirmação e registrar resultados. Padrões não garantem sucesso.")
