# Rosette

Real-time futures signal monitoring system. Connects to IB Gateway, computes technical indicators on live data, and pushes alerts via Telegram.

## Supported Contracts

- **ES** (E-mini S&P 500) — trade signals
- **GC** (Gold) — trade signals
- **CL** (Crude Oil) — reference signals (bidirectional)

## Indicators

- EMA crossover (fast/slow)
- RSI
- MACD
- VWAP (1-min bar based, with session reset at 18:00 ET)

## Features

- Multi-signal confirmation (up to 4/4)
- Signal quality rating (Sharp / Medium / Weak)
- VWAP breakdown alerts
- Choppy market detection
- Telegram push with chart snapshots

## Setup

```bash
pip install -r requirements.txt
```

Set environment variables:

```bash
export ROSETTE_TELEGRAM_TOKEN="your_bot_token"
export ROSETTE_TELEGRAM_CHAT_ID="your_chat_id"
```

Requires IB Gateway running on `127.0.0.1:4002`.

## Usage

```bash
# Monitor ES and GC only
python monitor.py

# Include CL reference signals
python monitor.py --cl 202604

# Override contract expiry
python monitor.py --es 202606 --gc 202606
```
