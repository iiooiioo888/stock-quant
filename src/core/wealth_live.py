"""
個人資產儀表板（/wealth）實時報價與 12 策略 60/40 Walk-Forward 回測核心。

將原獨立 :8787 live_quant_server 整合進 stock-quant (:8000) 單一服務：
- 零個人敏感資料硬編碼（本地持倉自動從 data/wealth_portfolio.json 或本機 sidecar 讀取，不存在時優雅降級為通用示範配置）
- Yahoo Finance K 線內建 60 秒記憶體 TTL 快取，大幅加速多面板切換與批量掃描
"""

from __future__ import annotations

import concurrent.futures
import datetime
import json
import math
import os
import re
import statistics
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests

from src.config import DATA_DIR

TICKER_RE = re.compile(r"^[A-Za-z0-9._=\-\^]{1,24}$")
ALLOWED_RANGES = {"6mo", "1y", "2y", "5y"}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36"
    )
}

STRATEGY_META: Dict[str, dict] = {
    "dual_ma": {"label": "雙均線 SMA20/60", "rule": "SMA20 > SMA60 持倉，否則持有現金"},
    "ema_cross": {"label": "EMA12/26 交叉", "rule": "EMA12 > EMA26 持倉，否則持有現金"},
    "macd_rsi": {
        "label": "MACD+RSI 共振",
        "rule": "(MACD柱>0 且 RSI14<65) 或 RSI14<35 超賣進場；柱<0 且 RSI>=40 或 RSI>=75 離場",
    },
    "bollinger": {"label": "布林帶均值回歸", "rule": "跌破 MA20-2σ 買入，升破 MA20+2σ 賣出"},
    "turtle": {"label": "海龜唐奇安突破", "rule": "突破前20日高點進場，跌破前10日低點離場"},
    "pullback_ma": {
        "label": "多頭回調買點",
        "rule": "站上 MA200 且回踩 ≤ MA20×1.01、RSI14<48 進場；RSI>=68 或跌破 MA200×0.98 離場",
    },
    "triple_ma": {
        "label": "三均線 SMA10/30/60",
        "rule": "SMA10 > SMA30 > SMA60 多頭排列持倉，否則持有現金",
    },
    "mean_reversion": {
        "label": "均值回歸 Z-Score",
        "rule": "相對 MA20 之 Z-Score < -1.5 買入，> 0.5 離場",
    },
    "momentum": {
        "label": "動量 ROC20+MA60",
        "rule": "20日報酬率 > +3% 且站上 SMA60 持倉，否則持有現金",
    },
    "breakout": {
        "label": "20日突破移動止損",
        "rule": "突破前20日高點進場，跌破前10日低點或自前10日高點回撤>6%離場",
    },
    "williams_r": {
        "label": "威廉指標 %R14",
        "rule": "14日收盤威廉 %R < -80 超賣買入，> -20 超買離場",
    },
    "rsi": {"label": "RSI14 極值反轉", "rule": "Wilder RSI14 < 30 買入，> 65 離場"},
}

STRATEGY_ORDER: List[str] = list(STRATEGY_META.keys())

# Yahoo K 線 60s 記憶體快取
_YAHOO_CACHE_TTL = 60.0
_yahoo_cache: Dict[Tuple[str, str], Tuple[float, dict]] = {}
_yahoo_lock = threading.Lock()


def _r_opt(val: Optional[float], dec: int = 4) -> Optional[float]:
    return round(float(val), dec) if val is not None else None


def _sma_series(closes: List[float], period: int) -> List[Optional[float]]:
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n < period or period <= 0:
        return out
    win_sum = sum(closes[:period])
    out[period - 1] = win_sum / period
    for i in range(period, n):
        win_sum += closes[i] - closes[i - period]
        out[i] = win_sum / period
    return out


def _ema_series(closes: List[float], period: int) -> List[Optional[float]]:
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n < period or period <= 0:
        return out
    seed = sum(closes[:period]) / period
    out[period - 1] = seed
    k = 2.0 / (period + 1.0)
    prev = seed
    for i in range(period, n):
        prev = closes[i] * k + prev * (1.0 - k)
        out[i] = prev
    return out


def _rolling_std_series(closes: List[float], period: int) -> List[Optional[float]]:
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n < period or period <= 1:
        return out
    for i in range(period - 1, n):
        seg = closes[i - period + 1 : i + 1]
        mean = sum(seg) / period
        var = sum((x - mean) ** 2 for x in seg) / period
        out[i] = math.sqrt(var)
    return out


def _rsi_series(closes: List[float], period: int = 14) -> List[Optional[float]]:
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n < period + 1:
        return out
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, period + 1)]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, period + 1)]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    out[period] = 100.0 if avg_loss == 0 else (100.0 - 100.0 / (1.0 + avg_gain / avg_loss))
    for i in range(period + 1, n):
        diff = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(diff, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-diff, 0.0)) / period
        out[i] = 100.0 if avg_loss == 0 else (100.0 - 100.0 / (1.0 + avg_gain / avg_loss))
    return out


def _macd_hist_series(closes: List[float], fast: int = 12, slow: int = 26, signal: int = 9) -> List[Optional[float]]:
    n = len(closes)
    ema_f = _ema_series(closes, fast)
    ema_s = _ema_series(closes, slow)
    macd_line: List[Optional[float]] = [
        (ema_f[i] - ema_s[i]) if (ema_f[i] is not None and ema_s[i] is not None) else None for i in range(n)
    ]
    out: List[Optional[float]] = [None] * n
    valid_indices = [i for i, v in enumerate(macd_line) if v is not None]
    if len(valid_indices) < signal:
        return out
    seed_idx = valid_indices[signal - 1]
    sig_val = sum(macd_line[idx] for idx in valid_indices[:signal]) / signal  # type: ignore[arg-type]
    out[seed_idx] = macd_line[seed_idx] - sig_val  # type: ignore[operator]
    k = 2.0 / (signal + 1.0)
    for idx in valid_indices[signal:]:
        mv = macd_line[idx]
        sig_val = mv * k + sig_val * (1.0 - k)  # type: ignore[operator]
        out[idx] = mv - sig_val  # type: ignore[operator]
    return out


def _build_indicators(closes: List[float]) -> dict:
    return {
        "sma10": _sma_series(closes, 10),
        "sma20": _sma_series(closes, 20),
        "sma30": _sma_series(closes, 30),
        "sma60": _sma_series(closes, 60),
        "sma200": _sma_series(closes, 200),
        "ema12": _ema_series(closes, 12),
        "ema26": _ema_series(closes, 26),
        "std20": _rolling_std_series(closes, 20),
        "rsi14": _rsi_series(closes, 14),
        "macd_hist": _macd_hist_series(closes, 12, 26, 9),
    }


def _generate_positions(closes: List[float], strategy_id: str, ind: dict) -> List[int]:
    n = len(closes)
    pos = [0] * n
    if strategy_id not in STRATEGY_META:
        raise ValueError(f"Unknown strategy_id: {strategy_id}")

    if strategy_id == "dual_ma":
        s20, s60 = ind["sma20"], ind["sma60"]
        for i in range(n):
            if s20[i] is not None and s60[i] is not None and s20[i] > s60[i]:
                pos[i] = 1
    elif strategy_id == "ema_cross":
        e12, e26 = ind["ema12"], ind["ema26"]
        for i in range(n):
            if e12[i] is not None and e26[i] is not None and e12[i] > e26[i]:
                pos[i] = 1
    elif strategy_id == "macd_rsi":
        mh, rsi = ind["macd_hist"], ind["rsi14"]
        state = 0
        for i in range(n):
            if mh[i] is None or rsi[i] is None:
                pos[i] = 0
                continue
            if state == 0:
                if (mh[i] > 0.0 and rsi[i] < 65.0) or rsi[i] < 35.0:
                    state = 1
            else:
                if (mh[i] < 0.0 and rsi[i] >= 40.0) or rsi[i] >= 75.0:
                    state = 0
            pos[i] = state
    elif strategy_id == "bollinger":
        s20, sd20 = ind["sma20"], ind["std20"]
        state = 0
        for i in range(n):
            if s20[i] is None or sd20[i] is None:
                pos[i] = state
                continue
            lo = s20[i] - 2.0 * sd20[i]
            hi = s20[i] + 2.0 * sd20[i]
            if state == 0 and closes[i] < lo:
                state = 1
            elif state == 1 and closes[i] > hi:
                state = 0
            pos[i] = state
    elif strategy_id == "turtle":
        state = 0
        for i in range(n):
            if state == 0 and i >= 20:
                if closes[i] > max(closes[i - 20 : i]):
                    state = 1
            elif state == 1 and i >= 10:
                if closes[i] < min(closes[i - 10 : i]):
                    state = 0
            pos[i] = state
    elif strategy_id == "pullback_ma":
        s20, s200, rsi = ind["sma20"], ind["sma200"], ind["rsi14"]
        state = 0
        for i in range(n):
            if s20[i] is None or s200[i] is None or rsi[i] is None:
                pos[i] = 0
                continue
            if state == 0:
                if closes[i] > s200[i] and closes[i] <= s20[i] * 1.01 and rsi[i] < 48.0:
                    state = 1
            else:
                if closes[i] < s200[i] * 0.98 or rsi[i] >= 68.0:
                    state = 0
            pos[i] = state
    elif strategy_id == "triple_ma":
        s10, s30, s60 = ind["sma10"], ind["sma30"], ind["sma60"]
        for i in range(n):
            if s10[i] is not None and s30[i] is not None and s60[i] is not None and s10[i] > s30[i] > s60[i]:
                pos[i] = 1
    elif strategy_id == "mean_reversion":
        s20, sd20 = ind["sma20"], ind["std20"]
        state = 0
        for i in range(n):
            if s20[i] is None or sd20[i] is None or sd20[i] <= 1e-12:
                pos[i] = state
                continue
            z = (closes[i] - s20[i]) / sd20[i]
            if state == 0 and z < -1.5:
                state = 1
            elif state == 1 and z > 0.5:
                state = 0
            pos[i] = state
    elif strategy_id == "momentum":
        s60 = ind["sma60"]
        for i in range(n):
            if i >= 20 and closes[i - 20] > 0 and s60[i] is not None:
                if (closes[i] / closes[i - 20] - 1.0) > 0.03 and closes[i] > s60[i]:
                    pos[i] = 1
    elif strategy_id == "breakout":
        state = 0
        for i in range(n):
            if state == 0 and i >= 20:
                if closes[i] > max(closes[i - 20 : i]):
                    state = 1
            elif state == 1 and i >= 10:
                lo10 = min(closes[i - 10 : i])
                hi10 = max(closes[i - 10 : i])
                if closes[i] < lo10 or closes[i] < hi10 * 0.94:
                    state = 0
            pos[i] = state
    elif strategy_id == "williams_r":
        state = 0
        for i in range(n):
            if i < 13:
                pos[i] = 0
                continue
            seg = closes[i - 13 : i + 1]
            hi14, lo14 = max(seg), min(seg)
            if hi14 <= lo14:
                pos[i] = state
                continue
            wr = -100.0 * (hi14 - closes[i]) / (hi14 - lo14)
            if state == 0 and wr < -80.0:
                state = 1
            elif state == 1 and wr > -20.0:
                state = 0
            pos[i] = state
    elif strategy_id == "rsi":
        rsi = ind["rsi14"]
        state = 0
        for i in range(n):
            if rsi[i] is None:
                pos[i] = 0
                continue
            if state == 0 and rsi[i] < 30.0:
                state = 1
            elif state == 1 and rsi[i] > 65.0:
                state = 0
            pos[i] = state
    return pos


def _calc_mdd_pct(equity: List[float]) -> float:
    if len(equity) < 2:
        return 0.0
    peak = equity[0]
    mdd = 0.0
    for val in equity[1:]:
        if val > peak:
            peak = val
        if peak > 0:
            dd = val / peak - 1.0
            if dd < mdd:
                mdd = dd
    return mdd * 100.0


def _signal_label(pos: List[int]) -> str:
    if not pos:
        return "CASH"
    cur = pos[-1]
    prev = pos[-2] if len(pos) >= 2 else 0
    if prev == 0 and cur == 1:
        return "BUY"
    if cur == 1:
        return "HOLD"
    return "CASH"


def _eval_window(
    closes: List[float],
    pos: List[int],
    start_idx: int,
    end_idx: int,
    fee_bps: float,
    cash_apr: float,
    is_crypto: bool,
) -> dict:
    ann_factor = 365.0 if is_crypto else 252.0
    cash_daily = cash_apr / ann_factor
    fee_rate = max(0.0, fee_bps) / 10000.0

    start_i = max(1, start_idx)
    end_i = min(len(closes), end_idx)
    if end_i <= start_i:
        return {
            "ret_pct": 0.0,
            "mdd_pct": 0.0,
            "sharpe": 0.0,
            "calmar": 0.0,
            "trades": 0,
            "exposure_pct": 0.0,
        }

    eq = 1.0
    eq_curve = [1.0]
    daily_rets: List[float] = []
    held_pos = 0
    trades = 0
    bars_long = 0

    for i in range(start_i, end_i):
        target = pos[i - 1]
        turnover_cost = 0.0
        if target != held_pos:
            turnover_cost = fee_rate
            if target == 1:
                trades += 1
            held_pos = target
        if held_pos == 1:
            bars_long += 1
            raw_r = (closes[i] / closes[i - 1] - 1.0) if closes[i - 1] > 0 else 0.0
        else:
            raw_r = cash_daily
        net_r = (1.0 - turnover_cost) * (1.0 + raw_r) - 1.0
        eq *= 1.0 + net_r
        eq_curve.append(eq)
        daily_rets.append(net_r)

    n_bars = len(daily_rets)
    tot_ret_pct = (eq - 1.0) * 100.0
    mdd_pct = _calc_mdd_pct(eq_curve)
    ann_ret_pct = (eq ** (ann_factor / n_bars) - 1.0) * 100.0 if (eq > 0 and n_bars > 0) else -100.0

    excess_daily = [r - cash_daily for r in daily_rets]
    if n_bars >= 5:
        sd = statistics.stdev(excess_daily)
        sharpe = ((sum(excess_daily) / n_bars) / sd * math.sqrt(ann_factor)) if sd > 1e-12 else 0.0
    else:
        sharpe = 0.0

    calmar = ann_ret_pct / max(abs(mdd_pct), 1.0)
    exposure_pct = bars_long / n_bars * 100.0 if n_bars > 0 else 0.0

    return {
        "ret_pct": round(tot_ret_pct, 2),
        "mdd_pct": round(mdd_pct, 2),
        "sharpe": round(sharpe, 2),
        "calmar": round(calmar, 2),
        "trades": trades,
        "exposure_pct": round(exposure_pct, 1),
    }


def run_walk_forward_matrix(
    closes: List[float],
    is_crypto: bool = False,
    fee_bps: float = 10.0,
    cash_apr: float = 0.04,
    split_ratio: float = 0.6,
) -> dict:
    n = len(closes)
    if n < 80:
        return {
            "split_ratio": split_ratio,
            "total_bars": n,
            "is_bars": 0,
            "oos_bars": 0,
            "bh_oos_ret_pct": None,
            "bh_oos_mdd_pct": None,
            "bh_oos_sharpe": None,
            "best_strategy": None,
            "best": None,
            "strategies": [],
        }

    split_idx = max(30, min(n - 20, int(n * split_ratio)))
    ind = _build_indicators(closes)

    bh_pos = [1] * n
    bh_oos = _eval_window(closes, bh_pos, split_idx, n, 0.0, cash_apr, is_crypto)

    rows: List[dict] = []
    for sid in STRATEGY_ORDER:
        pos = _generate_positions(closes, sid, ind)
        is_res = _eval_window(closes, pos, 1, split_idx, fee_bps, cash_apr, is_crypto)
        oos_res = _eval_window(closes, pos, split_idx, n, fee_bps, cash_apr, is_crypto)
        rows.append(
            {
                "strategy_id": sid,
                "label": STRATEGY_META[sid]["label"],
                "is_ret_pct": is_res["ret_pct"],
                "is_sharpe": is_res["sharpe"],
                "oos_ret_pct": oos_res["ret_pct"],
                "oos_mdd_pct": oos_res["mdd_pct"],
                "oos_sharpe": oos_res["sharpe"],
                "oos_calmar": oos_res["calmar"],
                "trades": oos_res["trades"],
                "exposure_pct": oos_res["exposure_pct"],
                "current_signal": _signal_label(pos),
            }
        )

    rows.sort(key=lambda r: (r["oos_sharpe"], r["oos_calmar"], r["oos_ret_pct"]), reverse=True)
    best = rows[0] if rows else None

    return {
        "split_ratio": split_ratio,
        "total_bars": n,
        "is_bars": split_idx,
        "oos_bars": n - split_idx,
        "bh_oos_ret_pct": bh_oos["ret_pct"],
        "bh_oos_mdd_pct": bh_oos["mdd_pct"],
        "bh_oos_sharpe": bh_oos["sharpe"],
        "best_strategy": best["strategy_id"] if best else None,
        "best": best,
        "strategies": rows,
    }


def clean_series_outliers(series: Dict[str, float]) -> Tuple[Dict[str, float], List[str]]:
    dates = sorted(series.keys())
    if len(dates) < 3:
        return dict(series), []
    cleaned = dict(series)
    warnings: List[str] = []
    for i in range(1, len(dates) - 1):
        d_prev, d_cur, d_next = dates[i - 1], dates[i], dates[i + 1]
        p_prev, p_cur, p_next = series[d_prev], series[d_cur], series[d_next]
        if p_prev <= 0 or p_cur <= 0 or p_next <= 0:
            continue
        r_prev = p_cur / p_prev - 1.0
        r_next = p_next / p_cur - 1.0
        r_span = abs(p_next / p_prev - 1.0)
        if abs(r_prev) > 0.12 and abs(r_next) > 0.10 and (r_prev * r_next < 0) and r_span < 0.06:
            cleaned.pop(d_cur, None)
            warnings.append(f"outlier:{d_cur}={p_cur:.2f}")
    return cleaned, warnings


def fetch_yahoo_closes(ticker: str, rng: str = "2y") -> Tuple[Optional[dict], Optional[str]]:
    key = (ticker.upper(), rng)
    now = time.monotonic()
    with _yahoo_lock:
        hit = _yahoo_cache.get(key)
        if hit and (now - hit[0]) < _YAHOO_CACHE_TTL:
            return hit[1], None

    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?range={rng}&interval=1d"
    try:
        r = requests.get(url, headers=HEADERS, timeout=14)
        if r.status_code != 200:
            return None, f"HTTP {r.status_code}"
        data = r.json()
        res_list = (data.get("chart") or {}).get("result") or []
        if not res_list:
            err = (data.get("chart") or {}).get("error")
            return None, str(err or "empty chart result")
        res = res_list[0]
        meta = res.get("meta") or {}
        cur = meta.get("currency") or ""
        scale = 1.0
        if cur in ("GBp", "GBX"):
            scale = 0.01
            cur = "GBP"
        ts_list = res.get("timestamp") or []
        quote = ((res.get("indicators") or {}).get("quote") or [{}])[0]
        closes_raw = quote.get("close") or []
        series: Dict[str, float] = {}
        for ts, cl in zip(ts_list, closes_raw):
            if cl is None or cl <= 0:
                continue
            dt_str = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc).strftime("%Y-%m-%d")
            series[dt_str] = float(cl) * scale
        rmp = meta.get("regularMarketPrice")
        if rmp is not None and rmp > 0:
            last_dt = (
                datetime.datetime.fromtimestamp(
                    meta.get("regularMarketTime") or ts_list[-1], datetime.timezone.utc
                ).strftime("%Y-%m-%d")
                if ts_list
                else datetime.date.today().isoformat()
            )
            series[last_dt] = float(rmp) * scale
        series, warns = clean_series_outliers(series)
        if len(series) < 20:
            return None, f"insufficient bars ({len(series)})"
        dates = sorted(series.keys())
        closes = [series[d] for d in dates]
        payload = {
            "ticker": ticker,
            "currency": cur,
            "dates": dates,
            "closes": closes,
            "warnings": warns,
        }
        with _yahoo_lock:
            _yahoo_cache[key] = (time.monotonic(), payload)
        return payload, None
    except Exception as e:
        return None, str(e)


def _classify_quant_strategy(
    vs_ma: Optional[float], rsi: Optional[float], dd: Optional[float], vol: Optional[float], ret1y: Optional[float]
) -> str:
    if rsi is not None and rsi <= 34.0 and (dd is not None and dd <= -18.0):
        return "左側超賣反彈"
    if vs_ma is not None and vs_ma > -2.0 and rsi is not None and rsi <= 44.0:
        return "趨勢回調買點"
    if vol is not None and vol <= 18.0 and (ret1y is None or ret1y > 0):
        return "低波穩健定投"
    if vs_ma is not None and vs_ma >= 5.0 and (rsi is None or rsi < 68.0):
        return "強勢動能延伸"
    return "均線下築底觀察"


def _fetch_one_quote(sym: str) -> Tuple[Optional[dict], Optional[str]]:
    series_data, err = fetch_yahoo_closes(sym, "2y")
    if not series_data:
        return None, f"{sym}: {err}"
    closes = series_data["closes"]
    dates = series_data["dates"]
    cur = series_data["currency"]
    last_price = closes[-1]
    last_date = dates[-1]

    is_crypto = sym.endswith("-USD")
    n_1y = 365 if is_crypto else 252
    n_1m = 30 if is_crypto else 22
    c_1y = closes[-n_1y:] if len(closes) >= n_1y else closes
    high_1y = max(c_1y)
    dd_1y = (last_price / high_1y - 1.0) * 100.0 if high_1y > 0 else None
    ret_1y = (last_price / c_1y[0] - 1.0) * 100.0 if len(c_1y) >= 120 and c_1y[0] > 0 else None
    ret_1m = (last_price / closes[-n_1m] - 1.0) * 100.0 if len(closes) >= n_1m else None
    ma200 = sum(closes[-200:]) / 200.0 if len(closes) >= 200 else None
    vs_ma200 = (last_price / ma200 - 1.0) * 100.0 if ma200 and ma200 > 0 else None

    rsi_arr = _rsi_series(closes[-120:], 14)
    rsi14 = rsi_arr[-1] if rsi_arr else None

    vol_1y = None
    if len(c_1y) >= 25:
        rets = [c_1y[i] / c_1y[i - 1] - 1.0 for i in range(1, len(c_1y)) if c_1y[i - 1] > 0]
        if len(rets) >= 20:
            vol_1y = statistics.stdev(rets) * math.sqrt(252.0) * 100.0

    sharpe_1y = round((ret_1y - 4.0) / max(vol_1y, 5.0), 2) if (ret_1y is not None and vol_1y is not None) else None
    sq_matrix = run_walk_forward_matrix(closes, is_crypto=is_crypto)
    sq_best = sq_matrix.get("best") or {}

    return {
        "ticker": sym,
        "price": round(last_price, 4),
        "currency": cur,
        "date": last_date,
        "ret_1m_pct": round(ret_1m, 2) if ret_1m is not None else None,
        "ret_1y_pct": round(ret_1y, 2) if ret_1y is not None else None,
        "dd_1y_pct": round(dd_1y, 2) if dd_1y is not None else None,
        "rsi14": round(rsi14, 1) if rsi14 is not None else None,
        "vs_ma200_pct": round(vs_ma200, 2) if vs_ma200 is not None else None,
        "strategy_tag": _classify_quant_strategy(vs_ma200, rsi14, dd_1y, vol_1y, ret_1y),
        "sharpe_1y": sharpe_1y,
        "best_strategy": sq_best.get("strategy_id"),
        "signal": sq_best.get("current_signal"),
    }, None


def fetch_live_quotes(raw_tickers: str = "") -> dict:
    default_tickers = ["SPYL.L", "EIMI.L", "0005.HK", "TSM", "NVO", "NVDA", "BTC-USD"]
    requested = (
        [t.strip().upper() for t in raw_tickers.split(",") if t.strip()] if raw_tickers.strip() else default_tickers
    )
    seen = set()
    tickers: List[str] = []
    errors: List[str] = []
    for t in requested:
        if t in seen:
            continue
        seen.add(t)
        if not TICKER_RE.match(t):
            errors.append(f"{t}: invalid ticker")
            continue
        tickers.append(t)
        if len(tickers) >= 30:
            break

    quotes_map: Dict[str, dict] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(_fetch_one_quote, t): t for t in tickers}
        for fut in concurrent.futures.as_completed(futs):
            row, err = fut.result()
            if row:
                quotes_map[row["ticker"]] = row
            elif err:
                errors.append(err)

    quotes = [quotes_map[t] for t in tickers if t in quotes_map]
    tz8 = datetime.timezone(datetime.timedelta(hours=8))
    return {
        "ok": True,
        "timestamp": datetime.datetime.now(tz8).strftime("%Y-%m-%d %H:%M:%S"),
        "count": len(quotes),
        "quotes": quotes,
        "errors": errors,
    }


def _compute_curves_and_tech(
    dates: List[str],
    closes: List[float],
    strategy_id: str,
    fee_bps: float,
    cash_apr: float,
    is_crypto: bool,
) -> dict:
    ind = _build_indicators(closes)
    pos = _generate_positions(closes, strategy_id, ind)

    ann_factor = 365.0 if is_crypto else 252.0
    cash_daily = cash_apr / ann_factor
    fee_rate = max(0.0, fee_bps) / 10000.0

    strat_curve = [1.0]
    bh_curve = [1.0]
    eq_s = 1.0
    eq_b = 1.0
    held_pos = 0
    for i in range(1, len(closes)):
        day_r = (closes[i] / closes[i - 1] - 1.0) if closes[i - 1] > 0 else 0.0
        target = pos[i - 1]
        turnover = 0.0
        if target != held_pos:
            turnover = fee_rate
            held_pos = target
        raw_r = day_r if held_pos == 1 else cash_daily
        net_r = (1.0 - turnover) * (1.0 + raw_r) - 1.0
        eq_s *= 1.0 + net_r
        eq_b *= 1.0 + day_r
        strat_curve.append(round(eq_s, 4))
        bh_curve.append(round(eq_b, 4))

    last_price = closes[-1]
    ma20 = ind["sma20"][-1]
    ma60 = ind["sma60"][-1]
    ma200 = ind["sma200"][-1]
    std20 = ind["std20"][-1]
    rsi14 = ind["rsi14"][-1]
    bb_upper = (ma20 + 2.0 * std20) if (ma20 is not None and std20 is not None) else None
    bb_lower = (ma20 - 2.0 * std20) if (ma20 is not None and std20 is not None) else None
    donchian_hi20 = max(closes[-21:-1]) if len(closes) >= 21 else (max(closes[:-1]) if len(closes) >= 2 else None)
    donchian_lo10 = min(closes[-11:-1]) if len(closes) >= 11 else (min(closes[:-1]) if len(closes) >= 2 else None)
    cur_sig = _signal_label(pos)
    full_metrics = _eval_window(closes, pos, 1, len(closes), fee_bps, cash_apr, is_crypto)

    return {
        "dates": dates,
        "strat_curve": strat_curve,
        "bh_curve": bh_curve,
        "last_price": _r_opt(last_price, 4),
        "last_date": dates[-1],
        "ma20": _r_opt(ma20, 4),
        "ma60": _r_opt(ma60, 4),
        "ma200": _r_opt(ma200, 4),
        "rsi14": _r_opt(rsi14, 1),
        "bb_upper": _r_opt(bb_upper, 4),
        "bb_lower": _r_opt(bb_lower, 4),
        "donchian_hi20": _r_opt(donchian_hi20, 4),
        "donchian_lo10": _r_opt(donchian_lo10, 4),
        "current_signal": cur_sig,
        "full_metrics": full_metrics,
    }


def _build_analysis_text(
    ticker: str,
    currency: str,
    strategy_id: str,
    tech: dict,
    matrix: dict,
) -> str:
    lp = tech["last_price"]
    cur_label = currency or ""
    parts = [f"{ticker} 最新收盤 {cur_label} {lp:.2f}（{tech['last_date']}）。"]

    ma20, ma60, ma200 = tech["ma20"], tech["ma60"], tech["ma200"]
    if ma200 is not None and ma200 > 0:
        pct200 = (lp / ma200 - 1.0) * 100.0
        parts.append(f"位於年線 MA200（{ma200:.2f}）{'上方' if pct200 >= 0 else '下方'} {abs(pct200):.1f}%。")
    if ma20 is not None and ma60 is not None:
        parts.append(
            f"短中期均線 MA20={ma20:.2f} {'高於' if ma20 > ma60 else '低於'} MA60={ma60:.2f}（{'多頭排列' if ma20 > ma60 else '空頭／盤整排列'}）。"
        )
    rsi = tech["rsi14"]
    if rsi is not None:
        if rsi < 35:
            rsi_desc = "偏低超賣區"
        elif rsi < 48:
            rsi_desc = "偏弱整理區"
        elif rsi > 70:
            rsi_desc = "偏高超買區"
        else:
            rsi_desc = "中性區間"
        parts.append(f"RSI14={rsi:.1f}（{rsi_desc}）。")
    if tech["bb_lower"] is not None and tech["bb_upper"] is not None:
        if lp < tech["bb_lower"]:
            parts.append(f"價格跌破布林下軌 {tech['bb_lower']:.2f}。")
        elif lp > tech["bb_upper"]:
            parts.append(f"價格突破布林上軌 {tech['bb_upper']:.2f}。")
    if tech["donchian_hi20"] is not None and tech["donchian_lo10"] is not None:
        if lp > tech["donchian_hi20"]:
            parts.append(f"突破 20 日唐奇安高點 {tech['donchian_hi20']:.2f}。")
        elif lp < tech["donchian_lo10"]:
            parts.append(f"跌破 10 日唐奇安低點 {tech['donchian_lo10']:.2f}。")

    strat_lbl = STRATEGY_META[strategy_id]["label"]
    sig_map = {"BUY": "買進／開倉 (BUY)", "HOLD": "續抱 (HOLD)", "CASH": "觀望持有現金 (CASH)"}
    parts.append(f"當前「{strat_lbl}」訊號：{sig_map.get(tech['current_signal'], tech['current_signal'])}。")

    best = matrix.get("best")
    if best:
        parts.append(
            f"60/40 樣本外 (OOS) 最佳策略為「{best['label']}」（報酬 {best['oos_ret_pct']:+.1f}%、"
            f"MDD {best['oos_mdd_pct']:.1f}%、Sharpe {best['oos_sharpe']:+.2f}，對比 B&H {matrix['bh_oos_ret_pct']:+.1f}%）。"
        )
    parts.append("（僅供量化研究與追蹤參考，不構成個人投資建議。）")
    return "".join(parts)


def run_live_backtest(
    ticker: str = "SPYL.L",
    strategy: str = "dual_ma",
    fee_bps: float = 10.0,
    split: float = 0.6,
    cash_apr: float = 0.04,
    rng: str = "2y",
) -> Tuple[int, dict]:
    tk = ticker.strip().upper()
    if not TICKER_RE.match(tk):
        return 400, {"ok": False, "error": f"Invalid ticker: {tk}"}
    st = strategy.strip()
    if st not in STRATEGY_META:
        return 400, {
            "ok": False,
            "error": f"Unknown strategy '{st}'. Allowed: {', '.join(STRATEGY_ORDER)}",
        }
    fee_bps = max(0.0, min(200.0, float(fee_bps)))
    split = max(0.2, min(0.85, float(split)))
    cash_apr = max(0.0, min(0.20, float(cash_apr)))
    if rng not in ALLOWED_RANGES:
        rng = "2y"

    series_data, err = fetch_yahoo_closes(tk, rng)
    if not series_data or len(series_data["closes"]) < 30:
        return 502, {"ok": False, "error": f"Failed to fetch {tk}: {err or 'insufficient bars'}"}

    dates = series_data["dates"]
    closes = series_data["closes"]
    currency = series_data["currency"]
    is_crypto = tk.endswith("-USD")

    matrix = run_walk_forward_matrix(
        closes,
        is_crypto=is_crypto,
        fee_bps=fee_bps,
        cash_apr=cash_apr,
        split_ratio=split,
    )
    tech = _compute_curves_and_tech(dates, closes, st, fee_bps, cash_apr, is_crypto)
    sel_row = next((r for r in matrix["strategies"] if r["strategy_id"] == st), None)
    analysis_text = _build_analysis_text(tk, currency, st, tech, matrix)

    return 200, {
        "ok": True,
        "ticker": tk,
        "currency": currency,
        "strategy": st,
        "strategy_label": STRATEGY_META[st]["label"],
        "fee_bps": fee_bps,
        "split": split,
        "cash_apr": cash_apr,
        "is_crypto": is_crypto,
        "split_idx": matrix["is_bars"],
        "last_price": tech["last_price"],
        "last_date": tech["last_date"],
        "ma20": tech["ma20"],
        "ma60": tech["ma60"],
        "ma200": tech["ma200"],
        "rsi14": tech["rsi14"],
        "bb_upper": tech["bb_upper"],
        "bb_lower": tech["bb_lower"],
        "donchian_hi20": tech["donchian_hi20"],
        "donchian_lo10": tech["donchian_lo10"],
        "current_signal": tech["current_signal"],
        "analysis_text": analysis_text,
        "selected_metrics": {
            **tech["full_metrics"],
            "is_ret_pct": sel_row["is_ret_pct"] if sel_row else None,
            "is_sharpe": sel_row["is_sharpe"] if sel_row else None,
            "oos_ret_pct": sel_row["oos_ret_pct"] if sel_row else None,
            "oos_mdd_pct": sel_row["oos_mdd_pct"] if sel_row else None,
            "oos_sharpe": sel_row["oos_sharpe"] if sel_row else None,
            "oos_calmar": sel_row["oos_calmar"] if sel_row else None,
            "oos_trades": sel_row["trades"] if sel_row else None,
        },
        "matrix": matrix,
        "dates": tech["dates"],
        "strat_curve": tech["strat_curve"],
        "bh_curve": tech["bh_curve"],
        "warnings": series_data["warnings"],
    }


def _resolve_portfolio_files() -> Tuple[Optional[Path], Optional[Path]]:
    """依序從環境變數、本地 data/ 或本機 sidecar 目錄探索持倉檔（不硬編碼個人資料）。"""
    candidates: List[Tuple[Path, Path]] = []
    env_dir = os.environ.get("SQ_WEALTH_PORTFOLIO_DIR", "").strip()
    if env_dir:
        d = Path(env_dir)
        candidates.append((d / "portfolio.json", d / "history.jsonl"))
    candidates.append((DATA_DIR / "wealth_portfolio.json", DATA_DIR / "wealth_history.jsonl"))
    sidecar = Path.home() / ".gemini" / "config" / "sidecars" / "daily-lfh-pension-check"
    candidates.append((sidecar / "portfolio.json", sidecar / "history.jsonl"))

    for pf_path, hist_path in candidates:
        if pf_path.is_file():
            return pf_path, (hist_path if hist_path.is_file() else None)
    return None, None


def export_stock_quant_allocation() -> dict:
    pf_path, hist_path = _resolve_portfolio_files()
    tz8 = datetime.timezone(datetime.timedelta(hours=8))
    now_str = datetime.datetime.now(tz8).strftime("%Y-%m-%d %H:%M:%S")

    if not pf_path:
        # 乾淨環境通用示範配置（不含任何個人資訊）
        demo_positions = [
            {
                "code": "na_tracker_70",
                "name": "北美指數 70 組合",
                "market": "GLOBAL",
                "amount_mop": 45000.0,
                "cost_mop": 42000.0,
                "asset_type": "fund",
                "weight_pct": 45.0,
            },
            {
                "code": "china_equity",
                "name": "中港股票組合",
                "market": "HK_CN",
                "amount_mop": 20000.0,
                "cost_mop": 20000.0,
                "asset_type": "fund",
                "weight_pct": 20.0,
            },
            {
                "code": "eu_tracker_70",
                "name": "歐洲指數 70 組合",
                "market": "GLOBAL",
                "amount_mop": 10000.0,
                "cost_mop": 9800.0,
                "asset_type": "fund",
                "weight_pct": 10.0,
            },
            {
                "code": "ANT-TD-1",
                "name": "USD 定期存款",
                "market": "CASH",
                "amount_mop": 20000.0,
                "cost_mop": 20000.0,
                "asset_type": "time_deposit",
                "weight_pct": 20.0,
            },
            {
                "code": "000218",
                "name": "黃金 ETF 聯接",
                "market": "CN_FUND",
                "amount_mop": 5000.0,
                "cost_mop": 4800.0,
                "asset_type": "mutual_fund",
                "weight_pct": 5.0,
            },
        ]
        return {
            "ok": True,
            "timestamp": now_str,
            "source_history_ts": None,
            "total_mop": 100000.0,
            "count": len(demo_positions),
            "positions": demo_positions,
        }

    pf = json.loads(pf_path.read_text(encoding="utf-8"))
    hkd_to_mop = float(pf.get("hkd_to_mop_rate", 1.0305))

    latest_hist = None
    if hist_path and hist_path.exists():
        lines = [ln.strip() for ln in hist_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if lines:
            try:
                latest_hist = json.loads(lines[-1])
            except Exception:
                latest_hist = None

    usd_to_mop = 7.83 * hkd_to_mop
    cny_to_mop = 1.1665 * hkd_to_mop
    if latest_hist:
        if latest_hist.get("td_val_usd") and latest_hist.get("td_val_mop"):
            try:
                usd_to_mop = float(latest_hist["td_val_mop"]) / float(latest_hist["td_val_usd"])
            except Exception:
                pass
        if latest_hist.get("alipay_val_cny") and latest_hist.get("alipay_val_mop"):
            try:
                cny_to_mop = float(latest_hist["alipay_val_mop"]) / float(latest_hist["alipay_val_cny"])
            except Exception:
                pass

    hist_funds = (latest_hist or {}).get("funds") or {}
    positions: List[dict] = []

    for fd in pf.get("funds") or []:
        fid = fd["id"]
        base_mop = float(fd.get("baseline_balance_mop", 0.0))
        hf = hist_funds.get(fid) or {}
        amt_mop = float(hf.get("est_hybrid_mop") or hf.get("official_mop") or base_mop)
        positions.append(
            {
                "code": fid,
                "name": fd.get("name", fid),
                "market": "LFH_MO",
                "amount_mop": round(amt_mop, 2),
                "cost_mop": round(base_mop, 2),
                "asset_type": "pension_fund",
                "weight_pct": 0.0,
            }
        )

    today_dt = datetime.date.today()
    for td in pf.get("time_deposits") or []:
        cur = (td.get("currency") or "USD").upper()
        p = float(td.get("principal", 0.0))
        apr = float(td.get("apr_pct", 0.0)) / 100.0
        term_days = int(td.get("term_days", 91))
        try:
            days_elapsed = max(0, (today_dt - datetime.date.fromisoformat(td["start_date"])).days)
        except Exception:
            days_elapsed = 0
        if td.get("auto_roll", True) and term_days > 0:
            n_full = days_elapsed // term_days
            rem = days_elapsed % term_days
            bal = p * ((1.0 + apr * term_days / 365.0) ** n_full)
            cur_val = bal + bal * apr * (rem / 365.0)
        else:
            cur_val = p * (1.0 + apr * min(days_elapsed, term_days) / 365.0)
        fx = usd_to_mop if cur == "USD" else (hkd_to_mop if cur == "HKD" else 1.0)
        positions.append(
            {
                "code": f"ANT-TD-{td.get('id', 1)}",
                "name": f"{td.get('provider', '定期')} {cur} 定存 #{td.get('id', 1)}",
                "market": "MO_BANK",
                "amount_mop": round(cur_val * fx, 2),
                "cost_mop": round(p * fx, 2),
                "asset_type": "time_deposit",
                "weight_pct": 0.0,
            }
        )

    hist_ap = (latest_hist or {}).get("alipay_funds") or {}
    for af in pf.get("alipay_sip_funds") or []:
        code = af["code"]
        cost_cny = float(af.get("cost_cny") or 0.0)
        ha = hist_ap.get(code) or {}
        val_cny = float(ha.get("val_cny") if ha.get("val_cny") is not None else cost_cny)
        positions.append(
            {
                "code": code,
                "name": af.get("name", code),
                "market": "CN_FUND",
                "amount_mop": round(val_cny * cny_to_mop, 2),
                "cost_mop": round(cost_cny * cny_to_mop, 2),
                "asset_type": "mutual_fund",
                "weight_pct": 0.0,
            }
        )

    for bh in pf.get("binance_holdings") or []:
        sym = (bh.get("symbol") or bh.get("ticker") or "CRYPTO").upper()
        amt_mop = float(bh.get("amount_mop") or (float(bh.get("amount_usd") or 0.0) * usd_to_mop))
        cost_mop = float(bh.get("cost_mop") or (float(bh.get("cost_usd") or 0.0) * usd_to_mop) or amt_mop)
        positions.append(
            {
                "code": sym,
                "name": bh.get("name", f"Binance {sym}"),
                "market": "CRYPTO",
                "amount_mop": round(amt_mop, 2),
                "cost_mop": round(cost_mop, 2),
                "asset_type": "crypto",
                "weight_pct": 0.0,
            }
        )

    total_mop = sum(p["amount_mop"] for p in positions)
    if total_mop > 0:
        for p in positions:
            p["weight_pct"] = round(p["amount_mop"] / total_mop * 100.0, 2)

    return {
        "ok": True,
        "timestamp": now_str,
        "source_history_ts": (latest_hist or {}).get("timestamp"),
        "total_mop": round(total_mop, 2),
        "count": len(positions),
        "positions": positions,
    }


def run_portfolio_backtest(overlay: str = "rebal_q") -> dict:
    alloc = export_stock_quant_allocation()
    positions = alloc.get("positions") or []
    total_mop = float(alloc.get("total_mop") or 1.0)

    buckets = {"SPY": 0.0, "MCHI": 0.0, "VGK": 0.0, "VT": 0.0, "QQQ": 0.0, "GLD": 0.0, "CASH": 0.0}
    for p in positions:
        w = float(p.get("amount_mop") or 0.0) / total_mop
        code = str(p.get("code") or "")
        if code == "na_tracker_70":
            buckets["SPY"] += w * 0.70
            buckets["CASH"] += w * 0.30
        elif code == "china_equity":
            buckets["MCHI"] += w * 0.70
            buckets["CASH"] += w * 0.30
        elif code == "eu_tracker_70":
            buckets["VGK"] += w * 0.70
            buckets["CASH"] += w * 0.30
        elif code == "growth":
            buckets["VT"] += w * 0.70
            buckets["CASH"] += w * 0.30
        elif code.startswith("ANT-TD") or code in ("USDT", "USDC"):
            buckets["CASH"] += w
        elif code == "000218":
            buckets["GLD"] += w * 0.95
            buckets["CASH"] += w * 0.05
        elif code in ("008114", "021179"):
            buckets["MCHI"] += w * 0.90
            buckets["CASH"] += w * 0.10
        else:
            buckets["QQQ"] += w * 0.85
            buckets["CASH"] += w * 0.15

    proxies = ["SPY", "MCHI", "VGK", "VT", "QQQ", "GLD"]
    series_map = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = {ex.submit(fetch_yahoo_closes, tk, "2y"): tk for tk in proxies}
        for fut, tk in futs.items():
            res, _ = fut.result()
            if res and len(res.get("closes") or []) >= 210:
                series_map[tk] = dict(zip(res["dates"], res["closes"]))

    if len(series_map) < 4:
        raise RuntimeError("無法取得足夠的基準 ETF 歷史 K 線")

    common_dates = sorted(set.intersection(*(set(m.keys()) for m in series_map.values())))
    if len(common_dates) < 210:
        raise RuntimeError("對齊後共同交易日不足 210 天")

    cash_r = 0.04 / 252.0
    n = len(common_dates)
    start_i = 200 if overlay == "ma200_overlay" else 1
    out_dates = common_dates[start_i - 1 :]

    rets = {tk: [0.0] * n for tk in series_map}
    ma200 = {tk: [None] * n for tk in series_map}
    for tk, dmap in series_map.items():
        cs = [dmap[d] for d in common_dates]
        rsum = 0.0
        for i in range(n):
            if i > 0 and cs[i - 1] > 0:
                rets[tk][i] = cs[i] / cs[i - 1] - 1.0
            rsum += cs[i]
            if i >= 200:
                rsum -= cs[i - 200]
                ma200[tk][i] = rsum / 200.0

    def sim_curve(w_map: dict, mode: str) -> List[float]:
        vals = {k: float(v) * 100.0 for k, v in w_map.items()}
        curve = [100.0]
        for idx, i in enumerate(range(start_i, n)):
            for k in list(vals.keys()):
                if k == "CASH" or k not in series_map:
                    vals[k] *= 1.0 + cash_r
                else:
                    use_cash = False
                    if mode == "ma200" and i > 0 and ma200[k][i - 1] is not None:
                        px_prev = series_map[k][common_dates[i - 1]]
                        use_cash = px_prev < ma200[k][i - 1]
                    vals[k] *= 1.0 + (cash_r if use_cash else rets[k][i])
            tot = sum(vals.values())
            curve.append(round(tot, 3))
            if mode == "rebal_q" and idx > 0 and idx % 63 == 0:
                vals = {k: float(v) * tot for k, v in w_map.items()}
        return curve

    def calc_stats(curve: List[float]) -> dict:
        m = len(curve)
        tot_ret = (curve[-1] / curve[0] - 1.0) * 100.0
        yrs = max(0.1, (m - 1) / 252.0)
        cagr = ((curve[-1] / curve[0]) ** (1.0 / yrs) - 1.0) * 100.0
        peak, mdd = curve[0], 0.0
        dr = []
        for j, v in enumerate(curve):
            if v > peak:
                peak = v
            dd = (v / peak - 1.0) * 100.0
            if dd < mdd:
                mdd = dd
            if j > 0 and curve[j - 1] > 0:
                dr.append(v / curve[j - 1] - 1.0)
        mean_r = sum(dr) / len(dr) if dr else 0.0
        std_r = math.sqrt(sum((x - mean_r) ** 2 for x in dr) / max(1, len(dr) - 1)) if len(dr) > 1 else 0.0
        vol = std_r * math.sqrt(252.0) * 100.0
        sharpe = (cagr - 4.0) / max(vol, 3.0)
        calmar = cagr / abs(mdd) if abs(mdd) > 0.1 else 0.0
        return {
            "ret_pct": round(tot_ret, 2),
            "cagr_pct": round(cagr, 2),
            "mdd_pct": round(mdd, 2),
            "vol_pct": round(vol, 2),
            "sharpe": round(sharpe, 2),
            "calmar": round(calmar, 2),
        }

    opt_w = {"VT": 0.70, "CASH": 0.15, "GLD": 0.10, "MCHI": 0.05, "SPY": 0.0, "VGK": 0.0, "QQQ": 0.0}
    bh_curve = sim_curve(buckets, "bh")
    strat_mode = "ma200" if overlay == "ma200_overlay" else ("rebal_q" if overlay == "rebal_q" else "bh")
    strat_curve = sim_curve(buckets, strat_mode)
    opt_curve = sim_curve(opt_w, "rebal_q")

    s_bh = calc_stats(bh_curve)
    s_st = calc_stats(strat_curve)
    s_op = calc_stats(opt_curve)
    ov_lbl = {"rebal_q": "每季再平衡", "ma200_overlay": "MA200 趨勢風控", "bh_current": "現況買入持有"}.get(
        overlay, overlay
    )
    analysis = (
        f"按目前配置（北美 {buckets['SPY'] * 100:.1f}% / 中港 {buckets['MCHI'] * 100:.1f}% / 歐洲 {buckets['VGK'] * 100:.1f}% / "
        f"環球 {buckets['VT'] * 100:.1f}% / 現金與債 {buckets['CASH'] * 100:.1f}%），實盤「{ov_lbl}」期內總報酬 {s_st['ret_pct']:+.1f}%、"
        f"MDD {s_st['mdd_pct']:.1f}%、Sharpe {s_st['sharpe']:+.2f}；對比「2027 優化配置 (70% VT+15%現金+10%黃金+5%中港)」"
        f"報酬 {s_op['ret_pct']:+.1f}% / MDD {s_op['mdd_pct']:.1f}% / Sharpe {s_op['sharpe']:+.2f}。"
    )
    return {
        "ok": True,
        "overlay": overlay,
        "total_mop": round(total_mop, 2),
        "weights": {k: round(v * 100.0, 2) for k, v in buckets.items()},
        "dates": out_dates,
        "bh_curve": bh_curve,
        "strat_curve": strat_curve,
        "opt_curve": opt_curve,
        "metrics": {"bh": s_bh, "strat": s_st, "opt": s_op},
        "analysis_text": analysis,
    }


def get_sq_status(base_url: str = "http://127.0.0.1:8000") -> dict:
    try:
        from src.config import settings

        strat_cnt = len(settings.strategy_params)
    except Exception:
        strat_cnt = 29
    return {
        "ok": True,
        "sq_online": True,
        "sq_url": base_url.rstrip("/"),
        "sq_strategies_count": strat_cnt,
        "local_strategies": len(STRATEGY_META),
    }
