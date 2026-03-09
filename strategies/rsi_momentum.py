import logging
import time
from strategies.base_strategy import StrategyEngine
from config import Config

logger = logging.getLogger("RSIMomentum")


class RSIMomentum(StrategyEngine):
    """
    RSI Momentum / Reversal Strategy.

    Logic:
    - Long  entry: RSI crosses back above 30 (was oversold, now recovering)
    - Short entry: RSI crosses back below 70 (was overbought, now dropping)
    - Each trade has a fixed Take-Profit and Stop-Loss defined in config.
    - Only one position is held at a time.
    - All kill-switch and circuit-breaker guards still apply.
    """

    STRATEGY_NAME = "RSIMomentum"

    def __init__(self, services, symbol):
        super().__init__(services)
        self.symbol = symbol
        self.client = services.get('client')

        # Load per-symbol config with strategy-level overrides
        conf = Config.SYMBOL_CONFIG.get(symbol, {})
        strat_conf = Config.RSI_MOMENTUM_CONFIG

        self.order_qty = conf.get("qty", 0.10)
        self.decimals = conf.get("decimals", 2)
        self.rsi_period = strat_conf.get("rsi_period", 14)
        self.oversold = strat_conf.get("oversold", 30)
        self.overbought = strat_conf.get("overbought", 70)
        self.take_profit_pct = strat_conf.get("take_profit_pct", 0.015)   # 1.5%
        self.stop_loss_pct = strat_conf.get("stop_loss_pct", 0.0075)      # 0.75%

        # State
        self.rsi = 50.0
        self.prev_rsi = 50.0  # Previous tick RSI — used to detect crossovers
        self.last_analysis_time = 0
        self.position_side = None   # 'Buy', 'Sell', or None
        self.entry_price = 0.0
        self.sl_cooldown_until = 0  # Timestamp: don't trade until after this

        logger.info(
            f"[RSIMomentum] Initialized for {symbol}: "
            f"Qty={self.order_qty}, RSI({self.rsi_period}), "
            f"OB={self.overbought}, OS={self.oversold}, "
            f"TP={self.take_profit_pct*100:.1f}%, SL={self.stop_loss_pct*100:.2f}%"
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

        # Respect manual pause: python manual_override.py pause ETHUSDT
        if self.is_symbol_paused():
            return

        price = self.md.get_price(self.symbol)
        if not price:
            logger.warning(f"[RSIMomentum] {self.symbol}: Waiting for price...")
            return

        # Throttle market analysis to every 60 s
        if time.time() - self.last_analysis_time > 60:
            self._analyze()

        # Cooldown after a stop-loss hit (avoid choppy re-entries)
        if time.time() < self.sl_cooldown_until:
            remaining = self.sl_cooldown_until - time.time()
            logger.info(
                f"[RSIMomentum] {self.symbol}: SL cooldown active — "
                f"{remaining/60:.1f} min remaining. Skipping."
            )
            return

        # Check existing position health
        if self.position_side:
            self._check_position(price)
            return  # Don't re-enter while a position is open

        # Look for entry signals
        self._check_signals(price)

    # ------------------------------------------------------------------
    # Market Analysis (RSI)
    # ------------------------------------------------------------------
    def _analyze(self):
        try:
            response = self.client.session.get_kline(
                category="linear",
                symbol=self.symbol,
                interval=Config.TIMEFRAME,
                limit=self.rsi_period + 20
            )
            if response['retCode'] != 0:
                logger.warning(f"[RSIMomentum] Kline fetch failed: {response}")
                return

            candles = response['result']['list']
            candles.reverse()  # Oldest first
            closes = [float(c[4]) for c in candles]

            rsi = self._calc_rsi(closes)
            self.prev_rsi = self.rsi
            self.rsi = rsi
            self.last_analysis_time = time.time()
            logger.info(
                f"[RSIMomentum] {self.symbol}: RSI({self.rsi_period})={rsi:.2f} "
                f"(prev={self.prev_rsi:.2f})"
            )
        except Exception as e:
            logger.error(f"[RSIMomentum] Analysis error: {e}")

    def _calc_rsi(self, closes: list) -> float:
        period = self.rsi_period
        gains, losses = [], []
        for i in range(1, len(closes)):
            delta = closes[i] - closes[i - 1]
            gains.append(max(delta, 0))
            losses.append(max(-delta, 0))

        # Seed with simple average
        avg_gain = sum(gains[:period]) / period
        avg_loss = sum(losses[:period]) / period

        # Wilder's EMA smoothing
        for i in range(period, len(gains)):
            avg_gain = (avg_gain * (period - 1) + gains[i]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i]) / period

        if avg_loss == 0:
            return 100.0
        rs = avg_gain / avg_loss
        return 100.0 - (100.0 / (1.0 + rs))

    # ------------------------------------------------------------------
    # Signal Detection
    # ------------------------------------------------------------------
    def _check_signals(self, price: float):
        """
        Detect RSI crossovers and enter a position if signal conditions are met.
        """
        # Bullish Reversal: RSI crossed back above oversold threshold
        long_signal = self.prev_rsi < self.oversold <= self.rsi

        # Bearish Reversal: RSI crossed back below overbought threshold
        short_signal = self.prev_rsi > self.overbought >= self.rsi

        if long_signal:
            logger.info(
                f"[RSIMomentum] ✅ LONG SIGNAL {self.symbol}: "
                f"RSI crossed {self.prev_rsi:.1f} → {self.rsi:.1f} "
                f"(above OS={self.oversold}) @ {price}"
            )
            self._enter('Buy', price)

        elif short_signal:
            logger.info(
                f"[RSIMomentum] ✅ SHORT SIGNAL {self.symbol}: "
                f"RSI crossed {self.prev_rsi:.1f} → {self.rsi:.1f} "
                f"(below OB={self.overbought}) @ {price}"
            )
            self._enter('Sell', price)

    def _enter(self, side: str, price: float):
        """Place a market order and record the position."""
        order_id = self.exec.place_order(self.symbol, side, self.order_qty, price=None)
        if order_id:
            self.position_side = side
            self.entry_price = price
            logger.info(
                f"[RSIMomentum] 📥 Entered {side} {self.symbol} "
                f"{self.order_qty} @ ~{price:.{self.decimals}f}"
            )

    # ------------------------------------------------------------------
    # Position Management (TP / SL)
    # ------------------------------------------------------------------
    def _check_position(self, price: float):
        """Monitor open position for take-profit or stop-loss."""
        if not self.entry_price:
            return

        if self.position_side == 'Buy':
            pnl_pct = (price - self.entry_price) / self.entry_price
            if pnl_pct >= self.take_profit_pct:
                logger.info(
                    f"[RSIMomentum] 💰 TAKE PROFIT LONG {self.symbol} "
                    f"@ {price:.{self.decimals}f} (+{pnl_pct*100:.2f}%)"
                )
                self._exit('Sell', price, reason="TP")
            elif -pnl_pct >= self.stop_loss_pct:
                logger.warning(
                    f"[RSIMomentum] 🛑 STOP LOSS LONG {self.symbol} "
                    f"@ {price:.{self.decimals}f} ({pnl_pct*100:.2f}%)"
                )
                self._exit('Sell', price, reason="SL")

        elif self.position_side == 'Sell':
            pnl_pct = (self.entry_price - price) / self.entry_price
            if pnl_pct >= self.take_profit_pct:
                logger.info(
                    f"[RSIMomentum] 💰 TAKE PROFIT SHORT {self.symbol} "
                    f"@ {price:.{self.decimals}f} (+{pnl_pct*100:.2f}%)"
                )
                self._exit('Buy', price, reason="TP")
            elif -pnl_pct >= self.stop_loss_pct:
                logger.warning(
                    f"[RSIMomentum] 🛑 STOP LOSS SHORT {self.symbol} "
                    f"@ {price:.{self.decimals}f} ({pnl_pct*100:.2f}%)"
                )
                self._exit('Buy', price, reason="SL")

    def _exit(self, close_side: str, price: float, reason: str):
        """Close position with a market order."""
        order_id = self.exec.place_order(self.symbol, close_side, self.order_qty, price=None)
        if order_id:
            if reason == "SL":
                # Apply cooldown: don't re-enter for 4 hours after a stop hit
                cooldown_sec = Config.RSI_MOMENTUM_CONFIG.get("sl_cooldown_hours", 4) * 3600
                self.sl_cooldown_until = time.time() + cooldown_sec
                logger.warning(
                    f"[RSIMomentum] Entering SL cooldown for "
                    f"{cooldown_sec/3600:.0f}h after loss on {self.symbol}"
                )
            self.position_side = None
            self.entry_price = 0.0
