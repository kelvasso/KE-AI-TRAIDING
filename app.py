import streamlit as st
import pandas as pd
import numpy as np
import yfinance as yf
from datetime import datetime

st.set_page_config(page_title="KE AI TRADING 5.0", page_icon="📊", layout="wide")

# Universo inicial: símbolos públicos do Yahoo Finance. OTC de corretoras não é incluído.
ASSETS = {
    "Criptomoedas": {
        "Bitcoin (BTC/USD)": "BTC-USD", "Ethereum (ETH/USD)": "ETH-USD",
        "Solana (SOL/USD)": "SOL-USD", "XRP (XRP/USD)": "XRP-USD",
        "BNB (BNB/USD)": "BNB-USD", "Dogecoin (DOGE/USD)": "DOGE-USD",
    },
    "Forex": {
        "EUR/USD": "EURUSD=X", "GBP/USD": "GBPUSD=X", "USD/JPY": "JPY=X",
        "AUD/USD": "AUDUSD=X", "USD/CAD": "CAD=X", "USD/CHF": "CHF=X",
    },
    "Índices": {
        "S&P 500": "^GSPC", "Nasdaq 100": "^NDX", "Dow Jones": "^DJI",
        "DAX": "^GDAXI", "FTSE 100": "^FTSE",
    },
    "Commodities": {
        "Ouro": "GC=F", "Prata": "SI=F", "Petróleo WTI": "CL=F",
    },
    "Ações": {
        "Apple": "AAPL", "Nvidia": "NVDA", "Tesla": "TSLA",
        "Microsoft": "MSFT", "Amazon": "AMZN", "Alphabet": "GOOGL",
    },
}
INTERVALS = {"M1": ("1m", "7d"), "M5": ("5m", "60d"), "M15": ("15m", "60d")}

@st.cache_data(ttl=60, show_spinner=False)
def get_data(symbol: str, interval: str, period: str):
    df = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=False)
    if df is None or df.empty:
        return pd.DataFrame()
    df = df.rename(columns={c: str(c).title() for c in df.columns})
    needed = ["Open", "High", "Low", "Close"]
    if any(c not in df.columns for c in needed):
        return pd.DataFrame()
    if "Volume" not in df.columns:
        df["Volume"] = 0.0
    df = df[needed + ["Volume"]].copy()
    for c in needed + ["Volume"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=needed)
    # Remove a vela mais recente, que pode ainda estar em formação.
    if len(df) > 2:
        df = df.iloc[:-1]
    return df

def add_indicators(df):
    d = df.copy()
    close = d["Close"]
    d["EMA20"] = close.ewm(span=20, adjust=False).mean()
    d["EMA50"] = close.ewm(span=50, adjust=False).mean()
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    rsi = rsi.where(loss != 0, 100)
    rsi = rsi.where(~((gain == 0) & (loss == 0)), 50)
    d["RSI"] = rsi.fillna(50)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    d["MACD"] = ema12 - ema26
    d["MACDSignal"] = d["MACD"].ewm(span=9, adjust=False).mean()
    prev_close = close.shift(1)
    tr = pd.concat([(d["High"]-d["Low"]), (d["High"]-prev_close).abs(), (d["Low"]-prev_close).abs()], axis=1).max(axis=1)
    d["ATR"] = tr.rolling(14).mean()
    vol_mean = d["Volume"].rolling(20).mean()
    d["VolumeRatio"] = (d["Volume"] / vol_mean.replace(0, np.nan)).replace([np.inf, -np.inf], np.nan)
    return d

def candle_pattern(d):
    if len(d) < 3:
        return "Sem padrão", 0
    a, p = d.iloc[-1], d.iloc[-2]
    body = abs(a.Close - a.Open)
    rng = max(a.High - a.Low, 1e-12)
    upper = a.High - max(a.Open, a.Close)
    lower = min(a.Open, a.Close) - a.Low
    # Engolfo: corpo atual envolve o corpo anterior.
    bull_engulf = (p.Close < p.Open and a.Close > a.Open and a.Open <= p.Close and a.Close >= p.Open)
    bear_engulf = (p.Close > p.Open and a.Close < a.Open and a.Open >= p.Close and a.Close <= p.Open)
    if bull_engulf: return "Engolfo de alta", 2
    if bear_engulf: return "Engolfo de baixa", -2
    if body/rng <= 0.10: return "Doji", 0
    if lower >= body*2 and upper <= max(body*0.7, rng*0.08): return "Martelo", 1 if a.Close >= a.Open else 0
    if upper >= body*2 and lower <= max(body*0.7, rng*0.08): return "Estrela cadente", -1 if a.Close <= a.Open else 0
    return "Sem padrão claro", 0

def analyze(df, higher_df=None):
    if df.empty or len(df) < 60:
        return None
    d = add_indicators(df).dropna(subset=["EMA50", "ATR"])
    if len(d) < 3:
        return None
    x = d.iloc[-1]
    pattern, candle_score = candle_pattern(d)
    score = 0
    reasons = []
    if x.EMA20 > x.EMA50:
        score += 25; reasons.append("EMA20 acima da EMA50")
    else:
        score -= 25; reasons.append("EMA20 abaixo da EMA50")
    if x.MACD > x.MACDSignal:
        score += 20; reasons.append("MACD comprador")
    else:
        score -= 20; reasons.append("MACD vendedor")
    if 50 <= x.RSI <= 68:
        score += 15; reasons.append("RSI favorece alta")
    elif 32 <= x.RSI < 50:
        score -= 15; reasons.append("RSI favorece baixa")
    elif x.RSI > 72:
        score -= 5; reasons.append("RSI em região esticada")
    elif x.RSI < 28:
        score += 5; reasons.append("RSI em região esticada")
    score += candle_score * 8
    if pattern != "Sem padrão claro": reasons.append(pattern)
    # Volume é filtro complementar; em Forex/índices alguns provedores não oferecem volume confiável.
    vr = x.VolumeRatio
    if pd.notna(vr) and vr >= 1.2:
        score += 10; reasons.append("Volume acima da média")
    elif pd.notna(vr) and vr < 0.7:
        score -= 5; reasons.append("Volume abaixo da média")
    # Confirmação direcional no próximo timeframe disponível.
    confirmation = "Não disponível"
    if higher_df is not None and not higher_df.empty and len(higher_df) >= 55:
        h = add_indicators(higher_df).iloc[-1]
        if h.EMA20 > h.EMA50:
            confirmation = "Alta"
            score += 15 if x.EMA20 > x.EMA50 else -10
        else:
            confirmation = "Baixa"
            score += 15 if x.EMA20 < x.EMA50 else -10
        reasons.append(f"Confirmação timeframe superior: {confirmation}")
    score = int(max(0, min(100, 50 + score/2)))
    if score >= 65:
        signal = "COMPRA"
    elif score <= 35:
        signal = "VENDA"
    else:
        signal = "AGUARDAR"
    atr = float(x.ATR) if pd.notna(x.ATR) else 0
    price = float(x.Close)
    if signal == "COMPRA":
        stop, target = price - 1.5*atr, price + 2*atr
    elif signal == "VENDA":
        stop, target = price + 1.5*atr, price - 2*atr
    else:
        stop, target = np.nan, np.nan
    return {"Sinal": signal, "Pontuação": score, "Preço": price, "RSI": float(x.RSI),
            "Padrão candle": pattern, "Confirmação": confirmation, "Stop técnico": stop,
            "Alvo técnico": target, "ATR": atr, "Análise": "; ".join(reasons),
            "Data da vela": str(d.index[-1])}

st.title("📊 KE AI TRADING 5.0")
st.caption("Scanner técnico experimental • M1, M5 e M15 • sinais não são garantia de resultado")
st.warning("OTC de corretoras não está conectado. Cada corretora pode ter cotações OTC próprias; este scanner usa dados públicos do Yahoo Finance e não deve ser tratado como cotação da Polarium ou de outra plataforma.")

col1, col2 = st.columns(2)
with col1:
    categories = st.multiselect("Mercados", list(ASSETS.keys()), default=["Criptomoedas", "Forex"])
with col2:
    timeframes = st.multiselect("Timeframes para analisar", list(INTERVALS.keys()), default=["M1", "M5", "M15"])

available = {}
for cat in categories:
    available.update(ASSETS[cat])
asset_names = list(available.keys())
if not asset_names:
    st.info("Escolha pelo menos um mercado para continuar.")
    st.stop()

max_assets = st.slider("Quantidade máxima de ativos no scanner", 1, min(20, len(asset_names)), min(8, len(asset_names)))
selected_assets = st.multiselect("Ativos", asset_names, default=asset_names[:max_assets])
if not selected_assets:
    st.info("Selecione pelo menos um ativo.")
    st.stop()

st.caption("M1 usa até 7 dias de histórico; M5/M15 usam até 60 dias, conforme disponibilidade do provedor.")
run = st.button("🔎 ANALISAR MERCADO", type="primary", use_container_width=True)

if run:
    if not timeframes:
        st.error("Selecione ao menos um timeframe.")
        st.stop()
    results = []
    progress = st.progress(0)
    status = st.empty()
    tasks = len(selected_assets) * len(timeframes)
    done = 0
    for name in selected_assets:
        symbol = available[name]
        fetched = {}
        for tf in ["M1", "M5", "M15"]:
            if tf in timeframes or (tf == "M5" and "M1" in timeframes) or (tf == "M15" and "M5" in timeframes):
                interval, period = INTERVALS[tf]
                try:
                    fetched[tf] = get_data(symbol, interval, period)
                except Exception:
                    fetched[tf] = pd.DataFrame()
        for tf in timeframes:
            higher = {"M1": "M5", "M5": "M15", "M15": None}[tf]
            hdf = fetched.get(higher) if higher else None
            result = analyze(fetched.get(tf, pd.DataFrame()), hdf)
            if result:
                result.update({"Ativo": name, "Símbolo": symbol, "Timeframe": tf})
                results.append(result)
            done += 1
            progress.progress(min(1.0, done/max(tasks, 1)))
            status.write(f"Analisando {name} • {tf}")
    progress.empty(); status.empty()
    if not results:
        st.error("Não foi possível obter dados suficientes. Tente menos ativos ou outro timeframe. O provedor pode limitar consultas intradiárias.")
    else:
        out = pd.DataFrame(results)
        out = out.sort_values(["Pontuação"], ascending=False)
        st.subheader("Ranking das oportunidades técnicas")
        st.caption("A pontuação é um índice de alinhamento dos indicadores, não uma probabilidade de acerto.")
        display_cols = ["Ativo", "Timeframe", "Sinal", "Pontuação", "Preço", "RSI", "Padrão candle", "Confirmação"]
        st.dataframe(out[display_cols].round(4), use_container_width=True, hide_index=True)
        buys = out[out["Sinal"] == "COMPRA"]
        sells = out[out["Sinal"] == "VENDA"]
        c1, c2, c3 = st.columns(3)
        c1.metric("Oportunidades de compra", len(buys))
        c2.metric("Oportunidades de venda", len(sells))
        c3.metric("Aguardar", int((out["Sinal"] == "AGUARDAR").sum()))
        st.subheader("Detalhes dos sinais")
        for _, row in out.iterrows():
            with st.expander(f"{row['Ativo']} • {row['Timeframe']} • {row['Sinal']} • Score {row['Pontuação']}/100"):
                a, b, c = st.columns(3)
                a.metric("Preço da última vela fechada", f"{row['Preço']:.6g}")
                b.metric("Stop técnico estimado", "—" if pd.isna(row['Stop técnico']) else f"{row['Stop técnico']:.6g}")
                c.metric("Alvo técnico estimado", "—" if pd.isna(row['Alvo técnico']) else f"{row['Alvo técnico']:.6g}")
                st.write(f"**RSI:** {row['RSI']:.1f} | **ATR:** {row['ATR']:.6g}")
                st.write(f"**Padrão:** {row['Padrão candle']} | **Confirmação:** {row['Confirmação']}")
                st.write(f"**Critérios:** {row['Análise']}")
                st.caption(f"Última vela considerada: {row['Data da vela']}")
        csv = out.to_csv(index=False).encode("utf-8-sig")
        st.download_button("Baixar relatório CSV", csv, "ke_ai_trading_5_scanner.csv", "text/csv")

with st.expander("Como interpretar e limitações"):
    st.markdown("""
    - **Pontuação 0–100:** mede alinhamento técnico das regras; não é chance percentual de lucro.
    - **Candles:** identifica engolfo, martelo, estrela cadente e doji com regras simplificadas. O contexto e a localização do padrão também importam.
    - **Stop/alvo:** estimativas baseadas no ATR; não são ordens enviadas à corretora.
    - **M1/M5/M15:** dados intradiários podem atrasar, faltar ou sofrer limitação do provedor.
    - **OTC:** não incluído. Para isso será necessário integrar a fonte de cotações autorizada pela corretora escolhida.
    - **Execução:** o aplicativo apenas analisa; não abre operações nem acessa contas de corretora.
    """)

st.caption(f"KE AI TRADING 5.0 • Atualizado em {datetime.now().strftime('%d/%m/%Y %H:%M:%S')}")
