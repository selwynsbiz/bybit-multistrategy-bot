import logging
import json
import os
from datetime import datetime, timezone
from config import Config

logger = logging.getLogger("RiskManager")

class RiskManager:
    """
    Central Risk Management System.
    All orders MUST pass through check_order() before execution.
    """
    STATE_FILE = "session_state.json"
    
    def __init__(self, client):
        self.client = client
        self.kill_switch_triggered = False
        self.daily_pnl = 0.0
        self.open_orders_count = 0
        self.starting_equity = None  # Recorded on first check each session
        self._load_state()

    def _load_state(self):
        """Load persisted session state from disk (if saved today)."""
        try:
            if os.path.exists(self.STATE_FILE):
                with open(self.STATE_FILE, 'r') as f:
                    state = json.load(f)
                saved_date = state.get('date')
                today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
                if saved_date == today:
                    self.starting_equity = state.get('starting_equity')
                    logger.info(f"Restored starting equity from session_state.json: ${self.starting_equity:.2f}")
                else:
                    logger.info("session_state.json is from a previous day. Fresh session started.")
        except Exception as e:
            logger.warning(f"Could not load session state: {e}")

    def _save_state(self):
        """Persist current session state to disk."""
        try:
            state = {
                'date': datetime.now(timezone.utc).strftime('%Y-%m-%d'),
                'starting_equity': self.starting_equity
            }
            with open(self.STATE_FILE, 'w') as f:
                json.dump(state, f)
        except Exception as e:
            logger.warning(f"Could not save session state: {e}")

    def update_account_status(self):
        """Fetch latest account info and check drawdown vs session starting equity."""
        balance = self.client.get_wallet_balance()
        if balance:
            current_equity = balance.get('equity', 0.0)

            # Record starting equity once at session start (persisted across restarts)
            if self.starting_equity is None:
                self.starting_equity = current_equity
                self._save_state()
                logger.info(f"Session starting equity recorded: ${self.starting_equity:.2f}")

            # Check Max Drawdown vs session starting equity
            drawdown = current_equity - self.starting_equity
            drawdown_pct = drawdown / self.starting_equity if self.starting_equity > 0 else 0

            if drawdown_pct < -Config.MAX_DRAWDOWN_PCT:
                logger.critical(
                    f"KILL SWITCH TRIGGERED: Equity dropped from "
                    f"${self.starting_equity:.2f} to ${current_equity:.2f} "
                    f"({drawdown_pct*100:.1f}% drawdown, limit is -{Config.MAX_DRAWDOWN_PCT*100:.0f}%)"
                )
                self.kill_switch_triggered = True
                return False

        return True

    def check_order(self, order_params):
        """
        Validate an order against risk rules.
        :param order_params: dict containing symbol, side, qty, price
        :return: bool (True if safe, False if rejected)
        """
        if self.kill_switch_triggered:
            logger.warning("Order REJECTED: Kill Switch is Active.")
            return False

        # 1. Order Size Check
        notional_value = float(order_params['qty']) * float(order_params.get('price', 0))
        if notional_value > Config.MAX_POSITION_SIZE_USD:
            logger.warning(f"Order REJECTED: Size {notional_value} exceeds limit {Config.MAX_POSITION_SIZE_USD}.")
            return False

        return True

    def get_risk_status(self):
        return {
            "kill_switch": self.kill_switch_triggered,
            "daily_pnl": self.daily_pnl,
            "starting_equity": self.starting_equity
        }
