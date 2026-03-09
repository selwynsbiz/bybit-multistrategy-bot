"""
Emergency script to close ALL open positions using market orders.
Run this to immediately exit SOL, BTC, and ETH positions.
"""
from pybit.unified_trading import HTTP
from config import Config

session = HTTP(
    testnet=Config.IS_TESTNET,
    api_key=Config.API_KEY,
    api_secret=Config.API_SECRET,
)

SYMBOLS = Config.SYMBOLS

print("=" * 50)
print("CLOSING ALL OPEN POSITIONS")
print("=" * 50)

for symbol in SYMBOLS:
    try:
        # Get current position
        resp = session.get_positions(category="linear", symbol=symbol)
        positions = resp["result"]["list"]

        for pos in positions:
            size = float(pos.get("size", 0))
            side = pos.get("side", "")

            if size == 0 or side == "":
                print(f"{symbol}: No open position.")
                continue

            # To close: if Long → Sell, if Short → Buy
            close_side = "Sell" if side == "Buy" else "Buy"

            print(f"{symbol}: Closing {side} {size} via {close_side} market order...")

            close_resp = session.place_order(
                category="linear",
                symbol=symbol,
                side=close_side,
                orderType="Market",
                qty=str(size),
                reduceOnly=True,
            )

            if close_resp["retCode"] == 0:
                print(f"  OK: {symbol} position closed successfully!")
            else:
                print(f"  FAILED: {symbol} - {close_resp['retMsg']}")

    except Exception as e:
        print(f"  ERROR closing {symbol}: {e}")

print("=" * 50)
print("Done. Check Bybit to confirm positions are closed.")
print("=" * 50)
