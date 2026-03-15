import os

# IB Gateway 配置
IB_HOST = "127.0.0.1"
IB_PORT = 4002  # paper trading
IB_CLIENT_ID = 1

# Telegram 配置（从环境变量读取）
TELEGRAM_TOKEN = os.environ.get("ROSETTE_TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("ROSETTE_TELEGRAM_CHAT_ID", "")

# 监控品种配置（expiry: 合约到期月份 YYYYMM, vwap_buffer: VWAP缓冲点数）
CONTRACTS = [
    {"symbol": "ES", "exchange": "CME", "currency": "USD", "expiry": "202603", "vwap_buffer": 2, "mode": "trade"},
    {"symbol": "GC", "exchange": "COMEX", "currency": "USD", "expiry": "202604", "vwap_buffer": 1, "mode": "trade"},
    {"symbol": "CL", "exchange": "NYMEX", "currency": "USD", "expiry": "202604", "vwap_buffer": 0.03, "mode": "reference"},
]

# K线周期
BAR_SIZE = "5 mins"

# 技术指标参数
EMA_FAST = 5
EMA_SLOW = 10
RSI_PERIOD = 14
MACD_FAST = 12
MACD_SLOW = 26
MACD_SIGNAL = 9

# 信号提醒阈值（主信号 + 确认信号总数）
ALERT_NORMAL = 2   # 普通提醒
ALERT_STRONG = 3   # 强提醒
ALERT_STRONGEST = 4  # 最强提醒
