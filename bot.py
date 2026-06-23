# bot.py - XAUUSD Trading Bot with AI News Analysis
# Developed for Termux environment

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters
)

from dotenv import dotenv_values
import requests
import time
import json
import os
import re
from datetime import datetime, timedelta
from bs4 import BeautifulSoup
import feedparser

# =====================
# CONFIG
# =====================

config = dotenv_values(".env")

TOKEN = config["TELEGRAM_BOT_TOKEN"]
API_KEY = config["TWELVE_DATA_API_KEY"]

RISK_PERCENT = 1
MAX_LOT = 0.10
MIN_LOT = 0.01

# XAUUSD Constants
XAUUSD_PIP_VALUE = 100
XAUUSD_POINT = 0.01

# Cache
CACHE_FILE = "cache.json"
NEWS_CACHE_FILE = "news_cache.json"
CACHE_DURATION = 30
NEWS_CACHE_DURATION = 3600  # 1 jam cache berita

# =====================
# MEMORY
# =====================

user_balance = {}
waiting_balance = set()

# =====================
# CACHE SYSTEM
# =====================

def load_cache(filename=CACHE_FILE):
    if os.path.exists(filename):
        try:
            with open(filename, 'r') as f:
                return json.load(f)
        except:
            return {}
    return {}

def save_cache(data, filename=CACHE_FILE):
    try:
        with open(filename, 'w') as f:
            json.dump(data, f)
    except:
        pass

def get_cached_or_fetch(interval, jumlah=100):
    cache = load_cache()
    cache_key = f"{interval}_{jumlah}"
    
    if cache_key in cache:
        cached_time = cache[cache_key].get('timestamp', 0)
        if time.time() - cached_time < CACHE_DURATION:
            return cache[cache_key]['data']
    
    data = get_candles(interval, jumlah)
    
    if data:
        cache[cache_key] = {
            'timestamp': time.time(),
            'data': data
        }
        save_cache(cache)
    
    return data

# =====================
# DATA FUNCTIONS
# =====================

def get_candles(interval, jumlah=100):
    url = (
        f"https://api.twelvedata.com/time_series"
        f"?symbol=XAU/USD"
        f"&interval={interval}"
        f"&outputsize={jumlah}"
        f"&apikey={API_KEY}"
    )
    
    for attempt in range(3):
        try:
            response = requests.get(url, timeout=10)
            data = response.json()
            
            if "values" in data and data["values"]:
                return data["values"]
            else:
                time.sleep(1)
        except:
            time.sleep(1)
    
    return None

def get_closes(candles):
    return [float(c["close"]) for c in candles]

def get_highs(candles):
    return [float(c["high"]) for c in candles]

def get_lows(candles):
    return [float(c["low"]) for c in candles]

# =====================
# TECHNICAL INDICATORS
# =====================

def calculate_ema(prices, period):
    if len(prices) < period:
        return prices[-1] if prices else 0
    
    k = 2 / (period + 1)
    ema = prices[0]
    
    for price in prices[1:]:
        ema = price * k + ema * (1 - k)
    
    return ema

def calculate_sma(prices, period):
    if len(prices) < period:
        return prices[-1] if prices else 0
    return sum(prices[-period:]) / period

def calculate_rsi(prices, period=14):
    if len(prices) < period + 1:
        return 50
    
    gains = []
    losses = []
    
    for i in range(1, len(prices)):
        change = prices[i] - prices[i - 1]
        if change > 0:
            gains.append(change)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(abs(change))
    
    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period
    
    if avg_loss == 0:
        return 100
    
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    
    return rsi

def calculate_macd(prices, fast=12, slow=26, signal=9):
    if len(prices) < slow + signal:
        return {'macd': 0, 'signal': 0, 'histogram': 0, 'trend': 'NEUTRAL'}
    
    ema_fast = calculate_ema(prices, fast)
    ema_slow = calculate_ema(prices, slow)
    macd_line = ema_fast - ema_slow
    
    signal_line = calculate_ema(prices, signal)
    histogram = macd_line - signal_line
    
    if macd_line > signal_line:
        trend = 'BULLISH'
    elif macd_line < signal_line:
        trend = 'BEARISH'
    else:
        trend = 'NEUTRAL'
    
    return {
        'macd': macd_line,
        'signal': signal_line,
        'histogram': histogram,
        'trend': trend
    }

def calculate_bollinger_bands(prices, period=20, std_dev=2):
    if len(prices) < period:
        price = prices[-1] if prices else 0
        return {'upper': price, 'middle': price, 'lower': price, 'width': 0}
    
    sma = calculate_sma(prices, period)
    
    variance = sum([(p - sma) ** 2 for p in prices[-period:]]) / period
    std = variance ** 0.5
    
    return {
        'upper': sma + (std_dev * std),
        'middle': sma,
        'lower': sma - (std_dev * std),
        'width': (sma + (std_dev * std)) - (sma - (std_dev * std))
    }

def calculate_atr(candles, period=14):
    if len(candles) < period + 1:
        return 0
    
    trs = []
    for i in range(1, len(candles)):
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        prev_close = float(candles[i - 1]["close"])
        
        tr = max(
            high - low,
            abs(high - prev_close),
            abs(low - prev_close)
        )
        trs.append(tr)
    
    return sum(trs[-period:]) / period

def get_support_resistance_improved(candles, current_price, atr):
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    
    support_levels = []
    resistance_levels = []
    
    recent_lows = sorted(lows[:20])
    recent_highs = sorted(highs[:20], reverse=True)
    
    for low in recent_lows:
        if low < current_price and (current_price - low) < (atr * 3):
            support_levels.append(low)
            if len(support_levels) >= 2:
                break
    
    for high in recent_highs:
        if high > current_price and (high - current_price) < (atr * 3):
            resistance_levels.append(high)
            if len(resistance_levels) >= 2:
                break
    
    if not support_levels:
        support_levels = [min(lows)]
    if not resistance_levels:
        resistance_levels = [max(highs)]
    
    support = support_levels[0] if support_levels else min(lows)
    resistance = resistance_levels[0] if resistance_levels else max(highs)
    
    support_2 = support_levels[1] if len(support_levels) > 1 else support - atr
    resistance_2 = resistance_levels[1] if len(resistance_levels) > 1 else resistance + atr
    
    return {
        'support': support,
        'resistance': resistance,
        'support_2': support_2,
        'resistance_2': resistance_2,
        'support_levels': support_levels,
        'resistance_levels': resistance_levels
    }

# =====================
# POSITION CALCULATION
# =====================

def calculate_position(account_balance, entry, sl, risk_percent=1):
    if account_balance <= 0 or entry == 0 or sl == 0:
        return {
            'lot': 0,
            'risk_amount': 0,
            'sl_distance': 0,
            'tp_distance': 0,
            'potential_profit': 0
        }
    
    risk_amount = account_balance * (risk_percent / 100)
    sl_distance = abs(entry - sl)
    
    if sl_distance <= 0:
        return {
            'lot': 0,
            'risk_amount': risk_amount,
            'sl_distance': 0,
            'tp_distance': 0,
            'potential_profit': 0
        }
    
    lot = risk_amount / (sl_distance * XAUUSD_PIP_VALUE)
    lot = max(MIN_LOT, min(MAX_LOT, lot))
    lot = round(lot, 2)
    
    if lot < MIN_LOT:
        lot = MIN_LOT
    
    tp_distance = sl_distance * 2
    potential_profit = lot * tp_distance * XAUUSD_PIP_VALUE
    
    return {
        'lot': lot,
        'risk_amount': risk_amount,
        'sl_distance': sl_distance,
        'tp_distance': tp_distance,
        'potential_profit': potential_profit
    }

# =====================
# NEWS & FUNDAMENTAL ANALYSIS (NEW!)
# =====================

# Daftar keyword untuk berita high impact
HIGH_IMPACT_KEYWORDS = [
    'CPI', 'NFP', 'FOMC', 'Non-Farm', 'Fed', 'Interest Rate',
    'PPI', 'GDP', 'Unemployment', 'Initial Claims', 'PMI',
    'Federal Reserve', 'Jerome Powell', 'Inflation'
]

MEDIUM_IMPACT_KEYWORDS = [
    'Retail Sales', 'Durable Goods', 'Housing', 'Consumer Confidence',
    'ISM', 'Manufacturing', 'Services PMI', 'Trade Balance'
]

def fetch_forexfactory_news():
    """Scrape ForexFactory untuk berita ekonomi"""
    try:
        url = "https://www.forexfactory.com/calendar"
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        response = requests.get(url, headers=headers, timeout=15)
        soup = BeautifulSoup(response.text, 'html.parser')
        
        news_list = []
        
        # Cari event dengan impact tinggi
        events = soup.find_all('tr', class_='calendar__row')
        
        for event in events[:20]:  # Limit 20 event
            try:
                # Cari impact level
                impact_cell = event.find('td', class_='calendar__impact')
                if impact_cell:
                    impact_icon = impact_cell.find('span')
                    if impact_icon:
                        impact_class = impact_icon.get('class', [])
                        impact = 'LOW'
                        if 'high' in str(impact_class):
                            impact = 'HIGH'
                        elif 'medium' in str(impact_class):
                            impact = 'MEDIUM'
                        
                        # Cari nama event
                        name_cell = event.find('td', class_='calendar__event')
                        if name_cell:
                            name = name_cell.get_text(strip=True)
                            
                            # Cari waktu
                            time_cell = event.find('td', class_='calendar__time')
                            time_str = time_cell.get_text(strip=True) if time_cell else 'N/A'
                            
                            # Filter high/medium impact saja
                            if impact in ['HIGH', 'MEDIUM']:
                                news_list.append({
                                    'title': name,
                                    'time': time_str,
                                    'impact': impact,
                                    'source': 'ForexFactory'
                                })
            except:
                continue
        
        return news_list
    except Exception as e:
        print(f"ForexFactory error: {e}")
        return []

def fetch_dailyfx_news():
    """Scrape DailyFX untuk berita dan analisis"""
    try:
        url = "https://www.dailyfx.com/news"
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        response = requests.get(url, headers=headers, timeout=15)
        soup = BeautifulSoup(response.text, 'html.parser')
        
        news_list = []
        
        # Cari artikel berita
        articles = soup.find_all('article', class_='js-article-item')
        
        for article in articles[:10]:
            try:
                title_elem = article.find('h3') or article.find('h2')
                if title_elem:
                    title = title_elem.get_text(strip=True)
                    
                    # Cek apakah berita terkait XAUUSD atau USD
                    if any(keyword in title.upper() for keyword in ['GOLD', 'XAU', 'USD', 'DOLLAR', 'FED', 'INFLATION']):
                        # Cek impact dari judul
                        impact = 'LOW'
                        for keyword in HIGH_IMPACT_KEYWORDS:
                            if keyword in title.upper():
                                impact = 'HIGH'
                                break
                        if impact == 'LOW':
                            for keyword in MEDIUM_IMPACT_KEYWORDS:
                                if keyword in title.upper():
                                    impact = 'MEDIUM'
                                    break
                        
                        news_list.append({
                            'title': title,
                            'time': datetime.now().strftime('%H:%M'),
                            'impact': impact,
                            'source': 'DailyFX'
                        })
            except:
                continue
        
        return news_list
    except Exception as e:
        print(f"DailyFX error: {e}")
        return []

def get_economic_news():
    """Get combined news from all sources with cache"""
    cache = load_cache(NEWS_CACHE_FILE)
    cache_key = 'economic_news'
    
    # Check cache
    if cache_key in cache:
        cached_time = cache[cache_key].get('timestamp', 0)
        if time.time() - cached_time < NEWS_CACHE_DURATION:
            return cache[cache_key]['data']
    
    # Fetch news
    all_news = []
    
    # Dari ForexFactory
    ff_news = fetch_forexfactory_news()
    all_news.extend(ff_news)
    
    # Dari DailyFX
    dfx_news = fetch_dailyfx_news()
    all_news.extend(dfx_news)
    
    # Filter dan sortir
    unique_news = []
    seen_titles = set()
    for news in all_news:
        if news['title'] not in seen_titles:
            seen_titles.add(news['title'])
            unique_news.append(news)
    
    # Sort by impact (HIGH > MEDIUM > LOW)
    impact_order = {'HIGH': 0, 'MEDIUM': 1, 'LOW': 2}
    unique_news.sort(key=lambda x: impact_order.get(x['impact'], 3))
    
    # Save cache
    cache[cache_key] = {
        'timestamp': time.time(),
        'data': unique_news[:15]  # Limit 15 news
    }
    save_cache(cache, NEWS_CACHE_FILE)
    
    return unique_news[:15]

def analyze_news_sentiment(news_list):
    """Analisis sentimen dari berita"""
    if not news_list:
        return {
            'sentiment': 'NEUTRAL',
            'high_impact_count': 0,
            'medium_impact_count': 0,
            'warnings': [],
            'summary': 'Tidak ada berita penting'
        }
    
    high_impact = [n for n in news_list if n['impact'] == 'HIGH']
    medium_impact = [n for n in news_list if n['impact'] == 'MEDIUM']
    
    warnings = []
    
    # Warning untuk high impact
    for news in high_impact:
        warnings.append(f"🔴 HIGH IMPACT: {news['title']} ({news['source']})")
    
    # Warning untuk medium impact
    for news in medium_impact[:3]:  # Limit 3 medium
        warnings.append(f"🟡 MEDIUM IMPACT: {news['title']} ({news['source']})")
    
    # Analisis sentimen sederhana
    bullish_keywords = ['RATE CUT', 'DOLLAR WEAK', 'GOLD BULLISH', 'INFLATION DOWN', 'FED DOVISH']
    bearish_keywords = ['RATE HIKE', 'DOLLAR STRONG', 'GOLD BEARISH', 'INFLATION UP', 'FED HAWKISH']
    
    sentiment_score = 0
    for news in news_list:
        title_upper = news['title'].upper()
        for keyword in bullish_keywords:
            if keyword in title_upper:
                if news['impact'] == 'HIGH':
                    sentiment_score += 3
                else:
                    sentiment_score += 1
        for keyword in bearish_keywords:
            if keyword in title_upper:
                if news['impact'] == 'HIGH':
                    sentiment_score -= 3
                else:
                    sentiment_score -= 1
    
    if sentiment_score > 2:
        sentiment = 'BULLISH'
    elif sentiment_score < -2:
        sentiment = 'BEARISH'
    else:
        sentiment = 'NEUTRAL'
    
    # Summary
    if high_impact:
        summary = f"⚠️ {len(high_impact)} berita HIGH IMPACT terdeteksi. Volatilitas tinggi!"
    elif medium_impact:
        summary = f"📊 {len(medium_impact)} berita MEDIUM IMPACT. Perhatikan pergerakan."
    else:
        summary = "✅ Tidak ada berita high/medium impact. Kondisi normal."
    
    return {
        'sentiment': sentiment,
        'high_impact_count': len(high_impact),
        'medium_impact_count': len(medium_impact),
        'warnings': warnings[:5],  # Max 5 warnings
        'summary': summary,
        'all_news': news_list[:10]
    }

# =====================
# AI MARKET SUMMARY
# =====================

def generate_ai_summary(tech_data, news_analysis):
    """Generate AI summary dari semua data"""
    
    # Technical summary
    tech_parts = []
    
    # Trend
    if tech_data['trend_m5'] == tech_data['trend_m15'] == tech_data['trend_m30']:
        trend_text = f"TREND KONSISTEN {tech_data['trend_m5']}"
    else:
        trend_text = f"TREND BERCAMPUR (M5: {tech_data['trend_m5']}, M15: {tech_data['trend_m15']}, M30: {tech_data['trend_m30']})"
    tech_parts.append(trend_text)
    
    # RSI
    if tech_data['rsi'] > 70:
        rsi_text = f"Overbought (RSI: {tech_data['rsi']:.1f})"
    elif tech_data['rsi'] < 30:
        rsi_text = f"Oversold (RSI: {tech_data['rsi']:.1f})"
    else:
        rsi_text = f"Netral (RSI: {tech_data['rsi']:.1f})"
    tech_parts.append(rsi_text)
    
    # MACD
    macd_text = f"MACD {tech_data['macd']['trend']}"
    tech_parts.append(macd_text)
    
    # Volatility
    if tech_data['atr'] > 1.0:
        vol_text = f"Volatilitas TINGGI (ATR: {tech_data['atr']:.2f})"
    elif tech_data['atr'] > 0.5:
        vol_text = f"Volatilitas SEDANG (ATR: {tech_data['atr']:.2f})"
    else:
        vol_text = f"Volatilitas RENDAH (ATR: {tech_data['atr']:.2f})"
    tech_parts.append(vol_text)
    
    tech_summary = ", ".join(tech_parts)
    
    # News summary
    news_summary = news_analysis['summary']
    
    # Sentiment
    if news_analysis['sentiment'] == 'BULLISH':
        sentiment_text = "🔹 Sentimen berita cenderung BULLISH (mendukung XAUUSD naik)"
    elif news_analysis['sentiment'] == 'BEARISH':
        sentiment_text = "🔹 Sentimen berita cenderung BEARISH (mendukung XAUUSD turun)"
    else:
        sentiment_text = "🔹 Sentimen berita NEUTRAL (tidak ada bias jelas)"
    
    # Rekomendasi
    if news_analysis['high_impact_count'] >= 2:
        recommendation = "⚠️ HINDARI TRADING - Ada 2+ berita high impact, volatilitas ekstrim!"
    elif news_analysis['high_impact_count'] == 1:
        recommendation = "⚠️ KURANGI POSISI - Ada berita high impact, perhatikan volatilitas"
    elif news_analysis['medium_impact_count'] >= 2:
        recommendation = "📊 NORMAL TRADING - Ada berita medium impact, tetap waspada"
    elif tech_data['confidence'] >= 70 and news_analysis['sentiment'] != 'BEARISH':
        recommendation = "✅ AMBIL POSISI - Kondisi teknikal kuat, fundamental mendukung"
    elif tech_data['signal'] == 'NO TRADE':
        recommendation = "⏸️ TUNGGU - Tidak ada sinyal jelas, sabar"
    else:
        recommendation = "📊 TRADING NORMAL - Ikuti sinyal dengan manajemen risiko"
    
    # Combine
    summary = f"""
📊 AI MARKET SUMMARY:
─────────────────────
{tech_summary}
{news_summary}
{sentiment_text}

💡 Rekomendasi: {recommendation}
"""
    
    return summary.strip()

# =====================
# MAIN ANALYSIS
# =====================

def run_market_analysis():
    """Main analysis with technical + fundamental"""
    
    # Get data
    candles_m5 = get_cached_or_fetch("5min", 100)
    candles_m15 = get_cached_or_fetch("15min", 100)
    candles_m30 = get_cached_or_fetch("30min", 100)
    
    if not candles_m5:
        raise Exception("Gagal mendapatkan data market")
    
    closes_m5 = get_closes(candles_m5)
    closes_m15 = get_closes(candles_m15)
    closes_m30 = get_closes(candles_m30)
    
    current_price = closes_m5[0]
    
    # Technical Indicators
    ema20_m5 = calculate_ema(closes_m5, 20)
    ema50_m5 = calculate_ema(closes_m5, 50)
    ema20_m15 = calculate_ema(closes_m15, 20)
    ema50_m15 = calculate_ema(closes_m15, 50)
    ema20_m30 = calculate_ema(closes_m30, 20)
    ema50_m30 = calculate_ema(closes_m30, 50)
    
    rsi = calculate_rsi(closes_m5, 14)
    rsi_7 = calculate_rsi(closes_m5, 7)
    atr = calculate_atr(candles_m5, 14)
    macd = calculate_macd(closes_m5)
    bb = calculate_bollinger_bands(closes_m5)
    sr_levels = get_support_resistance_improved(candles_m5, current_price, atr)
    
    trend_m5 = "BULLISH 📈" if ema20_m5 > ema50_m5 else "BEARISH 📉"
    trend_m15 = "BULLISH 📈" if ema20_m15 > ema50_m15 else "BEARISH 📉"
    trend_m30 = "BULLISH 📈" if ema20_m30 > ema50_m30 else "BEARISH 📉"
    
    # Signal Generation
    signal = "NO TRADE"
    confidence = 50
    reason = []
    
    # Trend Analysis
    trend_score = 0
    if trend_m5 == trend_m15 == trend_m30:
        if trend_m5 == "BULLISH 📈":
            signal = "BUY"
            trend_score = 40
            reason.append("✅ Strong bullish ALL timeframes")
        else:
            signal = "SELL"
            trend_score = 40
            reason.append("✅ Strong bearish ALL timeframes")
    elif trend_m5 == trend_m15:
        if trend_m5 == "BULLISH 📈":
            signal = "BUY"
            trend_score = 30
            reason.append("✅ Bullish M5 & M15")
        else:
            signal = "SELL"
            trend_score = 30
            reason.append("✅ Bearish M5 & M15")
    else:
        reason.append("⚠️ Trend bercampur")
        trend_score = 10
    
    # RSI Filter
    rsi_score = 0
    if signal == "BUY":
        if rsi < 30:
            rsi_score = 25
            reason.append(f"✅ RSI Oversold ({rsi:.1f})")
        elif rsi < 40:
            rsi_score = 15
            reason.append(f"✅ RSI rendah ({rsi:.1f})")
        elif rsi > 70:
            signal = "NO TRADE"
            reason.append(f"❌ RSI Overbought ({rsi:.1f})")
            rsi_score = -10
        else:
            rsi_score = 10
            reason.append(f"✅ RSI netral ({rsi:.1f})")
    elif signal == "SELL":
        if rsi > 70:
            rsi_score = 25
            reason.append(f"✅ RSI Overbought ({rsi:.1f})")
        elif rsi > 60:
            rsi_score = 15
            reason.append(f"✅ RSI tinggi ({rsi:.1f})")
        elif rsi < 30:
            signal = "NO TRADE"
            reason.append(f"❌ RSI Oversold ({rsi:.1f})")
            rsi_score = -10
        else:
            rsi_score = 10
            reason.append(f"✅ RSI netral ({rsi:.1f})")
    
    # MACD
    macd_score = 0
    if signal == "BUY" and macd['trend'] == "BULLISH":
        macd_score = 20
        reason.append("✅ MACD bullish")
    elif signal == "SELL" and macd['trend'] == "BEARISH":
        macd_score = 20
        reason.append("✅ MACD bearish")
    
    # S/R
    sr_score = 0
    if signal == "BUY":
        if abs(current_price - sr_levels['support']) < atr:
            sr_score = 15
            reason.append(f"✅ Dekat Support ({sr_levels['support']:.2f})")
    elif signal == "SELL":
        if abs(sr_levels['resistance'] - current_price) < atr:
            sr_score = 15
            reason.append(f"✅ Dekat Resistance ({sr_levels['resistance']:.2f})")
    
    # BB
    bb_score = 0
    if signal == "BUY" and current_price < bb['lower']:
        bb_score = 10
        reason.append("✅ Harga di bawah BB lower")
    elif signal == "SELL" and current_price > bb['upper']:
        bb_score = 10
        reason.append("✅ Harga di atas BB upper")
    
    confidence = trend_score + rsi_score + macd_score + sr_score + bb_score
    
    if signal == "NO TRADE":
        confidence = max(10, confidence - 20)
    
    confidence = max(0, min(100, confidence))
    
    # Entry/SL/TP
    if signal == "BUY":
        entry = sr_levels['support'] + (atr * 0.3)
        sl = sr_levels['support'] - (atr * 0.5)
        tp = entry + (atr * 2)
        sl_distance = entry - sl
        tp_distance = tp - entry
        risk_reward = tp_distance / sl_distance if sl_distance > 0 else 0
    elif signal == "SELL":
        entry = sr_levels['resistance'] - (atr * 0.3)
        sl = sr_levels['resistance'] + (atr * 0.5)
        tp = entry - (atr * 2)
        sl_distance = sl - entry
        tp_distance = entry - tp
        risk_reward = tp_distance / sl_distance if sl_distance > 0 else 0
    else:
        entry = current_price
        sl = current_price
        tp = current_price
        sl_distance = 0
        tp_distance = 0
        risk_reward = 0
    
    entry = round(entry, 2)
    sl = round(sl, 2)
    tp = round(tp, 2)
    sl_distance = round(sl_distance, 2)
    tp_distance = round(tp_distance, 2)
    risk_reward = round(risk_reward, 2)
    
    if confidence >= 80:
        confidence_text = "SANGAT KUAT 🔥"
    elif confidence >= 65:
        confidence_text = "KUAT ✅"
    elif confidence >= 50:
        confidence_text = "SEDANG ⚠️"
    elif confidence >= 30:
        confidence_text = "LEMAH ❌"
    else:
        confidence_text = "HINDARI 🚫"
    
    # ===== NEWS ANALYSIS =====
    news_data = get_economic_news()
    news_analysis = analyze_news_sentiment(news_data)
    
    # Adjust confidence based on news
    if news_analysis['high_impact_count'] >= 2:
        confidence = max(10, confidence - 30)
        reason.append("⚠️ 2+ HIGH IMPACT news - kurangi posisi")
    elif news_analysis['high_impact_count'] == 1:
        confidence = max(10, confidence - 15)
        reason.append("⚠️ 1 HIGH IMPACT news - waspada")
    elif news_analysis['medium_impact_count'] >= 2:
        confidence = max(10, confidence - 5)
        reason.append("⚠️ MEDIUM IMPACT news terdeteksi")
    
    # Generate AI Summary
    tech_data = {
        'trend_m5': trend_m5,
        'trend_m15': trend_m15,
        'trend_m30': trend_m30,
        'rsi': rsi,
        'macd': macd,
        'atr': atr,
        'signal': signal,
        'confidence': confidence
    }
    ai_summary = generate_ai_summary(tech_data, news_analysis)
    
    return {
        'current_price': current_price,
        'atr': atr,
        'rsi': rsi,
        'rsi_7': rsi_7,
        'trend_m5': trend_m5,
        'trend_m15': trend_m15,
        'trend_m30': trend_m30,
        'macd': macd,
        'bb': bb,
        'support': sr_levels['support'],
        'resistance': sr_levels['resistance'],
        'signal': signal,
        'entry': entry,
        'sl': sl,
        'tp': tp,
        'sl_distance': sl_distance,
        'tp_distance': tp_distance,
        'risk_reward': risk_reward,
        'confidence': confidence,
        'confidence_text': confidence_text,
        'reason': "\n".join(reason[:6]),
        'news': news_analysis,
        'ai_summary': ai_summary
    }

# =====================
# TELEGRAM HANDLERS
# =====================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "🤖 XAUUSD AI Trading Bot\n\n"
        "Gunakan /analyze untuk analisis lengkap\n"
        "Masukkan balance dalam USD\n"
        "💰 Minimal: $10 USD"
    )

async def analyze(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    waiting_balance.add(user_id)
    
    await update.message.reply_text(
        "💰 Masukkan saldo Anda dalam USD\n\n"
        "Contoh: 1000\n"
        "Minimal: $10 USD"
    )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text
    
    if user_id not in waiting_balance:
        return
    
    try:
        balance = float(text)
        if balance < 10:
            await update.message.reply_text(
                "❌ Balance minimal $10 USD"
            )
            return
    except ValueError:
        await update.message.reply_text(
            "❌ Masukkan angka yang valid!"
        )
        return
    
    waiting_balance.remove(user_id)
    user_balance[user_id] = balance
    
    await update.message.reply_text(
        "🔍 Menganalisis market + berita...\n"
        "Mohon tunggu sebentar ⏳"
    )
    
    try:
        result = run_market_analysis()
        
        position = calculate_position(
            balance,
            result['entry'],
            result['sl'],
            RISK_PERCENT
        )
        
        # Format output
        output = f"""📊 XAUUSD AI TRADING SYSTEM

💰 Balance: ${balance:.2f}
💵 Harga: {result['current_price']:.2f}

📊 INDIKATOR:
ATR: {result['atr']:.2f}
RSI (14): {result['rsi']:.1f}
RSI (7): {result['rsi_7']:.1f}
MACD: {result['macd']['trend']}
BB Width: {result['bb']['width']:.2f}

📈 TREND:
M5 : {result['trend_m5']}
M15: {result['trend_m15']}
M30: {result['trend_m30']}

🏛️ SUPPORT/RESISTANCE:
Support: {result['support']:.2f}
Resistance: {result['resistance']:.2f}

📰 BERITA FUNDAMENTAL:
{result['news']['summary']}
"""
        
        # Tambahkan warning jika ada
        if result['news']['warnings']:
            output += "\n⚠️ PERINGATAN:\n"
            for warning in result['news']['warnings'][:3]:
                output += f"• {warning}\n"
        
        output += f"""
🎯 SIGNAL: {result['signal']}
Confidence: {result['confidence']}% {result['confidence_text']}

📝 ALASAN:
{result['reason']}

📌 LEVEL:
Entry: {result['entry']:.2f}
SL: {result['sl']:.2f}
TP: {result['tp']:.2f}
SL Distance: {result['sl_distance']:.2f} points
Risk/Reward: {result['risk_reward']}

⚖️ RISK MANAGEMENT:
Risk: {RISK_PERCENT}% (${position['risk_amount']:.2f})
Lot: {position['lot']:.2f}
Potential Profit: ${position['potential_profit']:.2f}

{result['ai_summary']}

📌 Catatan:
• Trading dengan bijak! 🚀
• Selalu update berita terbaru
• Jangan overtrading
"""
        
        await update.message.reply_text(output)
        
        # Kirim notifikasi jika ada high impact news (opsional)
        if result['news']['high_impact_count'] >= 1:
            warning_msg = f"⚠️ PERINGATAN: {result['news']['high_impact_count']} berita HIGH IMPACT terdeteksi!\n"
            for warning in result['news']['warnings']:
                if 'HIGH IMPACT' in warning:
                    warning_msg += f"\n{warning}"
            warning_msg += "\n\n📌 HATI-HATI dengan volatilitas tinggi!"
            await update.message.reply_text(warning_msg)
        
    except Exception as e:
        await update.message.reply_text(
            f"❌ Error:\n{str(e)}\n\n"
            "Coba lagi nanti"
        )

# =====================
# MAIN
# =====================

def main():
    app = Application.builder().token(TOKEN).build()
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("analyze", analyze))
    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_message
        )
    )
    
    print("🤖 XAUUSD AI Trading Bot Aktif...")
    print("📊 Cache duration: 30 detik")
    print("📰 News cache: 1 jam")
    print("✅ Tekan Ctrl+C untuk berhenti")
    
    app.run_polling()

if __name__ == "__main__":
    main()
