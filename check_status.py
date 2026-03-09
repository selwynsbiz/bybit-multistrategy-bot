from core.bybit_client import BybitClient
from config import Config

def check_status():
    print("--- Bybit Bot Status Check ---")
    client = BybitClient()
    
    # 1. Check Balance
    balance = client.get_wallet_balance()
    if balance:
        print(f"Equity: {balance.get('equity')} USDT")
        print(f"Available: {balance.get('available_balance')} USDT")
    
    for symbol in Config.SYMBOLS:
        print(f"\n--- {symbol} ---")
        # 2. Check Open Orders
        try:
            response = client.session.get_open_orders(category="linear", symbol=symbol)
            if response['retCode'] == 0:
                orders = response['result']['list']
                print(f"Open Orders Count: {len(orders)}")
                if orders:
                    print("Top 5 Orders:")
                    for o in orders[:5]:
                        print(f" - {o['side']} {o['qty']} @ {o['price']} ({o['orderStatus']})")
            else:
                print(f"Error fetching orders: {response}")
        except Exception as e:
            print(f"Exception: {e}")

        # 3. Check Positions
        try:
            response = client.session.get_positions(category="linear", symbol=symbol)
            if response['retCode'] == 0:
                positions = response['result']['list']
                for p in positions:
                    size = float(p['size'])
                    if size > 0:
                        print(f"Position: {p['side']} {size} @ Entry {p['avgPrice']}")
                        pnl = p.get('unrealizedPnl', '0')
                        print(f"Unrealized PnL: {pnl} USDT")
                    else:
                        print("No active position.")
        except Exception as e:
            print(f"Exception fetching positions: {e}")

if __name__ == "__main__":
    check_status()
