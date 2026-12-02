# Stonks 📈

AI-powered US stock news aggregator, portfolio advisor, and multi-channel conversational assistant (Web + LINE Messaging API).

## Key Features
- **Portfolio Manager with Transaction Calculator & Direct Override**:
  - Log `BUY`/`SELL` trades in the **Settings** page to automatically compute your new net share count, weighted average price per share, and net holding cost.
  - Or click **Edit** on any holding row to directly override `Shares`, `Avg Price ($)`, or `Net Holding Cost ($)` if broker fees or rounding differ.
- **USD ⇄ THB Currency Conversion**:
  - Toggle between `USD $` and `THB ฿` in the top bar.
  - Exchange rate and live stock quotes update every **2 minutes** automatically, with a manual `[↻]` refresh button for on-demand updates.
- **Multi-Source Free News & High-Signal Quantitative Context**:
  - Aggregates and deduplicates ticker news from **Finnhub**, **Yahoo Finance (`yfinance`)**, and **Google News RSS** with clickable source reference links.
  - Enriches news with a compact quantitative packet per ticker (`RSI(14)`, `50d/200d SMA`, `52W High/Low`, `Next Earnings Countdown`, `Analyst Target Price Range`) and a **Macro Pre-Market Pulse** (`SPY`, `QQQ`, `^VIX`, `^TNX`).
- **Live Frontier AI Brain via OpenRouter**:
  - Fetches OpenRouter's live `/api/v1/models` catalog (with live $/1M token pricing) so you can select frontier reasoning models (`Claude 5 / Opus`, `Gemini 4`, `GPT-6`, `DeepSeek`, etc.) directly in the UI.
- **Always-Visible AI Advice & 7-Day Resumable Chat (Desktop & Mobile Responsive)**:
  - **Main Page**: Split view on desktop (Portfolio & News on the left; AI Strategic Advice + inline chat thread + ready-to-type input box on the right) and native-feeling tabbed layout on mobile.
  - **7-Day Rolling History**: Search and resume any of the past 7 days' chat sessions on the Web UI, while **LINE** webhook replies always bind to today's active session.
- **Pre-Market Daily Scheduler**:
  - Automatically runs 30 minutes before NYSE/NASDAQ market open (`09:00 AM America/New_York`, Mon–Fri) and pushes the daily briefing to your LINE account.

---

## Quick Start (Local Development)

### 1. Backend (FastAPI + Python 3.12)
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend (Vite + React + TypeScript)
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` in your browser.

---

## Production / OCI Free Tier Deployment (Docker Compose)
```bash
cp .env.example .env
docker compose up -d --build
```
The unified app (FastAPI API + built Vite SPA) will be served on `http://localhost:8000`, and your LINE webhook endpoint is `/api/webhooks/line`.
