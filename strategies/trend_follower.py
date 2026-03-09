import logging
import time
from strategies.base_strategy import StrategyEngine
from config import Config

logger = logging.getLogger("TrendFollower")


class TrendFollower(StrategyEngine):
    """
    EMA Crossover Trend Following Strategy.

    Logic:
    - Uses a fast EMA (default 9) and a slow EMA (default 21) on 15m candles.
    - Golden Cross  (EMA-fast crosses ABOVE EMA-slow) → Go Long  (buy)
    - Death  Cross  (EMA-fast crosses BELOW EMA-slow) → Close Long (if any) + Go Short
    - Stop-loss based on Config.STOP_LOSS_PCT applied to position notional.
    - 4-hour cooldown after a stop-loss hit to avoid whipsawing in choppy markets.
    - Only one position held at a time.
    """

    STRATEGY_NAME = "TrendFollower"

    def __init__(self, services, symbol):
        super().__init__(services)
        self.symbol = symbol
        self.client = services.get('client')

        # Load per-symbol config with strategy-level overrides
        conf = Config.SYMBOL_CONFIG.get(symbol, {})
        strat_conf = Config.TREND_FOLLOWER_CONFIG

        self.order_qty = conf.get("qty", 0.010)
        self.decimals = conf.get("decimals", 1)
        self.fast_period = strat_conf.get("ema_fast", 9)
        self.slow_period = strat_conf.get("ema_slow", 21)
        self.stop_loss_pct = strat_conf.get("stop_loss_pct", Config.STOP_LOSS_PCT)

        # State
        self.ema_fast = None
        self.ema_slow = None
        self.prev_ema_fast = None
        self.prev_ema_slow = None
        self.last_analysis_time = 0

        self.position_side = None   # 'Buy', 'Sell', or None
        self.entry_price = 0.0
        self.sl_cooldown_until = 0

        logger.info(
            f"[TrendFollower] Initialized for {symbol}: "
            f"Qty={self.order_qty}, EMA({self.fast_period}/{self.slow_period}), "
            f"SL={self.stop_loss_pct*100:.2f}%"
        )

    # ------------------------------------------------------------------
    # Required abstract implementations
    # ------------------------------------------------------------------
    def on_orderbook(self, orderbook):
        pass  # Not used by this strategy

    # ------------------------------------------------------------------
    # Main Tick
    # ------------------------------------------------------------------
    def on_tick(self):
        if not self.is_active:
            return

        # Respect manual pause: python manual_override.py pause BTCUSDT
        if self.is_symbol_paused():
            return

        price = self.md.get_price(self.symbol)
        if not price:
            logger.warning(f"[TrendFollower] {self.symbol}: Waiting for price...")
            return

        # Throttle market analysis to every 60 s
        if time.time() - self.last_analysis_time > 60:
            self._analyze()

        # Wait until we have two consecutive readings for crossover detection
        if self.ema_fast is None or self.prev_ema_fast is None:
            logger.info(f"[TrendFollower] {self.symbol}: Seeding EMAs, waiting for data...")
            return

        # Cooldown after a stop-loss hit
        if time.time() < self.sl_cooldown_until:
            remaining = self.sl_cooldown_until - time.time()
            logger.info(
                f"[TrendFollower] {self.symbol}: SL cooldown active — "
                f"{remaining/60:.1f} min remaining. Skipping."
            )
            return

        # Monitor existing position for stop-loss
        if self.position_side:
            self._check_sl(price)

        # Check for crossover signals on every tick (even if in position — for flip)
        self._check_crossover(price)

    # ------------------------------------------------------------------
    # Market Analysis (EMAs)
    # ------------------------------------------------------------------
    def _analyze(self):
        try:
            limit = max(self.slow_period * 3, 60)  # Enough history for stable EMA
            response = self.client.session.get_kline(
                category="linear",
                symbol=self.symbol,
                interval=Config.TIMEFRAME,
                limit=limit
            )
            if response['retCode'] != 0:
                logger.warning(f"[TrendFollower] Kline fetch failed: {response}")
                return

            candles = response['result']['list']
            candles.reverse()  # Oldest first
            closes = [float(c[4]) for c in candles]

            # Save previous EMAs before updating (for crossover detection)
            self.prev_ema_fast = self.ema_fast
            self.prev_ema_slow = self.ema_slow

            self.ema_fast = self._calc_ema(closes, self.fast_period)
            self.ema_slow = self._calc_ema(closes, self.slow_period)
            self.last_analysis_time = time.time()

            logger.info(
                f"[TrendFollower] {self.symbol}: "
                f"EMA{self.fast_period}={self.ema_fast:.4f}, "
                f"EMA{self.slow_period}={self.ema_slow:.4f}, "
                f"Spread={self.ema_fast - self.ema_slow:.4f}"
            )
        except Exception as e:
            logger.error(f"[TrendFollower] Analysis error: {e}")

    def _calc_ema(self, closes: list, period: int) -> float:
        """Exponential Moving Average using standard multiplier."""
        if len(closes) < period:
            return sum(closes) / len(closes)  # Fallback to SMA if insufficient data

        # Seed with SMA
        ema = sum(closes[:period]) / period
        multiplier = 2 / (period + 1)

        for price in closes[period:]:
            ema = (price - ema) * multiplier + ema

        return ema

    # ------------------------------------------------------------------
    # Crossover Signal Detection
    # ------------------------------------------------------------------
    def _check_crossover(self, price: float):
        """Detect EMA crossovers and enter/flip positions accordingly."""

        # Previous bar: fast was below slow; current bar: fast is now above slow → Golden Cross
        golden_cross = self.prev_ema_fast < self.prev_ema_slow and self.ema_fast >= self.ema_slow

        # Previous bar: fast was above slow; current bar: fast is now below slow → Death Cross
        death_cross = self.prev_ema_fast > self.prev_ema_slow and self.ema_fast <= self.ema_slow

        if golden_cross:
            if self.position_side == 'Sell':
                logger.info(f"[TrendFollower] 🔄 Closing SHORT before going LONG on {self.symbol}")
                self._exit('Buy', price, reason="Flip")
            if self.position_side is None:
                logger.info(
                    f"[TrendFollower] ✅ GOLDEN CROSS {self.symbol}: "
                    f"EMA{self.fast_period}({self.ema_fast:.4f}) > "
                    f"EMA{self.slow_period}({self.ema_slow:.4f}) → Going LONG"
                )
                self._enter('Buy', price)

        elif death_cross:
            if self.position_side == 'Buy':
                logger.info(f"[TrendFollower] 🔄 Closing LONG before going SHORT on {self.symbol}")
                self._exit('Sell', price, reason="Flip")
            if self.position_side is None:
                logger.info(
                    f"[TrendFollower] ✅ DEATH CROSS {self.symbol}: "
                    f"EMA{self.fast_period}({self.ema_fast:.4f}) < "
                    f"EMA{self.slow_period}({self.ema_slow:.4f}) → Going SHORT"
                )
                self._enter('Sell', price)

    def _enter(self, side: str, price: float):
        """Place a market order and record the entry."""
        order_id = self.exec.place_order(self.symbol, side, self.order_qty, price=None)
        if order_id:
            self.position_side = side
            self.entry_price = price
            logger.info(
                f"[TrendFollower] 📥 Entered {side} {self.symbol} "
                f"{self.order_qty} @ ~{price:.{self.decimals}f}"
            )

    # ------------------------------------------------------------------
    # Stop Loss Monitor
    # ------------------------------------------------------------------
    def _check_sl(self, price: float):
        """Monitor open position against the stop-loss threshold."""
        if not self.entry_price:
            return

        if self.position_side == 'Buy':
            pnl_pct = (price - self.entry_price) / self.entry_price
        elif self.position_side == 'Sell':
            pnl_pct = (self.entry_price - price) / self.entry_price
        else:
            return

        if -pnl_pct >= self.stop_loss_pct:
            logger.warning(
                f"[TrendFollower] 🛑 STOP LOSS {self.position_side} {self.symbol} "
                f"@ {price:.{self.decimals}f} ({pnl_pct*100:.2f}%)"
            )
            close_side = 'Sell' if self.position_side == 'Buy' else 'Buy'
            self._exit(close_side, price, reason="SL")

    def _exit(self, close_side: str, price: float, reason: str):
        """Close the current position with a market order."""
        order_id = self.exec.place_order(self.symbol, close_side, self.order_qty, price=None)
        if order_id:
            if reason == "SL":
                cooldown_sec = Config.TREND_FOLLOWER_CONFIG.get("sl_cooldown_hours", 4) * 3600
                self.sl_cooldown_until = time.time() + cooldown_sec
                logger.warning(
                    f"[TrendFollower] Entering SL cooldown for "
                    f"{cooldown_sec/3600:.0f}h after loss on {self.symbol}"
                )
            self.position_side = None
            self.entry_price = 0.0
