# StockQ Pro (`stock-quant`) — 多市場量化回測、組合配置與實時盯盤工作站

> **版本**：Engine `v1.1.0` · StockQ Pro 工作台 `v4.0`  
> **技術棧**：FastAPI · SQLite (WAL) / PostgreSQL · Redis / Celery（可選） · Numba / Backtrader / Optuna · ECharts 量化前端

`stock-quant` 是一套生產級全棧量化投研與實時盯盤系統。以 **本地優先（Local-First）統一數據管線** 整合 **Interactive Brokers (IB) / TradingView / Yahoo Finance / 東方財富 (AKShare) / Twelve Data / Binance WebSocket** 等多數據源自動降級；內建 **29+ 可回測策略**、**20+ 組合與風險模型**、**雙引擎回測（向量化快路徑 + Backtrader 進階撮合）**、**異步任務佇列（支援 Pipeline 與 DAG）**、**多幣種資產結算** 與 **AI 智能投研助手**。

---

## ✨ 核心特性

- **🖥️ StockQ Pro 量化工作台 v4.0（`/app`）**
  - 統一深色無滾動條設計系統（`pro.css`）、`Ctrl + K` 全域命令面板、頂欄即時行情跑馬燈、「工作標的」跨頁聯動欄與右側**多幣種資產配置欄（Allocation Rail）**。
  - 支援**台／陸股（紅漲綠跌）與美股（綠漲紅跌）**配色一鍵切換（CSS 變數 `--quote-up` / `--quote-down` 全站圖表與掛牌同步響應）。
  - 按頁懶載入模組（`module-loader.js` + ESM 灰階載入架構）與 `DataStream` 前端數據流引擎（四層 TTL 緩存、優先級請求佇列、請求防抖合併、虛擬滾動渲染）。
- **⚡ 極速啟動與雙引擎計算核心**
  - **PEP 562 按需懶加載**：CLI 入口啟動僅需 **~10 ms**；Web 服務將 Numba/LLVM、SciPy 與 33 個外部數據源探針延遲至實際調用時載入。
  - **智能單進程／多進程切換**：Windows 或未啟用 Redis 時自動採用單進程 async 原地運行（啟動 **~5 秒**，消除 `spawn` 多進程冷啟動風暴與記憶體任務佇列分裂）；Linux + Redis / PostgreSQL 生產環境支援多 Worker 與 Celery 分散式擴展。
  - **雙引擎回測 + Numba JIT**：常規技術指標策略自動走向量化快路徑（毫秒級），複雜撮合（滑點、T+1、漲跌停、移動止損）走 Backtrader 引擎；核心指標（RSI / MACD / ATR / SMA）支援 Numba 加速。
- **📋 企業級任務中心（佇列 · Pipeline · DAG · SSE）**
  - 回測、參數尋優（Grid / Optuna 早停剪枝）、Walk-Forward、組合優化與批量下載統一納入異步任務池，支援 **SSE 實時進度串流（`/api/task-events`）**、看門狗超時熔斷、失敗自動重試、管道（Pipeline）與有向無環圖（DAG）編排。
- **🌍 全球多市場與加密貨幣實時子系統**
  - 涵蓋 **A 股、港股、美股、全球主要指數、ETF、外匯與大宗商品** 分組掛牌，以及支援 **HKD / MOP / USD / CNY** 的多幣種組合結算。
  - 獨立 **加密貨幣子系統（`/api/crypto/*`）**：內建 Binance WebSocket 實時串流（`trade` / `kline` / `ticker` / `depth`）、短週期 K 線聚合、30+ 專用技術指標、盤口微結構（買賣壓力／大單偵測）與多維告警引擎。
- **🤖 AI 投研助手 & MCP Agent 接入**
  - 內建 OpenAI 兼容 Tool-Calling 智能問答（`/api/llm/*`），可直接調用本地行情、回測與指標工具；同時提供標準 **MCP Server** 供 Claude / Cursor / Antigravity 等 Agent 直接接入。
- **🛡️ 生產級可觀測性與運維 SOP**
  - 內建輕量 SOP 健檢（`/api/health/sop`、`python main.py ops check/probe`）、Prometheus 指標（`/metrics`）、Grafana 面板模板、可選 OpenTelemetry 追蹤與 Sentry 異常上報。

---

## 🚀 快速開始

### 方式一：本機直接運行（開箱即用 · 預設免登入）

```bash
cd stock-quant

# 1. 安裝核心依賴
pip install -r requirements.txt

# 2.（可選）預載常用示範數據（日 K、股票目錄、板塊快照）
python main.py seed

# 3. 啟動 Web 服務（預設端口 8000）
python main.py serve
```

啟動後於瀏覽器訪問：

| 入口 URL | 頁面說明 |
| :--- | :--- |
| `http://127.0.0.1:8000/app` | **StockQ Pro 量化工作台 v4.0**（主工作站） |
| `http://127.0.0.1:8000/` | 產品介紹落地頁（`home.html`） |
| `http://127.0.0.1:8000/manual` | 線上使用手冊 |
| `http://127.0.0.1:8000/admin` | 系統管理後台（功能／策略／任務全域開關與用戶管理） |
| `http://127.0.0.1:8000/docs` | FastAPI OpenAPI / Swagger 互動文檔 |

> 💡 **本地免登入直連說明**：本機開發預設啟用免登入模式（未帶 Token 時自動以預設 `admin` 身份放行 REST API 與 WebSocket `/ws`，開箱即可查看數據與提交回測）。若需測試或啟用完整帳號權限驗證，請設置環境變數 `SQ_REQUIRE_AUTH=1`。

---

### 方式二：Docker Compose 部署（推薦生產／多進程環境）

```bash
cp .env.example .env
# 編輯 .env：生產環境請務必設置 SQ_JWT_SECRET、SQ_CORS_ORIGINS、SQ_REQUIRE_AUTH=1

# 基礎啟動（FastAPI 應用 + Redis 跨進程快取）
docker compose up -d --build
```

**進階 Profile 組合：**

```bash
# 含 Nginx 反向代理（對外端口 80）
docker compose --profile proxy up -d

# 含 PostgreSQL + Celery 分散式任務 Worker + Nginx（完整生產棧）
docker compose --profile postgres --profile celery --profile proxy up -d

# 僅啟動單容器應用（不啟用外部 Redis，使用容器內 LRU 緩存）
SQ_REDIS_ENABLED=false docker compose up -d app
```

**常用維運指令：**

```bash
docker compose ps               # 查看服務健康狀態
docker compose logs -f app      # 追蹤應用日誌
docker compose restart app      # 重啟應用服務
docker compose down             # 停止並移除容器（./data 與 ./logs 掛載於宿主機不丟失）
```

---

## 🖥️ StockQ Pro 工作台模組一覽（`/app`）

工作台採用「單一 `.main` 縱向滾動容器 + 隱藏滾動條」規範，透過 `module-loader.js` 按頁動態載入對應模組與圖表引擎：

| 側欄分組 / 頁面 | 前端模組 | 核心功能摘要 |
| :--- | :--- | :--- |
| **總覽** | `dashboard-pro.js` + `currency-manager.js` | 全球分組掛牌看板、系統延遲與資料量 KPI、運維 SOP 狀態膠囊、多幣種資產總覽 |
| **任務中心** | `tasks-pro.js` / `esm/pages/tasks.mjs` | 執行中／等待佇列即時監控、SSE 進度更新、任務詳情日誌、批次取消與清理、容量調整 |
| **自選股** | `watchlist-pro.js` | 多分組自選股管理、即時漲跌與迷你走勢、快速跳轉回測／詳情 |
| **選股器** | `scanner-pro.js` | 技術面與基本面多條件複合篩選 |
| **預警中心** | `alerts-pro.js` | 價格／漲跌幅／指標預警規則 CRUD、多通知渠道（Webhook/企微/釘釘/TG/飛書/郵件）測試與歷史 |
| **策略庫** | `strategy-catalog.js` | 策略分類檢索、可回測狀態／方案篩選、收藏點讚、一鍵帶入回測 |
| **策略回測** | `backtest-pro.js` + `backtest-symbol-picker.js` | 跨市場標的選擇器、進階交易成本與風控參數（滑點/T+1/漲跌停/止損止盈）、淨值與交易明細導出 |
| **多維對比** | `compare-pro.js` / `esm/pages/compare.mjs` | 單股全策略排行／夏普回撤散點／Top 5 淨值曲線、多股票區間收益與相關性矩陣、CSV/PNG 導出 |
| **回測歷史** | `backhistory-pro.js` | 歷史回測紀錄檢索、參數回溯與結果對比 |
| **資產庫** | `assets-pro.js` | 個股／指數深度詳情抽屜、日 K／分時圖（跟隨漲跌色偏好）、財務摘要與資產配置聯動 |
| **資金流** | `capitalflow-pro.js` | 大盤主力資金流向、北向資金追蹤、行業／概念板塊熱力圖 |
| **參數優化 / WF / 熱力圖** | `analysis-tools-pro.js` | 網格搜索、Optuna 貝葉斯尋優（含早停剪枝）、Walk-Forward 滾動驗證、雙參數敏感度熱力圖 |
| **數據中心** | `data-pro.js` | 本地 K 線覆蓋統計、增量／全量下載、分鐘線與基本面同步 |
| **組合 / 信號 / 風險 / 市場** | `legacy-bridge.js`（按需橋接） | 20+ 組合配置模型、實時信號強度、蒙特卡羅與壓力測試、模擬盤（Paper Trading）、定時調度與數據源探測 |
| **AI 助手** | `ai-assistant.js` | 量化問答、策略解讀與工具調用互動面板 |
| **方案定價 / 設定** | `pricing-pro.js` · `settings-pro.js` | 方案配額檢視、漲跌配色（台陸股／美股）、預設結算幣種、運維 SOP 健檢面板 |

---

## 💻 CLI 命令大全

`main.py` 採用懶加載分發器（`src/cli/run.py`），無需載入重型套件即可秒級執行配置檢查與運維指令：

### 1. 服務啟動、配置與運維健檢

```bash
# Web 服務啟動
python main.py serve                         # 啟動服務（預設 0.0.0.0:8000）
python main.py serve --port 8080 --reload    # 指定端口與開發熱重載
python main.py serve --workers 4             # 顯式指定多進程 Worker 數（建議搭配 Redis）

# 配置檢視與校驗
python main.py config show --verbose         # 查看完整配置摘要、策略預設參數與組合模板
python main.py config validate               # 校驗端口、股票代碼、策略參數與 Redis 連線

# 運維 SOP 健檢（本機 DB 審計 / HTTP 探活 / CI 門禁）
python main.py ops check                     # 本機資料庫、索引與數據管線 SOP 健檢
python main.py ops check --json --ci         # 輸出 JSON 並以狀態碼作為 CI 門禁
python main.py ops probe --url http://127.0.0.1:8000/api/health/sop --ci
```

### 2. 數據預載、歷史下載與全球股票庫

```bash
# 一鍵預載示範數據（日 K、股票目錄、實時快照、板塊、基本面）
python main.py seed
python main.py seed --with-backtest --sync-universe --force

# 下載與增量更新日 K
python main.py download                      # 下載 watchlist 全部標的
python main.py download 000001 600519        # 下載指定代碼
python main.py download --incremental        # 增量補齊最新交易日數據

# A 股 + 港股 + 美股市值前 20,000 股票庫管理
python main.py stock-universe sync --max 20000
python main.py stock-universe stats
python main.py stock-universe list --market a_share --limit 20
```

### 3. 策略回測、尋優、篩選與信號

```bash
# 策略管理
python main.py strategy list                 # 列出內建與用戶自定義策略
python main.py strategy create my_alpha      # 生成自定義策略模板至 strategies/
python main.py strategy leaderboard          # 查看策略排行榜

# 單策略 / 全策略回測
python main.py backtest 000001               # 預設 dual_ma 回測
python main.py backtest 600519 macd          # 指定策略回測
python main.py backtest 000001 all           # 全策略橫向回測對比

# 參數優化、Walk-Forward 與熱力圖
python main.py optimize 000001 dual_ma --method optuna --objective sharpe
python main.py auto-optimize 600519          # 全自動多策略尋優
python main.py walkforward 600519 dual_ma    # Walk-Forward 滾動樣本外驗證
python main.py heatmap 000001 dual_ma        # 參數敏感度熱力圖

# 選股篩選、信號、風險與報告導出
python main.py screen                        # 多條件量化選股
python main.py signals current 000001 600519 # 實時技術信號掃描
python main.py risk 000001                   # 個股風險指標分析（VaR / CVaR / 波動率）
python main.py monte-carlo 000001 dual_ma    # 蒙特卡羅路徑模擬
python main.py rolling-metrics 000001 dual_ma
python main.py report full 000001            # 生成分析報告（full / comparison / strategy）
python main.py export 000001                 # 導出回測與交易數據
```

### 4. 投資組合模型、實時盯盤、排程與用戶管理

```bash
# 基礎與進階組合模型（支援 --alloc "dual_ma:000001,macd:600519,bollinger:000858"）
python main.py portfolio                     # 基礎等權／預設重平衡組合
python main.py dynamic-portfolio             # 滾動夏普動態調權
python main.py risk-parity                   # 風險平價（Risk Parity）
python main.py mvo                           # 均值-方差優化（Markowitz MVO）
python main.py hrp                           # 層次風險平價（Hierarchical Risk Parity）
python main.py black-litterman               # Black-Litterman 模型
python main.py cvar                          # 條件風險價值（CVaR）最小化組合
python main.py kelly                         # Kelly 公式最優倉位
python main.py vol-target                    # 目標波動率動態調倉
python main.py max-diversification           # 最大分散化比率組合
python main.py anti-correlation              # 反相關性組合
python main.py regime-switch                 # 市場狀態切換組合
python main.py adaptive-regime               # 自適應市場狀態組合
python main.py voting-portfolio              # 多策略投票組合
python main.py momentum-of-momentum          # 策略動量再動量輪動
python main.py multi-timeframe               # 多週期共振組合
python main.py dynamic-rebalance             # 閾值觸發動態再平衡
python main.py sector-limit                  # 行業暴露上限約束組合
python main.py degradation                   # 策略衰退偵測與降權
python main.py arbitrate                     # 多策略衝突信號仲裁

# 實時盯盤與 APScheduler 定時任務
python main.py monitor                       # 終端機實時行情盯盤與預警
python main.py scheduler list                # 查看排程任務目錄與下次執行時間
python main.py scheduler setup               # 按配置註冊預設排程套件
python main.py scheduler run incremental_update

# 用戶管理
python main.py user list
python main.py user create alice --role user
python main.py user reset-password alice
```

---

## 🌐 Web API 全景索引

後端由 `src/api/app.py` 掛載 **31 個領域路由模組**（完整 Schema 可啟動服務後查閱 `/docs` 或 `/openapi.json`）：

### 1. 健康檢查、運維 SOP 與可觀測性
| 端點 | 方法 | 說明 |
| :--- | :--- | :--- |
| `/api/health` | `GET` | 快速健康檢查（DB 狀態、標的數、日 K 總量、運行時間，帶 10s 快取） |
| `/api/health/sop` | `GET` | 輕量運維 SOP 健檢（供前端頂欄與輪詢探活，帶 30s 快取） |
| `/api/health/detailed` | `GET` | 深度健康報告（DB 索引審計、數據管線指標、Redis、磁碟與記憶體） |
| `/api/data-sources/health` | `GET` | 33 個註冊數據源評分、可用性與熔斷器（Circuit Breaker）即時狀態 |
| `/api/external/check` | `GET` / `POST` | 對外數據接口註冊表快照與主動全量探測（`/run`） |
| `/metrics` | `GET` | Prometheus 監控指標導出 |
| `/api/config` · `/api/status` | `GET` | 系統公開配置與運行狀態摘要 |

### 2. 異步任務中心、Pipeline / DAG 與緩存
| 端點 | 方法 | 說明 |
| :--- | :--- | :--- |
| `/api/tasks` · `/api/tasks/queue` | `GET` | 任務列表、執行佇列快照與統計 |
| `/api/tasks/{task_id}` | `GET` / `DELETE` | 單任務詳情（含結果／錯誤／日誌）與刪除 |
| `/api/tasks/{task_id}/cancel` · `/retry` | `POST` | 取消執行中任務／重試失敗任務 |
| `/api/tasks/pipeline` · `/api/tasks/dag` | `POST` | 建立串行任務管道（Pipeline）或有向無環圖（DAG）工作流 |
| `/api/task-events` | `GET` | **SSE（Server-Sent Events）** 實時任務狀態串流推送 |
| `/api/cache/stats` · `/api/cache/clear` | `GET` / `POST` | 查詢或清除計算結果緩存（LRU / Redis） |

### 3. 全球掛牌、資產詳情、A 股與數據中心
| 端點 | 方法 | 說明 |
| :--- | :--- | :--- |
| `/api/indices/charts` · `/catalog` | `GET` | 全球指數／港美 A 股／外匯／商品分組掛牌（支援 `scope=topbar\|dashboard\|all`） |
| `/api/assets/{symbol}/detail` | `GET` | 跨市場資產詳情、歷史走勢與統計 |
| `/api/dashboard/market-charts` | `GET` | 市場主力資金流、北向資金與板塊熱力圖聚合數據 |
| `/api/stocks` · `/api/stocks/{code}/kline` | `GET` | 本地股票清單與日 K 線查詢（支援缺資料自動排隊補齊） |
| `/api/stocks/download` · `/update` | `POST` | 提交歷史下載與增量更新任務 |
| `/api/stocks/compare` | `POST` | 多標的區間收益率與相關性對比 |
| `/api/stock-universe` · `/stats` · `/sync` | `GET` / `POST` | 三地市值前 20,000 股票池查詢與同步 |
| `/api/data/minutes` · `/sectors` · `/fundamentals` | `GET` / `POST` | 分鐘 K 線、行業概念板塊、財報基本面（PE/PB/ROE）與龍虎榜 |

### 4. 回測、參數尋優、因子、ML 與組合結算
| 端點 | 方法 | 說明 |
| :--- | :--- | :--- |
| `/api/backtest` · `/advanced` · `/multi` | `POST` | 單策略回測、進階撮合回測（滑點/T+1/漲跌停/止損）、全策略並行對比 |
| `/api/backtest/history` · `/compare` | `GET` | 回測歷史紀錄查詢與多筆結果對比 |
| `/api/backtest/target-search` | `POST` | 目標收益／夏普導向自動策略與參數搜索 |
| `/api/optimize` · `/api/auto-optimize` | `POST` | 網格搜索 / Optuna 貝葉斯優化（支援 `median`/`percentile`/`hyperband` 剪枝） |
| `/api/walkforward` · `/api/heatmap` | `POST` | Walk-Forward 滾動驗證與雙參數敏感度熱力圖 |
| `/api/portfolio` · `/api/portfolio/{method}` | `POST` | 等權、預設組合、有效前沿、風險平價、MVO、HRP、Black-Litterman、Kelly 等 |
| `/api/portfolio/settlement/*` · `/api/allocation/*` | `GET` / `POST` | 多幣種（HKD/MOP/USD/CNY）持倉結算、即時匯率換算與右側配置欄同步 |
| `/api/indicators/*` · `/api/factors/*` | `GET` / `POST` | 快速技術指標計算與多因子分析端點 |
| `/api/ml-strategy/*` · `/api/stress/*` · `/api/paper/*` | `GET` / `POST` | 機器學習策略訓練／推論、極端行情壓力測試、模擬交易帳本 |

### 5. 加密貨幣、AI 助手、認證計費與 WebSocket
| 端點 | 方法 | 說明 |
| :--- | :--- | :--- |
| `/api/crypto/symbols` · `/realtime` · `/kline` | `GET` | 加密貨幣交易對、WS 優先實時報價與多週期 K 線 |
| `/api/crypto/indicators` · `/microstructure` | `GET` | 30+ 加密技術指標、盤口買賣壓力與大單微結構分析 |
| `/api/crypto/alerts` · `/ws/status` · `/ws/subscribe` | `GET` / `POST` | 加密動態訂閱與多維度告警管理 |
| `/api/llm/status` · `/api/llm/chat` | `GET` / `POST` | AI 投研助手狀態與串流／工具調用對話 |
| `/api/auth/*` · `/api/user/*` · `/api/billing/*` | `GET` / `POST` | JWT 註冊登入、個人自選與預警同步、訂閱方案與配額管理 |
| `/api/admin/*` | `GET` / `POST` | 管理員用戶管理與功能／策略／任務全域開關控制 |
| `ws://host/ws` | `WebSocket` | 實時行情快照、預警觸發與任務進度雙向推送 |

---

## 📈 內建策略與量化風險體系

### 29 個引擎內建策略（`src/core/strategies/`）

所有策略透過 `@register_strategy` 模組化註冊，亦可於 `strategies/` 目錄放置繼承 `StrategyBase` 的自定義 `.py` 策略（啟動時自動通過 AST 安全審計並載入）：

| 類別 | 內建策略代號 |
| :--- | :--- |
| **趨勢跟蹤（13）** | `dual_ma`（雙均線）、`ema_cross`（指數均線）、`triple_ma`（三均線）、`pullback_ma`（均線回踩）、`macd`、`turtle`（海龜交易）、`breakout`（N 日突破）、`donchian`（唐奇安通道）、`supertrend`、`adx_trend`、`parabolic_sar`、`atr_trail`（ATR 移動止損）、`momentum`（ROC 動量） |
| **均值回歸（4）** | `bollinger`（布林帶）、`bollinger_squeeze`（布林收窄突破）、`mean_reversion`（Z-Score 回歸）、`envelope`（均線包絡線） |
| **振盪指標（5）** | `rsi`、`kdj`、`cci`、`williams_r`（威廉指標）、`macd_rsi`（雙重確認） |
| **量價共振（4）** | `volume_price`（量價齊升）、`ema_volume`（均線放量）、`vwap`（成交量加權均價）、`obv`（能量潮） |
| **日內／網格／複合（3）** | `dual_thrust`、`grid`（等比／等差網格）、`composite`（多策略投票合成） |

### 核心風險與績效指標

每次回測與組合評估自動計算完整風險報酬指標：
- **收益與效率**：總收益率、年化收益率（CAGR）、Sharpe Ratio、Sortino Ratio、Calmar Ratio、Information Ratio
- **尾部與回撤風險**：最大回撤（Max Drawdown）、回撤恢復天數、年化波動率、**VaR (95%)**、**CVaR / Expected Shortfall (95%)**
- **交易與基準歸因**：勝率、月勝率、盈虧比、總交易次數、相對基準 **Alpha**、**Beta** 與跟蹤誤差（Tracking Error）

---

## 🗄️ 數據來源與統一爬取管線

系統遵循 **「本地優先 + 緩衝防抖 + 多源熔斷降級」** 原則（詳見 `src/core/market_fetch.py` 與 `src/core/data_pipeline.py`）：

| 資產類別 | 優先級與主數據源 | 自動降級備選源 |
| :--- | :--- | :--- |
| **全球指數 / 港美股 / ETF** | Interactive Brokers (選配) → TradingView → 本地 SQLite 緩衝 → **Yahoo Finance** | 東方財富全球接口、新浪全球、Twelve Data |
| **A 股日 K / 實時行情** | 本地 SQLite 緩衝 → **Yahoo Finance**（`.SS` / `.SZ`） | 東方財富（AKShare / HTTP 直連）、新浪、騰訊、網易 |
| **A 股分鐘線 / 財報 / 資金流** | **東方財富（AKShare）**（分時、北向資金、板塊、龍虎榜、PE/PB/ROE 財報鏈） | 本地快照快取降級 |
| **加密貨幣** | **Binance WebSocket 實時串流** → Binance REST | CoinGecko、CoinCap、Twelve Data |
| **外匯匯率（多幣種結算）** | Frankfurter / Yahoo Finance（`USDCNH=X` 等） | 新浪外匯、內建基準匯率兜底 |

- **防重複爬取緩衝**：同一標的在 `SQ_DATA_FETCH_BUFFER_HOURS`（預設 12 小時）內命中本地庫即直接返回；缺資料時可經任務中心統一排隊補齊（`SQ_KLINE_PREFETCH_VIA_TASKS=true`），避免高併發請求重複打爆外網。
- **SQLite WAL 批量寫入佇列**：啟用 `db-writer` 背景執行緒合併批量寫入與延遲快取刷新（`flush_deferred_data_cache_clear`），大幅降低 SQLite 鎖競爭。

---

## 📂 專案結構

```text
stock-quant/
├── main.py                      # 統一 CLI 與 Web 服務極速入口
├── celery_worker.py             # 可選 Celery 分散式任務 Worker 入口
├── Dockerfile / docker-compose.yml / nginx.conf / render.yaml
├── alembic.ini / migrations/    # 資料庫遷移腳本（支援 SQLite / PostgreSQL）
├── requirements.txt             # 核心依賴（另有 -dev.txt / -mcp.txt / -ib.txt）
├── strategies/                  # 用戶自定義策略目錄（自動安全掃描載入）
├── src/
│   ├── config.py                # Pydantic 全局配置中心（SQ_ 環境變數映射）
│   ├── cli/                     # 按需懶加載 CLI 解析器（parser.py / run.py / commands/）
│   ├── api/
│   │   ├── app.py               # FastAPI 應用生命週期、安全/限流/GZip 中間件
│   │   ├── ws.py / sse.py / ndjson.py  # WebSocket、SSE 與 NDJSON 串流支援
│   │   └── routers/             # 31 個領域 API 路由模組
│   ├── core/
│   │   ├── database/            # Schema v11、連接池、遷移與種子數據（seed.py）
│   │   ├── strategies/          # 29 個內建策略註冊表與實作
│   │   ├── indicators/          # NumPy / Numba JIT 快速技術指標核心
│   │   ├── crypto/              # 加密貨幣 WS 串流、微結構分析與告警子系統
│   │   ├── backtest.py / optimize.py / portfolio.py / walkforward.py
│   │   ├── market_fetch.py / data_pipeline.py / data_sources.py
│   │   ├── task_manager.py      # 異步任務池、Pipeline/DAG、看門狗自癒
│   │   └── auth.py / entitlements.py / admin_controls.py
│   ├── engine/                  # 向量化與事件驅動回測輔助引擎
│   ├── integrations/            # LLM 智能助手（llm/）、MCP Server（mcp/）、Sentry
│   ├── marketplace/             # 策略目錄與市集擴展
│   ├── models/                  # 用戶與領域資料模型
│   ├── monitoring/              # OpenTelemetry 與監控探針
│   └── utils/                   # 日誌、Prometheus 指標與通用工具
├── static/
│   ├── app.html                 # StockQ Pro v4.0 工作台主頁（/app）
│   ├── home.html                # 產品落地頁（/）
│   ├── admin.html               # 管理後台（/admin）
│   ├── css/pro.css              # Pro 設計系統與響應式佈局
│   └── js/
│       ├── data-stream.js       # 前端四層快取、優先級佇列與虛擬滾動引擎
│       ├── api.js               # API 客戶端（Token、任務輪詢、錯誤處理）
│       └── pro/                 # Pro 核心框架（app.js、module-loader.js、modules/、esm/、ui/）
├── tests/                       # 106 個自動化測試模組（單元、API、認證、穩定性、Playwright UI）
└── docs/                        # 完整說明書（manual/）、運維 Runbooks 與架構文檔
```

---

## ⚙️ 環境變數與安全配置

複製 `.env.example` 為 `.env` 即可自定義配置（所有欄位皆以 `SQ_` 為前綴）：

| 環境變數 | 說明 | 本機開發預設 | 私有生產建議 |
| :--- | :--- | :--- | :--- |
| `SQ_WEB_PORT` | Web 服務監聽端口 | `8000` | `8000`（前置 Nginx/TLS） |
| `SQ_WEB_WORKERS` | Uvicorn Worker 數（Windows/無 Redis 未顯式指定時自動單進程） | 自動 `1` | `2~4`（需啟用 Redis） |
| `SQ_REQUIRE_AUTH` | 是否強制要求 JWT 登入（`0`=本地免登入直連，`1`=強制認證） | `0`（免登入） | **`1`（必設）** |
| `SQ_WS_AUTH_REQUIRED` | WebSocket `/ws` 是否強制校驗 Token | 免登入時 `false` | **`true`** |
| `SQ_JWT_SECRET` | JWT 簽名密鑰（未設時本地持久化於 `data/.jwt_secret`） | 自動生成 | **必設 ≥32 字元強隨機值** |
| `SQ_CORS_ORIGINS` | 允許跨域的前端網域（逗號分隔，勿用 `*`） | `localhost` | **實際前端 HTTPS 網域** |
| `SQ_DEMO_MODE` | 公開演示模式（GET 開放、寫入受限、自動填充示範股） | `false` | `false`（演示站設 `true`） |
| `SQ_DATABASE_URL` | 留空使用本地 SQLite（`data/stock.db`）；填寫則切換 PostgreSQL | `""` (SQLite) | PostgreSQL URL 或持久化卷 |
| `SQ_REDIS_ENABLED` | 啟用 Redis 跨進程快取與限流器 | `false` | **`true`** |
| `SQ_OPTUNA_PRUNER` | Optuna 早停剪枝器（`none` / `median` / `percentile` / `hyperband`） | `none` | `median` 或 `hyperband` |
| `SQ_LLM_API_KEY` | AI 投研助手 API Key（支援 OpenAI 兼容端點 `SQ_LLM_API_BASE`） | `""` | 按需配置（勿提交入庫） |

**私有生產環境啟動範例：**

```bash
export SQ_REQUIRE_AUTH=1
export SQ_DEMO_MODE=false
export SQ_WS_AUTH_REQUIRED=true
export SQ_JWT_SECRET=$(openssl rand -hex 32)
export SQ_CORS_ORIGINS=https://quant.your-domain.com
python main.py serve
```

---

## 🔌 MCP Server（AI Agent 接入）

本專案內建 MCP Server，可讓支援 Model Context Protocol 的 AI 助手直接查詢健康狀態、數據源、策略清單並執行量化任務：

```bash
pip install -r requirements-mcp.txt
python -m src.integrations.mcp.server
```

詳細設定與可用 Tools（`sq_health`、`sq_list_strategies`、`sq_data_sources` 等）請參閱 [docs/MCP.md](docs/MCP.md)。

---

## 🧪 測試與品質驗證

專案包含 **106 個測試檔案**，涵蓋單元測試、API 煙霧測試、認證與寫入保護、多幣種帳本、數據管線與 Playwright 瀏覽器互動測試：

```bash
# 1. 日常開發與 CI 全量測試（pytest 環境自動啟用標準認證檢查）
SQ_DEMO_MODE=true pytest tests/ -q

# 2. 認證與寫入保護專項測試
pytest tests/test_auth_flow.py tests/test_auth_write_protection.py -q

# 3. 程式碼風格與靜態檢查
ruff check src/core/
flake8 src/ tests/ strategies/ --max-line-length=120 --ignore=E501,W503,E203

# 4. Playwright 前端 UI 煙霧測試（需先啟動 python main.py serve）
pip install -r requirements-dev.txt
playwright install chromium
pytest tests/test_ui_playwright_smoke.py -v
```

---

## 📚 文檔導航

| 文檔路徑 | 內容說明 |
| :--- | :--- |
| [docs/manual/README.md](docs/manual/README.md) | **完整項目說明書目錄（01–15 章）**：概覽、快速開始、API 參考、策略系統、前端架構、資料庫設計、部署與測試 |
| [docs/manual/06-前端說明.md](docs/manual/06-前端說明.md) | StockQ Pro 工作台路由、模組懶載入與 UI 組件規範 |
| [docs/manual/13-架構設計.md](docs/manual/13-架構設計.md) | 核心架構設計決策與資料流向圖 |
| [docs/manual/15-文件索引.md](docs/manual/15-文件索引.md) | 全倉庫模組與檔案職責索引 |
| [docs/CRYPTO_WS.md](docs/CRYPTO_WS.md) | 加密貨幣 WebSocket 實時串流、微結構分析與告警架構說明 |
| [docs/PRODUCTION_READINESS.md](docs/PRODUCTION_READINESS.md) | 生產就緒檢查清單（安全、效能、測試、監控優先級對照） |
| [docs/DEPLOY_PERFORMANCE.md](docs/DEPLOY_PERFORMANCE.md) | 部署性能調優指南（快取、Worker、SQLite WAL / PostgreSQL） |
| [docs/TELEMETRY_SETUP.md](docs/TELEMETRY_SETUP.md) | Prometheus / Grafana（[grafana-dashboard.json](docs/grafana-dashboard.json)）/ OpenTelemetry 設定 |
| [docs/runbooks/README.md](docs/runbooks/README.md) | 運維 SOP Runbooks（日常健檢決策樹、數據管線排障、Uptime Kuma 監控） |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | 常見問題與故障排除指南 |
| [docs/MCP.md](docs/MCP.md) | MCP Server 部署與 Agent 工具接入說明 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 貢獻指南、策略開發檢查清單與提交規範 |
