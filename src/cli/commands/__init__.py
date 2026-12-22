"""CLI 命令處理函數（按需懶加載，避免 CLI 啟動時全量載入重型依賴）。"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORT_MAP: dict[str, str] = {
    # ops
    "cmd_ops": "src.cli.commands.ops",
    # core
    "cmd_config": "src.cli.commands.core",
    "cmd_serve": "src.cli.commands.core",
    "cmd_download": "src.cli.commands.core",
    "cmd_seed": "src.cli.commands.core",
    "cmd_monitor": "src.cli.commands.core",
    "cmd_scheduler": "src.cli.commands.core",
    "cmd_stock_universe": "src.cli.commands.core",
    # backtest
    "cmd_backtest": "src.cli.commands.backtest",
    "cmd_optimize": "src.cli.commands.backtest",
    "cmd_walkforward": "src.cli.commands.backtest",
    "cmd_auto_optimize": "src.cli.commands.backtest",
    "cmd_heatmap": "src.cli.commands.backtest",
    "cmd_screen": "src.cli.commands.backtest",
    # portfolio
    "cmd_portfolio": "src.cli.commands.portfolio",
    "cmd_dynamic_portfolio": "src.cli.commands.portfolio",
    "cmd_kelly": "src.cli.commands.portfolio",
    "cmd_degradation": "src.cli.commands.portfolio",
    "cmd_arbitrate": "src.cli.commands.portfolio",
    "cmd_risk_parity": "src.cli.commands.portfolio",
    "cmd_mvo": "src.cli.commands.portfolio",
    "cmd_vol_target": "src.cli.commands.portfolio",
    "cmd_max_diversification": "src.cli.commands.portfolio",
    "cmd_anti_corr": "src.cli.commands.portfolio",
    "cmd_regime_switch": "src.cli.commands.portfolio",
    "cmd_black_litterman": "src.cli.commands.portfolio",
    "cmd_hrp": "src.cli.commands.portfolio",
    "cmd_cvar": "src.cli.commands.portfolio",
    "cmd_multi_timeframe": "src.cli.commands.portfolio",
    "cmd_dynamic_rebalance": "src.cli.commands.portfolio",
    "cmd_sector_limit": "src.cli.commands.portfolio",
    "cmd_voting_portfolio": "src.cli.commands.portfolio",
    "cmd_momentum_of_momentum": "src.cli.commands.portfolio",
    "cmd_adaptive_regime": "src.cli.commands.portfolio",
    # strategy
    "cmd_strategy_create": "src.cli.commands.strategy",
    "cmd_strategy_list": "src.cli.commands.strategy",
    "cmd_strategy_leaderboard": "src.cli.commands.strategy",
    # reports
    "cmd_report": "src.cli.commands.reports",
    "cmd_monte_carlo": "src.cli.commands.reports",
    "cmd_rolling_metrics": "src.cli.commands.reports",
    "cmd_export": "src.cli.commands.reports",
    # signals & risk & users
    "cmd_signals": "src.cli.commands.signals",
    "cmd_risk": "src.cli.commands.risk",
    "cmd_user_create": "src.cli.commands.users",
    "cmd_user_list": "src.cli.commands.users",
    "cmd_user_reset_password": "src.cli.commands.users",
}

__all__ = list(_EXPORT_MAP.keys())


def __getattr__(name: str) -> Any:
    mod_path = _EXPORT_MAP.get(name)
    if mod_path is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    mod = importlib.import_module(mod_path)
    val = getattr(mod, name)
    globals()[name] = val
    return val


def __dir__() -> list[str]:
    return sorted(set(globals().keys()) | set(__all__))
