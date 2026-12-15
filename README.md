### [https://implication-table-minimizer.onrender.com/](https://implication-table-minimizer.onrender.com/)
# FSM Implication Table Minimizer

![FSM Implication Table Minimizer Banner](static/img/hero-banner.jpg)

一套結合 **$O(N^2 \cdot |\Sigma|)$ 蘊涵表（Implication Table）狀態最小化引擎**、**雙層混合式 AI 視覺辨識（離線 Pure-NumPy MLP + 雲端 Gemini Vision）** 與 **互動式 SVG 狀態圖／序列模擬器** 的有限狀態機（Mealy / Moore FSM）化簡工具。

---

## 核心特色

### 1. 高效能最小化引擎（`fsm_minimizer/core/`）
- **支援機型與字母表**：完整支援 **Mealy** 與 **Moore** 有限狀態機，以及自訂輸入符號集 $\Sigma$（前端支援 `1–6` 組自訂輸入符號如 `0, 1, 2` 或 `a, b`；核心引擎支援任意 $|\Sigma| \ge 1$）。
- **$O(N^2 \cdot |\Sigma|)$ 反向相依傳播**：以反向相依圖（Reverse-Dependency Graph）搭配波前 BFS 取代傳統 $O(N^4)$ 反覆掃描，並透過 Union-Find 確保等價分割遞移性與代表狀態順序穩定。
- **可達性分析與逐步回放**：支援從指定初始狀態（Initial State）進行 BFS 可達性檢查與選用自動裁切（Prune Unreachable），並完整記錄每一輪 Pass 被劃叉（`×`）的狀態對與推導原因供前端滑桿逐步回放。

### 2. 雙層混合式 AI 數字與狀態表辨識（`fsm_minimizer/vision/`）
- **Tier 1 — 本地離線 Pure-NumPy 11 類 MLP（零金鑰即可運作）**：
  - 內建 `400.35 KB` 輕量權重（`digits_mlp.npz`），無須安裝 PyTorch 或 Tesseract，單次 CPU 推論平均約 **`5 ms`**。
  - 支援手寫畫布（Canvas）、單格圖片上傳、多位數連通元件分割（CCL）、**Top-3 候選數字一鍵修正**，以及數值網格狀態表離線掃描（`mode="local"`）。
  - 具備四層非數字防呆拒絕機制（幾何墨水比例、顯式 `non_digit` 第 11 類、信心度 `< 0.65` 與資訊熵 `> 1.4` 門檻、`allowed_digits` 檢查），遇到空白或雜訊嚴格回傳 HTTP `422`，絕不靜默猜測。
- **Tier 2 — 延遲載入雲端 Gemini Vision（`gemini-2.5-flash`）**：
  - 僅在設定 `GEMINI_API_KEY`（或 `GOOGLE_API_KEY`）且請求需要時才於 Request 階段初始化，附逾時控制與嚴格 JSON Schema 驗證，可處理手寫或英文字母狀態名稱（如 `a..g`、`S0`、`IDLE`）之複雜表格（`mode="gemini"`）。
- 詳細模型選型比較與基準數據請參閱 [`docs/AI_DIGIT_RECOGNITION_EVALUATION.md`](docs/AI_DIGIT_RECOGNITION_EVALUATION.md)。

### 3. Swiss Minimal 介面與工程輔助工具（`templates/` & `static/`）
- **三步驟流暢工作流**：`1 Setup` → `2 Table` → `3 Result` 方向性滑動轉場、內建 4 組教科書驗證範例，並支援跟隨系統的 **淺色／深色模式（Dark Mode）**。
- **零依賴雙圖並排 SVG 狀態圖**：支援 `Compare`（`Original ↔ Minimized` 並排對照）、等價類同色標記、跨圖滑鼠懸停／鍵盤聚焦同步高亮，以及不可達狀態虛線標示。
- **輸入序列模擬器（Equivalence Simulator）**：輸入測試序列（如 `010110`）即可單步（`Step`）或自動播放（`Play`），於化簡前後兩張狀態圖同步高亮當前節點與轉移邊，即時驗證輸出序列一致性（`Match ✓`）。
- **高效表格編輯**：支援 `Ctrl+V` 剪貼簿直接貼上螢幕截圖（依畫面自動分流至數字彈窗或表格 OCR）、Excel / TSV / CSV 多格貼上、50 步 `Undo / Redo`（`Ctrl+Z` / `Ctrl+Y`）與 `localStorage` 草稿自動保存。
- **多格式工程與報告匯出**：一鍵匯出 **CSV**、**JSON**、獨立向量圖 **SVG**、可合成 **Verilog-2001**（`localparam` + `always @(*)` `case`）、**Markdown** 與 **LaTeX** 表格。

---

## 快速開始

### 環境需求
- **Python** `>= 3.11`
- （選用）**Node.js** `>= 18`（僅執行前端 DOM 整合測試時使用）

### 1. 安裝套件

```bash
git clone https://github.com/s11359021/Implication-Table-Minimizer.git
cd Implication-Table-Minimizer
pip install -r requirements.txt
```

### 2. （選用）設定 Gemini API 金鑰
不設定金鑰亦可完整使用所有最小化功能、本地手寫／圖片數字辨識與數值網格表格掃描。若需啟用雲端複雜／手寫表格掃描，請在專案根目錄建立 `.env`：

```env
GEMINI_API_KEY=your_gemini_api_key_here
```

### 3. 啟動伺服器

```bash
python app.py
```

開啟瀏覽器前往 `http://127.0.0.1:5000`。  
若於正式環境部署，亦可使用 Gunicorn：

```bash
gunicorn -w 2 -b 0.0.0.0:5000 app:app
```

---

## 環境變數說明

所有設定皆於 `fsm_minimizer/config.py` 延遲載入，無匯入期副作用：

| 變數名稱 | 預設值 | 說明 |
|---|---|---|
| `GEMINI_API_KEY` | `None` | Google Gemini API 金鑰（亦相容 `GOOGLE_API_KEY`） |
| `GEMINI_MODEL` | `gemini-2.5-flash` | 雲端表格掃描使用之 Gemini 模型名稱 |
| `GEMINI_TIMEOUT_SECONDS` | `20.0` | 雲端 API 請求逾時秒數 |
| `MAX_UPLOAD_BYTES` | `5242880` | 圖片上傳大小上限（預設 5 MiB，超限回傳 JSON `413`） |
| `DIGIT_CONFIDENCE_THRESHOLD` | `0.65` | 本地數字辨識最低信心度門檻 |
| `DIGIT_MAX_ENTROPY` | `1.4` | 本地數字辨識最大 Shannon Entropy 上限 |
| `DIGIT_WEIGHTS_PATH` | `fsm_minimizer/vision/weights/digits_mlp.npz` | 本地 MLP 權重檔路徑 |
| `CORS_ORIGINS` | `*` | 允許的 CORS 來源（逗號分隔或 `*`） |
| `PORT` | `5000` | `python app.py` 監聽連接埠 |

---

## HTTP API 端點

| 方法與路徑 | 說明 |
|---|---|
| `GET /` | 前端單頁工作流介面 |
| `GET /health` | 回傳服務健康狀態、`local_digit_model_ready` 與 `gemini_configured` |
| `POST /api/minimize` | 執行 Mealy / Moore 狀態最小化，回傳等價類、最小化轉移列與每輪 Implication Pass |
| `POST /api/recognize-digit` | 本地辨識單一或多位數圖片（`multipart/form-data` 欄位 `image`、`allow_multi`、`allowed_digits`），回傳預測值與 Top-3 `candidates` |
| `POST /scan` | 掃描完整狀態轉移表圖片（`multipart/form-data` 欄位 `image`、`mode=auto\|local\|gemini`） |

### `POST /api/minimize` 請求範例

```json
{
  "machine_type": "mealy",
  "input_symbols": ["0", "1"],
  "initial_state": "a",
  "prune_unreachable": false,
  "transitions": [
    { "state": "a", "next_states": { "0": "b", "1": "c" }, "outputs": { "0": "0", "1": "0" } },
    { "state": "b", "next_states": { "0": "d", "1": "f" }, "outputs": { "0": "0", "1": "1" } },
    { "state": "c", "next_states": { "0": "f", "1": "e" }, "outputs": { "0": "1", "1": "0" } },
    { "state": "d", "next_states": { "0": "b", "1": "e" }, "outputs": { "0": "0", "1": "0" } },
    { "state": "e", "next_states": { "0": "f", "1": "c" }, "outputs": { "0": "1", "1": "0" } },
    { "state": "f", "next_states": { "0": "g", "1": "a" }, "outputs": { "0": "1", "1": "1" } },
    { "state": "g", "next_states": { "0": "f", "1": "d" }, "outputs": { "0": "0", "1": "1" } }
  ]
}
```

---

## 測試與模型訓練

### 執行完整自動化測試套件
涵蓋核心演算法（含隨機 FSM 對照 Hopcroft Oracle 交叉驗證）、API 路由、圖片前處理與 OOD 拒絕、回歸測試及 Live HTTP + Node.js DOM 端對端工作流驗證：

```bash
python -m unittest discover -s tests -v
```

### 評估或重新訓練本地數字辨識模型

```bash
# 執行印刷／擾動／反白／多位數／非數字拒絕與本地表格掃描基準評測
python scripts/evaluate_digit_pipeline.py

# 重新產生合成資料集並訓練 11 類 Pure-NumPy MLP 權重（digits_mlp.npz）
python scripts/train_digit_model.py
```

---

## 專案目錄結構

```text
Implication-Table-Minimizer/
├── app.py                              # Flask Application Factory (create_app) 與 WSGI 入口
├── fsm_minimizer/
│   ├── config.py                       # 延遲載入之環境變數設定 (AppConfig)
│   ├── core/
│   │   ├── implication.py              # O(N^2 * |Σ|) 蘊涵表最小化核心與可達性分析
│   │   └── models.py                   # FSM 資料結構與結構化驗證例外
│   ├── vision/
│   │   ├── preprocessing.py            # 影像驗證、極性正規化、Otsu 二值化、CCL 分割與網格擷取
│   │   ├── digit_classifier.py         # Pure-NumPy 11 類 MLP 推論與 Top-3 候選擷取
│   │   ├── gemini_scanner.py           # 延遲載入 Gemini 2.5 Flash 表格掃描與 Schema 驗證
│   │   ├── pipeline.py                 # 統一數字辨識與 Auto / Local / Gemini 表格掃描管線
│   │   └── weights/digits_mlp.npz      # 預訓練浮點模型權重 (400.35 KB)
│   └── web/
│       └── routes.py                   # Web 頁面與 JSON API Blueprint
├── templates/
│   └── index.html                      # 三步驟工作流 HTML 主殼層
├── static/
│   ├── css/styles.css                  # Swiss Minimal 設計系統、動畫與淺／深色模式色票
│   ├── img/hero-banner.jpg             # 主視覺橫幅圖
│   └── js/                             # 9 個零建置依賴模組化前端腳本 (api, state, exporters,
│                                       # table_editor, digit_pad, diagram, simulator, renderer, main)
├── scripts/
│   ├── train_digit_model.py            # 離線 MLP 模型重訓練腳本
│   └── evaluate_digit_pipeline.py      # 準確率、FPR 與推論延遲評測腳本
├── docs/
│   └── AI_DIGIT_RECOGNITION_EVALUATION.md
├── tests/                              # 45 項單元、API、回歸與端對端驗收測試
├── requirements.txt
├── requirements-dev.txt
├── pyproject.toml
└── LICENSE
```

---

## 授權條款（License）

本專案採用 [MIT License](LICENSE) 授權。
