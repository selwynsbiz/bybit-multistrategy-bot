import json
import logging
import os
import time
from abc import ABC, abstractmethod
from typing import Dict

logger = logging.getLogger("Strategy")

FLAGS_FILE = os.path.join(os.path.dirname(__file__), "..", "override_flags.json")
_flags_cache = {}
_flags_cache_ts = 0.0
_FLAGS_TTL = 5.0   # Re-read the file at most every 5 seconds


def _is_paused(symbol: str) -> bool:
    """Return True if the symbol has been manually paused via manual_override.py."""
    global _flags_cache, _flags_cache_ts
    now = time.time()
    if now - _flags_cache_ts > _FLAGS_TTL:
        try:
            if os.path.exists(FLAGS_FILE):
                with open(FLAGS_FILE, "r") as f:
                    _flags_cache = json.load(f)
            else:
                _flags_cache = {}
        except Exception:
            pass
        _flags_cache_ts = now
    return symbol in _flags_cache.get("paused_symbols", [])


class StrategyEngine(ABC):
    """
    Abstract Base Class for all trading strategies.
    Enforces a common interface for `tick()` and `on_data()`.
    Automatically respects manual pauses set via manual_override.py.
    """

    def __init__(self, services):
        """
        :param services: Dict containing 'market_data', 'execution'
        """
        self.md = services['market_data']
        self.exec = services['execution']
        # Symbol must be set by subclass or passed in future
        self.is_active = False

    @property
    def strategy_name(self) -> str:
        """Human-readable name for logging."""
        return getattr(self, 'STRATEGY_NAME', self.__class__.__name__)

    def start(self):
        self.is_active = True
        logger.info(f"{self.__class__.__name__} Started.")

    def stop(self):
        self.is_active = False
        logger.info(f"{self.__class__.__name__} Stopped.")
        self.exec.cancel_all(self.symbol)

    def is_symbol_paused(self) -> bool:
        """Check the manual override flag file. If paused, log once per minute."""
        if _is_paused(self.symbol):
            logger.warning(
                f"[Override] {self.symbol} is MANUALLY PAUSED. "
                f"Skipping tick. Run: python manual_override.py resume {self.symbol}"
            )
            return True
        return False

    @abstractmethod
    def on_tick(self):
        """
        Called periodically (e.g., every 1s or 1m).
        Main heartbeat of the strategy.
        """
        pass

    @abstractmethod
    def on_orderbook(self, orderbook: Dict):
        """
        Called when orderbook updates.
        """
        pass

