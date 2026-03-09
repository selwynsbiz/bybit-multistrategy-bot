import logging
import asyncio
from pybit.unified_trading import HTTP
from pybit.exceptions import InvalidRequestError
from config import Config

logger = logging.getLogger("BybitClient")

class BybitClient:
    def __init__(self):
        self.session = HTTP(
            testnet=Config.IS_TESTNET,
            api_key=Config.API_KEY,
            api_secret=Config.API_SECRET,
        )
        logger.info(f"Initialized BybitClient in {Config.TRADING_MODE} mode.")

    def get_wallet_balance(self):
        """Fetch Unified Account Wallet Balance."""
        try:
            response = self.session.get_wallet_balance(
                accountType="UNIFIED",
                coin="USDT"
            )
            if response['retCode'] == 0:
                logger.info(f"Wallet Balance Response: {response}")
                coins = response['result']['list'][0]['coin']
                for coin in coins:
                    if coin['coin'] == "USDT":
                        return {
                            "equity": float(coin.get('equity', 0)),
                            "available_balance": float(coin.get('walletBalance', 0)),
                            "unrealized_pnl": float(coin.get('unrealizedPnl', 0))
                        }
            return None
        except Exception as e:
            logger.error(f"Error fetching wallet balance: {e}")
            return None

    def get_tickers(self, symbol):
        """Fetch current ticker data."""
        try:
            response = self.session.get_tickers(
                category="linear",
                symbol=symbol
            )
            if response['retCode'] == 0:
                return response['result']['list'][0]
        except Exception as e:
            logger.error(f"Error fetching ticker for {symbol}: {e}")
            return None

    def place_order(self, symbol, side, qty, price=None, order_type="Limit"):
        """Place an order with Risk checks passed."""
        try:
            if qty <= 0:
                raise ValueError("Quantity must be positive")
                
            params = {
                "category": "linear",
                "symbol": symbol,
                "side": side.capitalize(),
                "orderType": order_type.capitalize(),
                "qty": str(qty),
            }
            if price:
                params["price"] = str(price)
            
            logger.info(f"Placing Order: {params}")
            response = self.session.place_order(**params)
            return response
        except InvalidRequestError as e:
            logger.error(f"Bybit API Error: {e}")
            return None
        except Exception as e:
            logger.error(f"Order Placement Error: {e}")
            return None

    def cancel_all_orders(self, symbol):
        """Cancel all open orders for a symbol."""
        try:
            return self.session.cancel_all_orders(
                category="linear",
                symbol=symbol
            )
        except Exception as e:
            logger.error(f"Error cancelling orders: {e}")
            return None

    def get_positions(self, symbol):
        """Get all open positions for a symbol."""
        try:
            response = self.session.get_positions(
                category="linear",
                symbol=symbol
            )
            if response['retCode'] == 0:
                return response['result']['list']
            return []
        except Exception as e:
            logger.error(f"Error fetching positions for {symbol}: {e}")
            return []

    def close_all_positions(self, symbols):
        """
        Emergency: Market-close ALL open positions for given symbols.
        Called automatically by the kill switch.
        """
        logger.critical("KILL SWITCH: Closing all positions via market orders...")
        for symbol in symbols:
            try:
                positions = self.get_positions(symbol)
                for pos in positions:
                    size = float(pos.get('size', 0))
                    side = pos.get('side', '')
                    if size == 0 or side == '':
                        logger.info(f"{symbol}: No open position to close.")
                        continue
                    close_side = "Sell" if side == "Buy" else "Buy"
                    logger.critical(
                        f"Kill Switch: Closing {side} {size} {symbol} "
                        f"via {close_side} market order..."
                    )
                    resp = self.session.place_order(
                        category="linear",
                        symbol=symbol,
                        side=close_side,
                        orderType="Market",
                        qty=str(size),
                        reduceOnly=True,
                    )
                    if resp and resp.get('retCode') == 0:
                        logger.critical(f"Kill Switch: {symbol} position CLOSED successfully.")
                    else:
                        logger.error(f"Kill Switch: Failed to close {symbol}: {resp}")
            except Exception as e:
                logger.error(f"Kill Switch: Error closing {symbol}: {e}")
