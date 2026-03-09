import logging
import threading
import time

from pybit.unified_trading import WebSocket
from config import Config

logger = logging.getLogger("MarketData")

# How long (seconds) with no ticker update before we consider the WS dead
_STALE_THRESHOLD = 60
# How often the heartbeat thread checks for stale data
_HEARTBEAT_INTERVAL = 30


class MarketDataService:
    """
    Manages public (ticker) and private (execution) WebSocket streams.

    Auto-reconnect: A background heartbeat thread checks every 30s whether
    each subscribed symbol has received a fresh ticker in the last 60s.
    If any symbol is stale the entire WebSocket layer is torn down and
    rebuilt — all subscriptions are restored automatically.
    """

    def __init__(self):
        self._subscribed_symbols: list[str] = []
        self._execution_callback = None

        self.tickers: dict = {}          # symbol -> {bid, ask, last}
        self._last_ticker_ts: dict = {}  # symbol -> unix timestamp of last update
        self.orderbooks: dict = {}

        # Active WS handles (replaced on reconnect)
        self.ws = None
        self.private_ws = None

        # Reconnect guard
        self._reconnecting = False
        self._lock = threading.Lock()

        # Start heartbeat thread
        self._stop_heartbeat = threading.Event()
        self._hb_thread = threading.Thread(
            target=self._heartbeat_loop, daemon=True, name="WS-Heartbeat"
        )
        self._hb_thread.start()
        logger.info("MarketDataService initialised with auto-reconnect heartbeat.")

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def start(self):
        """Initialise WebSocket connections (called once at startup)."""
        logger.info("Starting Market Data Service (Public & Private)...")
        self._connect()

    def subscribe(self, symbol: str):
        """Subscribe to public ticker for a symbol."""
        if symbol not in self._subscribed_symbols:
            self._subscribed_symbols.append(symbol)
        logger.info(f"Subscribing to ticker: {symbol}")
        if self.ws:
            self.ws.ticker_stream(symbol=symbol, callback=self._handle_ticker)

    def subscribe_private(self, callback):
        """Subscribe to private execution/order stream."""
        logger.info("Subscribing to Private Execution Stream...")
        self._execution_callback = callback
        if self.private_ws:
            self.private_ws.execution_stream(callback=self._handle_execution)

    def get_price(self, symbol: str):
        return self.tickers.get(symbol, {}).get('last')

    def get_spread(self, symbol: str):
        ticker = self.tickers.get(symbol)
        if ticker:
            return ticker['ask'] - ticker['bid']
        return 0.0

    # ------------------------------------------------------------------
    # Internal: Connection Management
    # ------------------------------------------------------------------

    def _connect(self):
        """Create fresh WS objects and re-subscribe to all topics."""
        logger.info("Connecting WebSockets...")
        try:
            self.ws = WebSocket(
                testnet=Config.IS_TESTNET,
                channel_type="linear",
            )
            self.private_ws = WebSocket(
                testnet=Config.IS_TESTNET,
                channel_type="private",
                api_key=Config.API_KEY,
                api_secret=Config.API_SECRET,
            )

            # Re-subscribe public streams
            for symbol in self._subscribed_symbols:
                logger.info(f"Re-subscribing public ticker: {symbol}")
                self.ws.ticker_stream(symbol=symbol, callback=self._handle_ticker)

            # Re-subscribe private stream
            if self._execution_callback:
                logger.info("Re-subscribing private execution stream...")
                self.private_ws.execution_stream(callback=self._handle_execution)

            logger.info("WebSocket connections established.")
        except Exception as e:
            logger.error(f"WebSocket connect error: {e}")

    def _reconnect(self, reason: str):
        """Tear down and rebuild all WebSocket connections."""
        with self._lock:
            if self._reconnecting:
                return   # Another thread is already reconnecting
            self._reconnecting = True

        logger.warning(f"[Reconnect] Triggered — reason: {reason}")
        try:
            # Gracefully close existing connections
            try:
                if self.ws:
                    self.ws.exit()
            except Exception:
                pass
            try:
                if self.private_ws:
                    self.private_ws.exit()
            except Exception:
                pass

            time.sleep(3)   # Brief pause before reconnecting
            self._connect()

            # Reset stale timestamps so heartbeat doesn't re-trigger immediately
            now = time.time()
            for symbol in self._subscribed_symbols:
                self._last_ticker_ts[symbol] = now

            logger.info("[Reconnect] Complete — all streams restored.")
        except Exception as e:
            logger.error(f"[Reconnect] Failed: {e}")
        finally:
            with self._lock:
                self._reconnecting = False

    # ------------------------------------------------------------------
    # Internal: Heartbeat Monitor
    # ------------------------------------------------------------------

    def _heartbeat_loop(self):
        """
        Background thread: every 30s, check whether each subscribed symbol
        has received a ticker update within the last 60s. If not, reconnect.
        """
        logger.info("[Heartbeat] Monitor started.")
        while not self._stop_heartbeat.is_set():
            time.sleep(_HEARTBEAT_INTERVAL)
            now = time.time()
            for symbol in list(self._subscribed_symbols):
                last_update = self._last_ticker_ts.get(symbol, 0)
                age = now - last_update
                if age > _STALE_THRESHOLD:
                    logger.warning(
                        f"[Heartbeat] {symbol} ticker stale for {age:.0f}s "
                        f"(limit {_STALE_THRESHOLD}s). Reconnecting..."
                    )
                    self._reconnect(f"{symbol} ticker stale {age:.0f}s")
                    break   # One reconnect handles all symbols; check again next cycle

    def stop(self):
        """Clean shutdown of heartbeat thread and WebSockets."""
        self._stop_heartbeat.set()
        try:
            if self.ws:
                self.ws.exit()
            if self.private_ws:
                self.private_ws.exit()
        except Exception:
            pass

    # ------------------------------------------------------------------
    # WebSocket Callbacks
    # ------------------------------------------------------------------

    def _handle_ticker(self, message):
        """Update local ticker cache and record timestamp."""
        try:
            data = message.get('data', {})
            symbol = data.get('symbol')
            if symbol:
                self.tickers[symbol] = {
                    "bid":  float(data.get('bid1Price', 0)),
                    "ask":  float(data.get('ask1Price', 0)),
                    "last": float(data.get('lastPrice', 0)),
                }
                self._last_ticker_ts[symbol] = time.time()
        except Exception as e:
            logger.error(f"Error parsing ticker: {e}")

    def _handle_execution(self, message):
        """Pass execution reports to the OrderManager callback."""
        try:
            if self._execution_callback:
                self._execution_callback(message)
        except Exception as e:
            logger.error(f"Error handling execution: {e}")

    def _handle_orderbook(self, message):
        pass   # Reserved for future HFT use
