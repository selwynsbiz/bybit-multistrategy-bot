import logging
import time
from typing import Dict, List, Optional
from core.bybit_client import BybitClient
from core.risk_manager import RiskManager
from config import Config

logger = logging.getLogger("OrderManager")

class OrderManager:
    """
    Manages the lifecycle of orders.
    Key responsibilities:
    1. Placing orders (via BybitClient) with Risk Check.
    2. Tracking open orders (Local Cache).
    3. Reconciling with Exchange state.
    4. cancelling orders.
    """
    def __init__(self, client: BybitClient, risk_manager: RiskManager):
        self.client = client
        self.risk_manager = risk_manager
        self.open_orders: Dict[str, dict] = {} # order_id -> order_info
        self.filled_orders: List[dict] = []
        # Fill callbacks: symbol -> callable(symbol, side, price, qty)
        self.fill_callbacks: Dict[str, object] = {}

    def place_order(self, symbol: str, side: str, qty: float, price: float = None) -> Optional[str]:
        """
        Places an order and tracks it.
        Returns order_id if successful, None otherwise.
        """
        # 1. Prepare Order
        order_params = {
            "symbol": symbol,
            "side": side,
            "qty": qty,
            "price": price,
            "orderType": "Limit" if price else "Market"
        }

        # 2. Risk Check
        if not self.risk_manager.check_order(order_params):
            logger.warning("Order blocked by Risk Manager.")
            return None

        # 3. Execute
        response = self.client.place_order(symbol, side, qty, price, order_params["orderType"])
        
        # 4. Handle Response
        if response and response['retCode'] == 0:
            order_id = response['result']['orderId']
            logger.info(f"Order Placed: {order_id}")
            
            # Cache it
            self.open_orders[order_id] = {
                "symbol": symbol,
                "side": side,
                "qty": qty,
                "price": price,
                "status": "New",
                "timestamp": time.time()
            }
            return order_id
        
        logger.error(f"Failed to place order: {response}")
        return None

    def register_fill_callback(self, symbol: str, callback):
        """
        Register a callback to be invoked when an order for `symbol` is fully filled.
        Signature: callback(symbol: str, side: str, price: float, qty: float)
        """
        self.fill_callbacks[symbol] = callback
        logger.info(f"Fill callback registered for {symbol}")

    def cancel_order(self, symbol: str, order_id: str):
        """Cancel a specific order."""
        logger.info(f"Cancelling Order: {order_id}")
        response = self.client.session.cancel_order(category="linear", symbol=symbol, orderId=order_id)
        if response and response['retCode'] == 0:
            if order_id in self.open_orders:
                del self.open_orders[order_id]
            return True
        return False

    def get_open_orders(self, symbol: str) -> Dict[str, dict]:
        """Return open orders for a specific symbol."""
        return {k: v for k, v in self.open_orders.items() if v['symbol'] == symbol}

    def cancel_all(self, symbol: str):
        """Cancel all orders for a symbol."""
        logger.info(f"Cancelling ALL orders for {symbol}")
        self.client.cancel_all_orders(symbol)
        # Clear local cache for this symbol only
        to_remove = [k for k, v in self.open_orders.items() if v['symbol'] == symbol]
        for k in to_remove:
            del self.open_orders[k]

    def sync_from_exchange(self, symbol: str):
        """
        Rebuild the local open_orders cache for a symbol from the live exchange.
        Call this on startup and before placing a new grid to prevent duplicates.
        """
        try:
            response = self.client.session.get_open_orders(
                category="linear", symbol=symbol, limit=50
            )
            if response and response['retCode'] == 0:
                # Remove stale cache entries for this symbol
                stale = [k for k, v in self.open_orders.items() if v['symbol'] == symbol]
                for k in stale:
                    del self.open_orders[k]

                # Rebuild from exchange data
                orders = response['result'].get('list', [])
                for o in orders:
                    order_id = o['orderId']
                    self.open_orders[order_id] = {
                        "symbol": o['symbol'],
                        "side": o['side'],
                        "qty": float(o['qty']),
                        "price": float(o['price']) if o.get('price') else None,
                        "status": o['orderStatus'],
                        "timestamp": time.time()
                    }
                logger.info(f"[Sync] {symbol}: {len(orders)} orders loaded from exchange.")
            else:
                logger.warning(f"[Sync] Failed to fetch open orders for {symbol}: {response}")
        except Exception as e:
            logger.error(f"[Sync] Exception syncing orders for {symbol}: {e}")

    def on_order_update(self, message: dict):
        """
        Callback for WebSocket Execution Reports.
        Removes filled orders from the local cache so the grid knows to refresh.
        """
        try:
            data_list = message.get('data', [])
            for exec_data in data_list:
                symbol = exec_data.get('symbol')
                side = exec_data.get('side')
                qty = exec_data.get('execQty')
                price = exec_data.get('execPrice')
                order_id = exec_data.get('orderId')
                order_status = exec_data.get('orderStatus', '')
                leaves_qty = float(exec_data.get('leavesQty', 1))  # Remaining unfilled qty

                logger.info(f"🚀 EXECUTION: {side} {symbol} {qty} @ {price} (OrdID: {order_id}, Status: {order_status})")

                # If order is fully filled or cancelled, remove from local cache
                if leaves_qty == 0 or order_status in ('Filled', 'Cancelled', 'Rejected', 'Deactivated'):
                    if order_id in self.open_orders:
                        del self.open_orders[order_id]
                        logger.info(f"✅ Order {order_id} removed from cache (Status: {order_status}, LeavesQty: {leaves_qty})")

                # Invoke fill-and-replace callback on a FULL FILL
                if order_status == 'Filled' and leaves_qty == 0:
                    cb = self.fill_callbacks.get(symbol)
                    if cb and price and qty:
                        try:
                            cb(symbol, side, float(price), float(qty))
                        except Exception as cb_err:
                            logger.error(f"Fill callback error for {symbol}: {cb_err}")

        except Exception as e:
            logger.error(f"Error processing execution update: {e}")
