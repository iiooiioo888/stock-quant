"""
加密貨幣數據包 — Binance REST + WebSocket 串流 + 技術指標 + 微結構 + 告警。

採用 PEP 562 按需懶加載，避免服務啟動時立即載入 Numba / SciPy 等重型依賴。
"""

from __future__ import annotations

import importlib
from typing import Any

_EXPORT_MAP: dict[str, str] = {
    # client
    "CRYPTO_SYMBOLS": "src.core.crypto.client",
    "download_crypto_kline": "src.core.crypto.client",
    "get_crypto_multi_realtime": "src.core.crypto.client",
    "get_crypto_realtime": "src.core.crypto.client",
    "get_crypto_symbols": "src.core.crypto.client",
    # service
    "CryptoDisabledError": "src.core.crypto.service",
    "CryptoService": "src.core.crypto.service",
    "get_crypto_service": "src.core.crypto.service",
    # ws_client & stream_manager
    "BinanceStreamClient": "src.core.crypto.ws_client",
    "CryptoStreamManager": "src.core.crypto.stream_manager",
    "CryptoSnapshot": "src.core.crypto.stream_manager",
    # indicators & microstructure
    "compute_all_crypto_indicators": "src.core.crypto.indicators",
    "CryptoMicrostructureAnalyzer": "src.core.crypto.microstructure",
    # alerts
    "CryptoAlertEngine": "src.core.crypto.alerts",
    "AlertRule": "src.core.crypto.alerts",
    "AlertEvent": "src.core.crypto.alerts",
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
