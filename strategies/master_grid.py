import logging
import math
from strategies.base_strategy import StrategyEngine
from config import Config

logger = logging.getLogger("MasterGrid")

class MasterGrid(StrategyEngine):
    """
    Dynamic Grid Strategy.
    - Places orders around the current mid-price.
    """
    def __init__(self, services, symbol):
        # We need to manually set symbol before super init or override it
        self.custom_symbol = symbol
        super().__init__(services) 
        self.symbol = symbol # Override base class symbol
        self.client = services.get('client') # REST Client
        
        # Load Config
        conf = Config.SYMBOL_CONFIG.get(symbol, {})
        self.grid_levels = conf.get("levels", Config.GRID_LEVELS)
        self.spacing = conf.get("spacing", Config.GRID_SPACING_PCT)
        self.order_qty = conf.get("qty", 0.001)
        self.decimals = conf.get("decimals", 2)
        
        # Trend State
        self.trend = "NEUTRAL"
        self.rsi = 50.0
        self.last_analysis_time = 0
        
        # Circuit Breaker State
        self.circuit_breaker_active = False  # Blocks new buy orders if unrealised loss too deep
        self.unrealised_pnl = 0.0
        
        logger.info(f"Initialized Grid for {symbol}: Qty={self.order_qty}, Levels={self.grid_levels}, Spacing={self.spacing}")
        
        # Register fill-and-replace callback so every filled order immediately
        # spawns a counter-order at the next grid level.
        self.exec.register_fill_callback(symbol, self._on_fill)

    def on_tick(self):
        if not self.is_active:
            return

        # Respect manual pause set via: python manual_override.py pause SOLUSDT
        if self.is_symbol_paused():
            return

        price = self.md.get_price(self.symbol)
        if not price:
            logger.warning("Strategy Waiting for Price...")
            return

        # --- SAFETY CHECK ---
        self.check_stop_loss()
        self.check_unrealised_loss()

        # 0. Market Analysis (Throttle: 60s)
        import time
        if time.time() - self.last_analysis_time > 60:
            self.analyze_market()

        # 1. Sync open orders cache with live exchange state
        self.exec.sync_from_exchange(self.symbol)

        # 2. Dynamic Recentering
        # Logic: Check if price is within the 'active' range of the grid.
        open_orders = self.exec.get_open_orders(self.symbol)
        if len(open_orders) > 0:
            prices = [o['price'] for o in open_orders.values()]
            if prices:
                min_p = min(prices)
                max_p = max(prices)
                
                # Dynamic Bounds based on Spacing
                # We want to keep price roughly 'near' the orders.
                # If Bearish (Sells only), Price is usually below min_p.
                # If Bullish (Buys only), Price is usually above max_p.
                
                # Let's define a "Reach" - how far we allow price to be from the nearest order
                # before we move the grid.
                reach = self.spacing * 5 # Allow price to move 5 grid steps away from orders
                
                recenter = False
                
                if price < min_p:
                    # Price is below the grid (or at bottom)
                    dist = (min_p - price) / price
                    if dist > (self.spacing * 8): # e.g. 8% if spacing is 1%
                        logger.info(f"Price {price} is too far below grid (Min: {min_p}). Recentering to catch up...")
                        recenter = True
                        
                elif price > max_p:
                    # Price is above the grid
                    dist = (price - max_p) / max_p
                    if dist > (self.spacing * 8):
                        logger.info(f"Price {price} is too far above grid (Max: {max_p}). Recentering to catch up...")
                        recenter = True
                        
                # Also check if price is "inside" the grid but we have a huge gap? 
                # (Not needed for simple grid)

                if recenter:
                    self.exec.cancel_all(self.symbol)
                    logger.info(f"Recentering grid immediately at {price}...")
                    self._place_grid(price)
                    return

        # 3. Place Grid if Empty
        if len(open_orders) == 0:
            logger.info(f"Grid Empty. Placing new grid from {price} (Trend: {self.trend}, RSI: {self.rsi:.1f})")
            self._place_grid(price)

    def _on_fill(self, symbol: str, side: str, fill_price: float, qty: float):
        """
        Fill-and-Replace callback — invoked by OrderManager when any order for
        this symbol is fully filled via the WebSocket execution stream.

        When a BUY fills  → place a SELL one spacing above the fill price.
        When a SELL fills → place a BUY  one spacing below the fill price.

        All existing guards (trend, RSI, circuit breaker) still apply.
        """
        if not self.is_active:
            return

        if side == 'Buy':
            # A buy filled — place a sell one level above to harvest the range
            counter_side = 'Sell'
            counter_price = self._price_round(fill_price * (1 + self.spacing))

            # Guard: only place sell if trend/RSI permit it
            allow_sell = (self.trend != 'BULLISH')
            if self.rsi < 20:   # Extreme oversold — expecting bounce, skip sell
                allow_sell = False
            # If we have an open long position we always allow closing sells
            try:
                resp = self.client.session.get_positions(category='linear', symbol=symbol)
                if resp and resp['retCode'] == 0:
                    for p in resp['result']['list']:
                        if float(p.get('size', 0)) > 0 and p.get('side') == 'Buy':
                            allow_sell = True  # Always allow closing a long
                            break
            except Exception:
                pass

            if allow_sell:
                logger.info(
                    f"🔄 FILL→REPLACE: Buy {symbol} {qty} filled @ {fill_price:.4f} "
                    f"→ Placing Sell @ {counter_price}"
                )
                self.exec.place_order(symbol, counter_side, qty, counter_price)
            else:
                logger.info(
                    f"⏸️ FILL→REPLACE skipped (Sell blocked): Buy {symbol} filled @ {fill_price:.4f} "
                    f"(Trend={self.trend}, RSI={self.rsi:.1f})"
                )

        elif side == 'Sell':
            # A sell filled — place a buy one level below to re-load inventory
            counter_side = 'Buy'
            counter_price = self._price_round(fill_price * (1 - self.spacing))

            # Guard: only place buy if trend/RSI permit AND circuit breaker is off
            allow_buy = (self.trend != 'BEARISH')
            if self.rsi > 80:   # Extreme overbought — expecting drop, skip buy
                allow_buy = False
            if self.circuit_breaker_active:
                allow_buy = False
                logger.warning(
                    f"⚡ FILL→REPLACE: Circuit Breaker active, skipping Buy replacement "
                    f"for {symbol} (UnrealisedPnL: ${self.unrealised_pnl:.2f})"
                )
            # If we have an open short position we always allow closing buys
            try:
                resp = self.client.session.get_positions(category='linear', symbol=symbol)
                if resp and resp['retCode'] == 0:
                    for p in resp['result']['list']:
                        if float(p.get('size', 0)) > 0 and p.get('side') == 'Sell':
                            allow_buy = True  # Always allow closing a short
                            break
            except Exception:
                pass

            if allow_buy:
                logger.info(
                    f"🔄 FILL→REPLACE: Sell {symbol} {qty} filled @ {fill_price:.4f} "
                    f"→ Placing Buy @ {counter_price}"
                )
                self.exec.place_order(symbol, counter_side, qty, counter_price)
            else:
                logger.info(
                    f"⏸️ FILL→REPLACE skipped (Buy blocked): Sell {symbol} filled @ {fill_price:.4f} "
                    f"(Trend={self.trend}, RSI={self.rsi:.1f}, CB={self.circuit_breaker_active})"
                )

    def check_unrealised_loss(self):
        """
        Circuit Breaker: If total account unrealised PnL drops below
        Config.MAX_UNREALISED_LOSS_USD, pause new BUY orders until it recovers.
        Uses shared wallet balance already being fetched by risk_manager.
        """
        try:
            balance = self.client.get_wallet_balance()
            if balance:
                self.unrealised_pnl = balance.get('unrealized_pnl', 0.0)
                threshold = Config.MAX_UNREALISED_LOSS_USD  # e.g. -150.0

                if self.unrealised_pnl < threshold:
                    if not self.circuit_breaker_active:
                        logger.warning(
                            f"⚡ CIRCUIT BREAKER ACTIVE ({self.symbol}): "
                            f"Total Unrealised PnL ${self.unrealised_pnl:.2f} "
                            f"below threshold ${threshold:.2f}. Pausing new BUY orders."
                        )
                    self.circuit_breaker_active = True
                else:
                    if self.circuit_breaker_active:
                        logger.info(
                            f"✅ CIRCUIT BREAKER CLEARED ({self.symbol}): "
                            f"Unrealised PnL recovered to ${self.unrealised_pnl:.2f}. Resuming BUY orders."
                        )
                    self.circuit_breaker_active = False
        except Exception as e:
            logger.error(f"Circuit breaker check failed: {e}")

    def analyze_market(self):
        """Fetch candles and update trend state."""
        import time
        try:
            # Fetch 60 candles of 15m
            response = self.client.session.get_kline(
                category="linear", symbol=self.symbol, interval="15", limit=60
            )
            if response['retCode'] == 0:
                candles = response['result']['list']
                candles.reverse() # Oldest first
                closes = [float(c[4]) for c in candles]
                
                # SMA 50
                sma = sum(closes[-50:]) / 50 if len(closes) >= 50 else closes[-1]
                
                # RSI 14 — Wilder's Smoothed Method
                period = 14
                gains, losses = [], []
                for i in range(1, len(closes)):
                    delta = closes[i] - closes[i-1]
                    gains.append(max(delta, 0))
                    losses.append(max(-delta, 0))

                # Seed with simple average for first period
                avg_gain = sum(gains[:period]) / period
                avg_loss = sum(losses[:period]) / period

                # Apply Wilder's EMA smoothing for remaining candles
                for i in range(period, len(gains)):
                    avg_gain = (avg_gain * (period - 1) + gains[i]) / period
                    avg_loss = (avg_loss * (period - 1) + losses[i]) / period

                if avg_loss == 0:
                    rsi = 100
                else:
                    rs = avg_gain / avg_loss
                    rsi = 100 - (100 / (1 + rs))
                
                self.rsi = rsi
                current_price = closes[-1]
                
                if current_price > sma: self.trend = "BULLISH"
                else: self.trend = "BEARISH"
                
                self.last_analysis_time = time.time()
                logger.info(f"Market Analysis {self.symbol}: Price={current_price}, SMA(50)={sma:.2f}, RSI={rsi:.2f}, Trend={self.trend}")
                
        except Exception as e:
            logger.error(f"Analysis Failed: {e}")

    def check_stop_loss(self):
        """
        Check if current position PnL exceeds Config.STOP_LOSS_PCT.
        If so, CLOSE POSITION immediately.
        """
        try:
            # We need to fetch position details (Unrealized PnL is not in public ticker)
            # Private stream might update position, but for safety we poll or use cache?
            # Ideally OrderManager tracks this, but Strategy has direct REST client too.
            # Let's use REST for accuracy now (Low frequency tick is okay).
            
            resp = self.client.session.get_positions(category="linear", symbol=self.symbol)
            if resp and resp['retCode'] == 0:
                for p in resp['result']['list']:
                    size = float(p.get('size', 0))
                    if size > 0:
                        unrealized_pnl = float(p.get('unrealizedPnl', 0))
                        
                        # Calculate Entry Value to get percentage
                        entry_price = float(p.get('avgPrice', 1))
                        position_value = size * entry_price
                        
                        # PnL % = unPnl / (Initial Margin? Or Notional?)
                        # User cares about restricted losses.
                        # Usually SL is based on Position Value change or Account Equity impact.
                        # Let's use Position PnL %.
                        
                        pnl_pct = unrealized_pnl / position_value
                        
                        # If PnL is negative and exceeds limit (e.g. -0.02)
                        if pnl_pct < (-1 * Config.STOP_LOSS_PCT):
                            logger.critical(f"🛑 STOP LOSS TRIGGERED for {self.symbol}!")
                            logger.critical(f"PnL: {unrealized_pnl:.4f} ({pnl_pct*100:.2f}%) exceeds limit {-Config.STOP_LOSS_PCT*100}%.")
                            logger.critical("Closing Position Market...")
                            
                            # Close Position
                            # Close by placing market order in opposite direction?
                            # Or use specific close method if client has one?
                            
                            side = p.get('side')
                            close_side = "Sell" if side == "Buy" else "Buy"
                            
                            self.exec.place_order(self.symbol, close_side, size, price=None) # Market Order
                            
                            # Also Cancel Grid to stop re-entry immediately?
                            self.exec.cancel_all(self.symbol)
                            
                            # Pause Strategy?
                            # self.is_active = False
                            # logger.info("Strategy PAUSED after Stop Loss.")
                            
        except Exception as e:
            logger.error(f"Stop Loss Check Failed: {e}")

    def _place_grid(self, mid_price):
        """Calculate and place grid orders with Smart Trend Filtering."""
        
        # 1. Check Current Position
        is_long = False
        is_short = False
        try:
            resp = self.client.session.get_positions(category="linear", symbol=self.symbol)
            if resp['retCode'] == 0:
                for p in resp['result']['list']:
                    qty = float(p.get('size', 0))
                    side = p.get('side')
                    if qty > 0:
                        if side == 'Buy': is_long = True
                        else: is_short = True
        except Exception as e:
            logger.error(f"Position check failed: {e}")

        # 2. Filter Logic
        # Dynamic grid levels: use reduced levels in BEARISH trend to save margin
        if self.trend == "BEARISH":
            active_levels = Config.BEARISH_GRID_LEVELS
        else:
            active_levels = self.grid_levels
        half_levels = active_levels // 2

        # Allow Buys if NOT Bearish OR if we need to close a Short
        allow_buy = (self.trend != "BEARISH") or is_short
        
        # Allow Sells if NOT Bullish OR if we need to close a Long
        allow_sell = (self.trend != "BULLISH") or is_long
        
        # RSI Overrides (Extreme conditions only — softened to avoid blocking during sustained trends)
        if self.rsi < 20:
            logger.info(f"RSI Extremely Oversold ({self.rsi:.1f}): Pausing NEW Sells (Expecting Bounce)")
            if not is_long: allow_sell = False # Allow selling only to close Longs
            
        elif self.rsi > 80:
            logger.info(f"RSI Extremely Overbought ({self.rsi:.1f}): Pausing NEW Buys (Expecting Drop)")
            if not is_short: allow_buy = False # Allow buying only to close Shorts

        # Circuit Breaker Override: block new buys if unrealised loss too deep
        if self.circuit_breaker_active and not is_short:
            logger.warning(f"⚡ Circuit Breaker: Blocking new BUY orders for {self.symbol} (UnrealisedPnL: ${self.unrealised_pnl:.2f})")
            allow_buy = False

        # --- Trend Strength Scaling ---
        # Compute per-side levels using RSI to scale down counter-trend exposure.
        # E.g. in a strong BULLISH move (RSI 70-80), sell-side levels are cut to 25%
        # so the bot places far fewer naked short orders into the rally.
        buy_levels  = self._compute_side_levels(half_levels, 'Buy')  if allow_buy  else 0
        sell_levels = self._compute_side_levels(half_levels, 'Sell') if allow_sell else 0

        logger.info(
            f"Smart Grid ({self.symbol}): "
            f"BuyLevels={buy_levels}, SellLevels={sell_levels} "
            f"(Trend={self.trend}, RSI={self.rsi:.1f}, CB={self.circuit_breaker_active}, "
            f"Long={is_long}, Short={is_short})"
        )

        # Buy Side (Bids)
        for i in range(1, buy_levels + 1):
            price = mid_price * (1 - (self.spacing * i))
            price = self._price_round(price)
            self.exec.place_order(self.symbol, "Buy", self.order_qty, price)

        # Sell Side (Asks)
        for i in range(1, sell_levels + 1):
            price = mid_price * (1 + (self.spacing * i))
            price = self._price_round(price)
            self.exec.place_order(self.symbol, "Sell", self.order_qty, price)

    def _compute_side_levels(self, half_levels: int, side: str) -> int:
        """
        Scale grid levels on the COUNTER-TREND side proportionally to RSI.

        SELL side is counter-trend during a BULLISH move (high RSI).
        BUY  side is counter-trend during a BEARISH move (low RSI).

        RSI bands and scale factors:
        +-----------+--------+-------------------------------+
        | RSI       | Scale  | Meaning                       |
        +-----------+--------+-------------------------------+
        | 60-65     |  80%   | Mild trend — mostly open      |
        | 65-70     |  50%   | Moderate trend — half levels  |
        | 70-80     |  25%   | Strong trend — minimal       |
        | >80 / <20 |  10%   | Extreme — only closing orders |
        +-----------+--------+-------------------------------+
        Mirror for SELL at low RSI and BUY at high RSI.
        """
        rsi = self.rsi

        if side == 'Sell':
            # Counter-trend when bullish (high RSI) — scale down sells
            if rsi > 80:
                scale = 0.10   # Extreme overbought — nearly nothing
            elif rsi > 70:
                scale = 0.25   # Strong uptrend — this is what hurt yesterday
            elif rsi > 65:
                scale = 0.50   # Moderate uptrend
            elif rsi > 60:
                scale = 0.80   # Mild uptrend
            else:
                scale = 1.00   # Neutral/bearish — full sell grid

        elif side == 'Buy':
            # Counter-trend when bearish (low RSI) — scale down buys
            if rsi < 20:
                scale = 0.10   # Extreme oversold — nearly nothing
            elif rsi < 30:
                scale = 0.25   # Strong downtrend
            elif rsi < 35:
                scale = 0.50   # Moderate downtrend
            elif rsi < 40:
                scale = 0.80   # Mild downtrend
            else:
                scale = 1.00   # Neutral/bullish — full buy grid
        else:
            scale = 1.00

        return max(1, int(half_levels * scale))

    def _price_round(self, price):
        return round(price, self.decimals)

    def on_orderbook(self, orderbook):
        # Real HFT updates would go here
        pass
