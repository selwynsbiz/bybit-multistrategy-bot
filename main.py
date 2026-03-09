import logging
import logging.handlers
import time
import sys
from config import Config
from core.bybit_client import BybitClient
from core.risk_manager import RiskManager
from services.market_data import MarketDataService

# Setup Logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.handlers.RotatingFileHandler(
            "bot_run.log",
            maxBytes=20 * 1024 * 1024,  # 20 MB per file
            backupCount=3               # Keep bot_run.log, .1, .2, .3
        ),
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("Main")

def main():
    logger.info("--- Bybit Trading Bot Starting ---")
    logger.info(f"Mode: {Config.TRADING_MODE}")
    logger.info(f"Symbols: {Config.SYMBOLS}")

    # 1. Initialize Core Components
    client = BybitClient()
    risk_manager = RiskManager(client)
    market_data = MarketDataService()
    
    # Execution Service (New)
    from services.execution import OrderManager
    execution = OrderManager(client, risk_manager)

    # 2. Start WebSocket connections (now establishes real connections)
    market_data.start()

    
    # Select Strategy — factory function dispatches based on per-symbol config
    from strategies.master_grid import MasterGrid
    from strategies.trend_follower import TrendFollower
    from strategies.rsi_momentum import RSIMomentum

    def build_strategy(symbol, svc):
        """Instantiate the correct strategy for a given symbol."""
        strategy_key = Config.SYMBOL_CONFIG.get(symbol, {}).get('strategy', 'grid')
        if strategy_key == 'trend':
            logger.info(f"[Factory] {symbol} -> TrendFollower")
            return TrendFollower(svc, symbol=symbol)
        elif strategy_key == 'rsi_momentum':
            logger.info(f"[Factory] {symbol} -> RSIMomentum")
            return RSIMomentum(svc, symbol=symbol)
        else:  # Default: 'grid'
            logger.info(f"[Factory] {symbol} -> MasterGrid")
            return MasterGrid(svc, symbol=symbol)

    # Bundle services for strategy
    services = {
        'market_data': market_data,
        'execution': execution,
        'config': Config,
        'client': client  # Add REST client for historical data
    }
    
    strategies = []
    
    for symbol in Config.SYMBOLS:
        logger.info(f"Initializing Strategy for {symbol}...")
        
        # We need a new 'context' or 'services' dict for each strategy potentially?
        # Actually same services, just different config.
        
        # Update Market Data Subscription
        market_data.subscribe(symbol)
        
    # Subscribe to Private Execution Stream (once)
    market_data.subscribe_private(execution.on_order_update)
    
    for symbol in Config.SYMBOLS:
        strat = build_strategy(symbol, services)
        strat.start()
        strategies.append(strat)

    # Sync open orders cache from exchange for all symbols before entering main loop
    logger.info("Syncing open orders cache from exchange...")
    for symbol in Config.SYMBOLS:
        execution.sync_from_exchange(symbol)

    # 3. Main Loop
    try:
        while True:
            # Check Risk
            if not risk_manager.update_account_status():
                logger.critical("KILL SWITCH FIRED: Closing all positions and stopping bot.")
                # Step 1: Cancel all open orders
                for symbol in Config.SYMBOLS:
                    client.cancel_all_orders(symbol)
                # Step 2: Close all open positions (NEW - auto exit all exposure)
                client.close_all_positions(Config.SYMBOLS)
                # Step 3: Stop all strategies
                for s in strategies:
                    s.stop()
                logger.critical("Kill switch complete. Bot stopped. All positions closed.")
                break
                
            # Tick Strategies
            for s in strategies:
                s.on_tick()
            
            time.sleep(10) # 10s tick for now
            logger.info("Heartbeat: Bot is running...")
            
    except KeyboardInterrupt:
        logger.info("Stopping Bot...")
        for s in strategies:
            s.stop()
        market_data.stop()   # Clean shutdown: stops heartbeat thread + WS connections


if __name__ == "__main__":
    main()
