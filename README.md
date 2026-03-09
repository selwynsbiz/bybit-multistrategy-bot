# Bybit Multi-Strategy Trading Bot

A production-grade algorithmic trading system built for the Bybit V5 API. This bot features a multi-strategy architecture, real-time WebSocket market data integration, strict risk management protocols, and resilient auto-healing capabilities.

## Architecture & Features

### 🧠 Multi-Strategy Engine
Dispatches different trading logic to different crypto pairs simultaneously based on market conditions:
* **MasterGrid (SOLUSDT):** Dynamic grid trading for range-bound, high-volatility assets.
* **TrendFollower (BTCUSDT):** Dual-EMA crossover logic (9/21 period) for directional momentum capture.
* **RSIMomentum (ETHUSDT):** Oversold/Overbought reversal fading using 14-period RSI calculations.

### 🛡️ Institutional-Grade Risk Management
* **Account Kill Switch:** Global unified drawdown limit that automatically market-closes all open positions and halts trading if equity drops beyond the set threshold (e.g., 5%).
* **Circuit Breakers:** Pauses new entries when unrealised PnL threshold is breached.
* **Stop-Loss Cooldowns:** Enforces a mandatory timeout (e.g., 4 hours) after a stop-loss hit to prevent chop/revenge trading.
* **Manual Override:** Inject manual pauses (`manual_override.py`) on any symbol without restarting the bot.

### 🔌 Resilient Infrastructure
* **WebSocket Heartbeat:** Monitors ticker freshness continuously. Automatically reconstructs connection and restores subscriptions if the Bybit stream drops or goes stale.
* **Watchdog Service (`watchdog.ps1`):** Independent daemon that runs the bot, catches unhandled exits/crashes, and auto-restarts within 10 seconds.
* **Thread-Safe Data Layer:** Caches Level-1 orderbook and ticker data for split-second strategy evaluations.

## Prerequisites

* Python 3.10+
* Bybit API Keys (Unified Trading Account enabled)
* `pybit` (Official SDK) and `python-dotenv`

## Installation & Setup

1. **Clone and Configure**
   ```bash
   git clone <repository-url>
   cd Bybit_Bot
   pip install -r requirements.txt
   cp .env.example .env
   ```
2. **Add API Keys**
   Edit `.env` to include your Bybit API keys and set `TRADING_MODE=PAPER` (for Testnet) or `LIVE`.

3. **Configure the Strategies**
   Adjust asset allocations, grid spacing, EMA periods, and risk tolerances in `config.py`.

4. **Run**
   ```bash
   python main.py
   # Or, for 24/7 resilience on Windows:
   powershell -File watchdog.ps1
   ```

## Disclaimer
This software is for educational purposes only. Cryptocurrency trading involves massive risk, and this system does not guarantee profit. Do not deploy live without rigorous backtesting and forward-testing on the Bybit Testnet.
