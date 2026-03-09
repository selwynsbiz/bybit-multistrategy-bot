from core.bybit_client import BybitClient
from config import Config

def cancel_all():
    print(f"Cancelling all orders for {Config.SYMBOLS}...")
    client = BybitClient()
    for symbol in Config.SYMBOLS:
        client.cancel_all_orders(symbol)
    print("Done.")

if __name__ == "__main__":
    cancel_all()
