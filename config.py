import os
from dotenv import load_dotenv

# Load secrets from .env
load_dotenv()

class Config:
    # --- Exchange Settings ---
    API_KEY = os.getenv("BYBIT_API_KEY")
    API_SECRET = os.getenv("BYBIT_API_SECRET")
    TRADING_MODE = os.getenv("TRADING_MODE", "PAPER").upper()
    IS_TESTNET = TRADING_MODE == "PAPER"
    
    # Bybit V5 URLs
    MAINNET_HTTP = "https://api.bybit.com"
    MAINNET_WS_PUBLIC = "wss://stream.bybit.com/v5/public/linear"
    MAINNET_WS_PRIVATE = "wss://stream.bybit.com/v5/private"
    
    TESTNET_HTTP = "https://api-testnet.bybit.com"
    TESTNET_WS_PUBLIC = "wss://stream-testnet.bybit.com/v5/public/linear"
    TESTNET_WS_PRIVATE = "wss://stream-testnet.bybit.com/v5/private"

    # --- Trading Settings ---
    SYMBOLS = ["SOLUSDT", "BTCUSDT", "ETHUSDT"]  # Multi-Asset Support
    TIMEFRAME = "15"    # Minutes
    LEVERAGE = 5        # Max Leverage
    
    # --- Risk Management ---
    MAX_POSITION_SIZE_USD = 23000.0 # Adjusted for $4744 equity (~$4744 * 5 = $23720)
    MAX_DRAWDOWN_PCT = 0.05       # Kill switch if equity drops 5%
    STOP_LOSS_PCT = 0.02          # Max loss per position (2%)
    MAX_OPEN_ORDERS = 20          # Per Symbol
    MAX_UNREALISED_LOSS_USD = -150.0  # Circuit breaker: pause new BUY orders if total unrealised PnL < this

    # --- Strategy Settings (Dynamic Grid) ---
    # Base Defaults
    GRID_LEVELS = 20
    BEARISH_GRID_LEVELS = 10      # Reduced levels when trend is BEARISH (saves margin)
    GRID_SPACING_PCT = 0.010 # 1.0% Spacing default

    # Per-Symbol Config (Overrides)
    # 'strategy' key controls which strategy class is loaded for that symbol:
    #   'grid'         -> MasterGrid   (SOLUSDT — high volatility, range-bound)
    #   'trend'        -> TrendFollower (BTCUSDT — EMA crossover, macro trend)
    #   'rsi_momentum' -> RSIMomentum  (ETHUSDT — RSI reversal signals)
    SYMBOL_CONFIG = {
        "SOLUSDT": {
            "strategy": "grid",
            "qty": 5.0,       # ~$437 per order (5x SOL @ ~$87)
            "spacing": 0.01,  # 1.0% (High Volatility)
            "levels": 20,     # Restored from 12 — safe at $5257 equity (~62% IM)
            "decimals": 3
        },
        "BTCUSDT": {
            "strategy": "trend",
            "qty": 0.010,     # ~$681 per order (0.010 BTC @ ~$68k)
            "spacing": 0.005, # 0.5% (Lower Volatility — not used by TrendFollower)
            "levels": 20,
            "decimals": 1
        },
        "ETHUSDT": {
            "strategy": "rsi_momentum",
            "qty": 0.10,      # ~$206 per order (0.10 ETH @ ~$2060)
            "spacing": 0.008, # 0.8% (not used by RSIMomentum)
            "levels": 20,
            "decimals": 2
        }
    }

    # --- RSI Momentum Strategy Settings (ETHUSDT) ---
    RSI_MOMENTUM_CONFIG = {
        "rsi_period":       14,    # RSI lookback period
        "oversold":         30,    # Entry threshold — long on cross-above
        "overbought":       70,    # Entry threshold — short on cross-below
        "take_profit_pct":  0.015, # 1.5% take profit
        "stop_loss_pct":    0.0075,# 0.75% stop loss
        "sl_cooldown_hours":4,     # Hours to pause after a stop-loss hit
    }

    # --- EMA Trend Follower Strategy Settings (BTCUSDT) ---
    TREND_FOLLOWER_CONFIG = {
        "ema_fast":         9,     # Fast EMA period
        "ema_slow":         21,    # Slow EMA period
        "stop_loss_pct":    0.02,  # 2% stop loss (wider — trend needs room to breathe)
        "sl_cooldown_hours":4,     # Hours to pause after a stop-loss hit
    }
