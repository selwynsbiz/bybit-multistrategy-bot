"""
Manual Override Script — Bybit Bot
===================================
Run this ANY TIME to take protective action on a specific symbol or the whole account.

USAGE EXAMPLES:
  python manual_override.py pause BTCUSDT        # Cancel all BTC orders, block new ones
  python manual_override.py pause all            # Pause ALL symbols
  python manual_override.py resume BTCUSDT       # Lift the pause flag
  python manual_override.py resume all           # Resume all symbols
  python manual_override.py status               # Show current override flags

HOW IT WORKS:
  Writes a flag file (override_flags.json) that the bot reads on every tick.
  When a symbol is paused, the bot will cancel all orders for it and skip
  placing new ones until you run 'resume'.
"""

import json
import os
import sys
import time
from config import Config
from core.bybit_client import BybitClient

FLAGS_FILE = os.path.join(os.path.dirname(__file__), "override_flags.json")


def load_flags():
    if os.path.exists(FLAGS_FILE):
        with open(FLAGS_FILE, "r") as f:
            return json.load(f)
    return {"paused_symbols": [], "updated_at": None}


def save_flags(flags):
    flags["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(FLAGS_FILE, "w") as f:
        json.dump(flags, f, indent=2)
    print(f"[Override] Flags saved to {FLAGS_FILE}")


def do_pause(symbol: str):
    flags = load_flags()
    client = BybitClient()

    targets = Config.SYMBOLS if symbol.lower() == "all" else [symbol.upper()]

    for sym in targets:
        if sym not in flags["paused_symbols"]:
            flags["paused_symbols"].append(sym)

        # Immediately cancel all open orders for the symbol
        print(f"[Override] Cancelling all open orders for {sym}...")
        resp = client.cancel_all_orders(sym)
        if resp and resp.get("retCode") == 0:
            print(f"[Override] ✅ {sym} orders cancelled.")
        else:
            print(f"[Override] ⚠️  Could not cancel {sym} orders: {resp}")

    save_flags(flags)
    print(f"[Override] 🛑 PAUSED: {targets}. Bot will skip new orders for these symbols.")
    print("[Override] Run 'python manual_override.py status' to confirm.")


def do_resume(symbol: str):
    flags = load_flags()
    targets = Config.SYMBOLS if symbol.lower() == "all" else [symbol.upper()]

    for sym in targets:
        if sym in flags["paused_symbols"]:
            flags["paused_symbols"].remove(sym)

    save_flags(flags)
    print(f"[Override] ✅ RESUMED: {targets}. Bot will place orders again next tick.")


def do_status():
    flags = load_flags()
    print("\n=== Manual Override Status ===")
    if flags["paused_symbols"]:
        print(f"  Paused symbols : {flags['paused_symbols']}")
    else:
        print("  No symbols paused — bot running normally.")
    print(f"  Last updated   : {flags.get('updated_at', 'never')}")
    print()


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)

    cmd = sys.argv[1].lower()

    if cmd == "status":
        do_status()
    elif cmd == "pause" and len(sys.argv) >= 3:
        do_pause(sys.argv[2])
    elif cmd == "resume" and len(sys.argv) >= 3:
        do_resume(sys.argv[2])
    else:
        print(__doc__)
        sys.exit(1)
