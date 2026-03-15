import pandas as pd
import numpy as np
from numba import njit


def calc_ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False).mean()


def calc_rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.where(delta > 0, 0.0)
    loss = -delta.where(delta < 0, 0.0)
    avg_gain = gain.ewm(com=period - 1, min_periods=period).mean()
    avg_loss = loss.ewm(com=period - 1, min_periods=period).mean()
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


def calc_macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    ema_fast = calc_ema(series, fast)
    ema_slow = calc_ema(series, slow)
    macd_line = ema_fast - ema_slow
    signal_line = calc_ema(macd_line, signal)
    histogram = macd_line - signal_line
    return macd_line, signal_line, histogram


def calc_vwap(df: pd.DataFrame) -> pd.Series:
    """计算 VWAP，需要 high, low, close, volume 列。
    期货交易日以 18:00 ET 为分界线（CME 期货 session 从前一天 18:00 到当天 17:00）。
    """
    typical_price = (df["high"] + df["low"] + df["close"]) / 3

    # 将日期转为 US/Eastern 来判断交易日分界
    dt = pd.to_datetime(df["date"])
    if dt.dt.tz is not None:
        dt_et = dt.dt.tz_convert("US/Eastern")
    else:
        dt_et = dt.dt.tz_localize("US/Eastern")

    # 期货交易日：18:00 ET 开始新的一天
    # 把 18:00 之后的归到"下一个交易日"
    trading_day = dt_et.apply(lambda x: x.date() if x.hour >= 18 else (x - pd.Timedelta(days=1)).date())
    day_change = trading_day != trading_day.shift(1)
    day_change.iloc[0] = True

    cum_vol = 0.0
    cum_tp_vol = 0.0
    vwap = pd.Series(np.nan, index=df.index)

    for i in range(len(df)):
        if day_change.iloc[i]:
            cum_vol = 0.0
            cum_tp_vol = 0.0
        cum_vol += df["volume"].iloc[i]
        cum_tp_vol += typical_price.iloc[i] * df["volume"].iloc[i]
        if cum_vol > 0:
            vwap.iloc[i] = cum_tp_vol / cum_vol

    return vwap


@njit
def _vwap_from_ticks(prices, sizes, day_ids):
    """Numba 加速的 tick 级别 VWAP 计算。
    对每个 trading day 分别累积 price*size 和 size，返回逐 tick 的 VWAP。
    """
    n = len(prices)
    vwap = np.empty(n, dtype=np.float64)
    cum_vol = 0.0
    cum_pv = 0.0
    prev_day = day_ids[0]

    for i in range(n):
        if day_ids[i] != prev_day:
            cum_vol = 0.0
            cum_pv = 0.0
            prev_day = day_ids[i]
        cum_vol += sizes[i]
        cum_pv += prices[i] * sizes[i]
        vwap[i] = cum_pv / cum_vol if cum_vol > 0 else np.nan
    return vwap


def calc_vwap_from_ticks(tick_df: pd.DataFrame) -> pd.DataFrame:
    """从 tick 数据计算 VWAP，返回带 time 和 vwap 列的 DataFrame。
    tick_df 需要有 time, price, size 列。
    """
    if tick_df is None or len(tick_df) == 0:
        return pd.DataFrame(columns=["time", "vwap"])

    dt = pd.to_datetime(tick_df["time"])
    if dt.dt.tz is not None:
        dt_et = dt.dt.tz_convert("US/Eastern")
    else:
        dt_et = dt.dt.tz_localize("UTC").dt.tz_convert("US/Eastern")

    # 期货交易日：18:00 ET 开始新的一天
    hours = dt_et.dt.hour.values
    dates = dt_et.dt.date
    # trading_day_id: 用整数编码，18:00+ 归当天，之前归前一天
    day_ids = np.zeros(len(tick_df), dtype=np.int64)
    for i in range(len(tick_df)):
        d = dates.iloc[i]
        if hours[i] >= 18:
            day_ids[i] = d.toordinal()
        else:
            day_ids[i] = d.toordinal() - 1

    prices = tick_df["price"].values.astype(np.float64)
    sizes = tick_df["size"].values.astype(np.float64)

    vwap_arr = _vwap_from_ticks(prices, sizes, day_ids)

    result = pd.DataFrame({"time": dt, "vwap": vwap_arr})
    return result


def compute_all(df: pd.DataFrame, ema_fast=5, ema_slow=10,
                rsi_period=14, macd_fast=12, macd_slow=26, macd_signal=9):
    """计算所有指标并返回增强后的 DataFrame。"""
    df = df.copy()
    df["ema_fast"] = calc_ema(df["close"], ema_fast)
    df["ema_slow"] = calc_ema(df["close"], ema_slow)
    df["rsi"] = calc_rsi(df["close"], rsi_period)
    df["macd"], df["macd_signal"], df["macd_hist"] = calc_macd(
        df["close"], macd_fast, macd_slow, macd_signal
    )
    df["vwap"] = calc_vwap(df)
    return df
