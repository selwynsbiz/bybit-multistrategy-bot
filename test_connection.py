import asyncio
from core.bybit_client import BybitClient
from config import Config

def test_connection():
    print("--- Bybit Connection Test ---")
    print(f"Mode: {Config.TRADING_MODE}")
    
    client = BybitClient()
    
    # 1. Test Wallet Balance (Private Endpoint)
    print("\n1. Fetching Wallet Balance...")
    balance = client.get_wallet_balance()
    if balance:
        print("✅ Success!")
        print(f"   Equity: {balance.get('equity')} USDT")
        print(f"   Available: {balance.get('available_balance')} USDT")
    else:
        print("❌ Failed to fetch balance. Check API Keys or Account Type.")

    # 2. Test Ticker (Public Endpoint)
    print("\n2. Fetching Market Ticker (BTCUSDT)...")
    ticker = client.get_tickers("BTCUSDT")
    if ticker:
        print("✅ Success!")
        print(f"   Last Price: {ticker.get('lastPrice')}")
    else:
        print("❌ Failed to fetch ticker.")

if __name__ == "__main__":
    test_connection()
