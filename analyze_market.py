from core.bybit_client import BybitClient
from config import Config
import time

def calculate_rsi(prices, period=14):
    if len(prices) < period + 1:
        return 50.0 # Not enough data
    
    gains = []
    losses = []
    
    for i in range(1, len(prices)):
        delta = prices[i] - prices[i-1]
        if delta > 0:
            gains.append(delta)
            losses.append(0)
        else:
            gains.append(0)
            losses.append(abs(delta))
            
    # Simple MMA for RSI to match standard
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    
    for i in range(period, len(prices)-1):
        delta = prices[i+1] - prices[i]
        if delta > 0:
            gain = delta
            loss = 0
        else:
            gain = 0
            loss = abs(delta)
            
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        
    if avg_loss == 0:
        return 100.0
    
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))

def calculate_sma(prices, period=50):
    if len(prices) < period:
        return prices[-1]
    return sum(prices[-period:]) / period

def analyze_market():
    client = BybitClient()
    
    for symbol in Config.SYMBOLS:
        print(f"\n--- Market Analysis: {symbol} ---")
        # 1. Fetch K-Lines
        try:
            response = client.session.get_kline(
                category="linear",
                symbol=symbol,
                interval=Config.TIMEFRAME,
                limit=100
            )
        except Exception as e:
            print(f"Error: {e}")
            continue

        if response['retCode'] != 0:
            print("Failed to fetch klines")
            continue

        # Data is [time, open, high, low, close, ...]
        # Newest first
        candles = response['result']['list']
        # Reverse to Oldest -> Newest
        candles.reverse()
        
        closes = [float(c[4]) for c in candles]
        highs = [float(c[2]) for c in candles]
        lows = [float(c[3]) for c in candles]
        
        current_price = closes[-1]
        
        # Calculate Indicators
        rsi = calculate_rsi(closes)
        sma = calculate_sma(closes, 50)
        
        # Estimate Volatility (High - Low) / Close
        recent_range = sum([(h-l)/c for h,l,c in zip(highs[-10:], lows[-10:], closes[-10:])]) / 10
        
        print(f"Time: {time.ctime(int(candles[-1][0])/1000)}")
        print(f"Current Price: {current_price}")
        print(f"RSI (14): {rsi:.2f}")
        print(f"SMA (50): {sma:.2f}")
        print(f"Recent Volatility: {recent_range:.4f}")
        
        print("\n--- Insight ---")
        
        if current_price > sma:
            print("Trend: BULLISH (Above SMA 50)")
        else:
            print("Trend: BEARISH (Below SMA 50)")
            
        if rsi > 70:
            print("RSI Status: OVERBOUGHT (Beware of Longs)")
        elif rsi < 30:
            print("RSI Status: OVERSOLD (Beware of Shorts)")
        else:
            print("RSI Status: NEUTRAL")
            
        if recent_range > 0.01: # >1% movement per candle
            print("Volatility: HIGH -> Grid risks breakout.")
        else:
            print("Volatility: LOW -> Grid is suitable.")

if __name__ == "__main__":
    analyze_market()
