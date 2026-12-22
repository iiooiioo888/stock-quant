"""
個人資產追蹤互動儀表板（/wealth）與實時 Walk-Forward API 路由。

整合原 :8787 live_quant_server 至 stock-quant (:8000) 單一服務：
- GET /wealth                            — 本地 data/wealth_dashboard.html（由 .gitignore 保護隱私）
- GET /api/sq/status                     — 整合引擎在線狀態與策略數
- GET /api/export/stock-quant-allocation — 匯出個人配置持倉 JSON（MOP 結算）
- GET /api/live/quotes                   — Yahoo 實時報價 + 12 策略最佳信號掃描（60s 快取）
- GET /api/live/backtest                 — 單標的 12 策略 60/40 Walk-Forward 實時回測
- GET /api/live/portfolio-backtest       — 個人真實配置 2Y ETF 代理實盤回測
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from src.config import DATA_DIR

router = APIRouter(tags=["wealth-live"])


def _resolve_wealth_html_path() -> Path | None:
    env_p = os.environ.get("SQ_WEALTH_HTML_PATH", "").strip()
    candidates = []
    if env_p:
        candidates.append(Path(env_p))
    candidates.append(DATA_DIR / "wealth_dashboard.html")
    for p in candidates:
        if p.is_file():
            return p
    return None


def _normalize_same_origin_html(raw_html: str) -> str:
    """確保任何殘留的 http://127.0.0.1:8787 調用自動轉為同源 :8000 相對路徑。"""
    html = raw_html.replace("http://127.0.0.1:8787", "")
    html = html.replace("(:8787 + :8000)", "(:8000 整合引擎)")
    html = html.replace("(:8787)", "(:8000)")
    return html


@router.get("/wealth", response_class=HTMLResponse)
@router.get("/wealth/", response_class=HTMLResponse, include_in_schema=False)
async def wealth_dashboard_page():
    """返回本地個人資產追蹤互動儀表板（data/wealth_dashboard.html）。"""
    path = _resolve_wealth_html_path()
    if path is None:
        return HTMLResponse(
            content="""<!DOCTYPE html>
<html lang="zh-Hant"><head><meta charset="utf-8"/><title>個人資產儀表板 — 尚未放置本地檔案</title>
<style>body{background:#0a0b10;color:#e5e7eb;font-family:system-ui,sans-serif;padding:48px;line-height:1.7;max-width:720px;margin:0 auto}
code{background:#161923;color:#e8b830;padding:2px 8px;border-radius:6px}a{color:#60a5fa}</style></head>
<body><h2>💼 個人資產追蹤互動儀表板（隱私保護模式）</h2>
<p>為保護個人財務隱私，儀表板檔案不納入 Git 版本控管。請將檔案放置於：</p>
<p><code>data/wealth_dashboard.html</code>（或設定環境變數 <code>SQ_WEALTH_HTML_PATH</code>）</p>
<p><a href="/app">← 返回 StockQ Pro 工作台</a></p></body></html>""",
            status_code=200,
        )
    content = _normalize_same_origin_html(path.read_text(encoding="utf-8"))
    return HTMLResponse(content=content)


@router.get("/api/sq/status")
async def api_sq_status(request: Request):
    from src.core.wealth_live import get_sq_status

    base = str(request.base_url).rstrip("/")
    return get_sq_status(base)


@router.get("/api/export/stock-quant-allocation")
async def api_export_sq_allocation():
    from src.core.wealth_live import export_stock_quant_allocation

    try:
        data = await run_in_threadpool(export_stock_quant_allocation)
        return data
    except Exception as e:
        return JSONResponse(status_code=500, content={"ok": False, "error": f"Export failed: {e}"})


@router.get("/api/live/quotes")
async def api_live_quotes(tickers: str = Query("", description="逗號分隔標的代碼")):
    from src.core.wealth_live import fetch_live_quotes

    return await run_in_threadpool(fetch_live_quotes, tickers)


@router.get("/api/live/backtest")
async def api_live_backtest(
    ticker: str = Query("SPYL.L"),
    strategy: str = Query("dual_ma"),
    fee_bps: float = Query(10.0),
    split: float = Query(0.6),
    cash_apr: float = Query(0.04),
    range_param: str = Query("2y", alias="range"),
):
    from src.core.wealth_live import run_live_backtest

    code, payload = await run_in_threadpool(run_live_backtest, ticker, strategy, fee_bps, split, cash_apr, range_param)
    return JSONResponse(status_code=code, content=payload)


@router.get("/api/live/portfolio-backtest")
async def api_live_portfolio_backtest(overlay: str = Query("rebal_q")):
    from src.core.wealth_live import run_portfolio_backtest

    ov = (overlay or "rebal_q").strip().lower()
    if ov not in ("rebal_q", "ma200_overlay", "bh_current"):
        return JSONResponse(status_code=400, content={"ok": False, "error": "Invalid overlay"})
    try:
        data = await run_in_threadpool(run_portfolio_backtest, ov)
        return data
    except Exception as e:
        return JSONResponse(status_code=500, content={"ok": False, "error": f"Portfolio backtest failed: {e}"})
