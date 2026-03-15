import io
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.patches import FancyBboxPatch
import numpy as np
import pandas as pd


def draw_candlesticks(ax, df):
    """在 ax 上画K线图。"""
    dates = mdates.date2num(df["date"])
    width = 0.002  # K线宽度（适合5分钟间隔）

    for i in range(len(df)):
        o, h, l, c = df["open"].iloc[i], df["high"].iloc[i], df["low"].iloc[i], df["close"].iloc[i]
        d = dates[i]

        if c >= o:
            color = "#26a69a"  # 涨：绿色
            body_bottom = o
            body_height = c - o
        else:
            color = "#ef5350"  # 跌：红色
            body_bottom = c
            body_height = o - c

        # 上下影线
        ax.plot([d, d], [l, h], color=color, linewidth=0.8, zorder=1)
        # K线实体
        if body_height == 0:
            body_height = (h - l) * 0.01 or 0.01  # 十字星
        rect = plt.Rectangle((d - width / 2, body_bottom), width, body_height,
                              facecolor=color, edgecolor=color, linewidth=0.5, zorder=2)
        ax.add_patch(rect)


def generate_chart(df: pd.DataFrame, symbol: str, signal_result) -> bytes:
    """生成包含K线、EMA、VWAP、RSI、MACD 的信号图表，返回 PNG bytes。"""
    # 只取最近 60 根K线（5小时）
    plot_df = df.tail(60).copy()
    plot_df["date"] = pd.to_datetime(plot_df["date"])
    # 转换为纽约时间，然后去掉时区信息让 matplotlib 正确显示
    if plot_df["date"].dt.tz is not None:
        plot_df["date"] = plot_df["date"].dt.tz_convert("US/Eastern").dt.tz_localize(None)

    fig, axes = plt.subplots(3, 1, figsize=(12, 8), height_ratios=[3, 1, 1],
                              sharex=True, gridspec_kw={"hspace": 0.08})
    fig.patch.set_facecolor("#1e1e1e")
    fig.suptitle(f"{symbol} 5min Signal Chart", fontsize=14, fontweight="bold", color="white")

    for ax in axes:
        ax.set_facecolor("#1e1e1e")
        ax.tick_params(colors="white", labelsize=8)
        ax.spines["top"].set_color("#333")
        ax.spines["bottom"].set_color("#333")
        ax.spines["left"].set_color("#333")
        ax.spines["right"].set_color("#333")

    ax_price, ax_rsi, ax_macd = axes

    # ---- K线 + EMA + VWAP ----
    draw_candlesticks(ax_price, plot_df)
    ax_price.plot(plot_df["date"], plot_df["ema_fast"], color="#f39c12", linewidth=1.2, label="EMA5")
    ax_price.plot(plot_df["date"], plot_df["ema_slow"], color="#3498db", linewidth=1.2, label="EMA10")
    ax_price.plot(plot_df["date"], plot_df["vwap"], color="#9b59b6", linewidth=1, linestyle="--", label="VWAP")

    # 标记信号点
    if signal_result and signal_result.ema_cross:
        last_date = plot_df["date"].iloc[-1]
        last_price = plot_df["close"].iloc[-1]
        ax_price.scatter([last_date], [last_price], color="#ff0", s=120, zorder=5, marker="^", edgecolors="white")
        ax_price.annotate("SIGNAL", (last_date, last_price),
                         textcoords="offset points", xytext=(0, 15),
                         ha="center", fontsize=9, fontweight="bold", color="#ff0")

    ax_price.legend(loc="upper left", fontsize=8, facecolor="#2a2a2a", edgecolor="#555", labelcolor="white")
    ax_price.set_ylabel("Price", color="white")
    ax_price.grid(True, alpha=0.15, color="gray")
    ax_price.autoscale_view()

    # ---- RSI ----
    ax_rsi.plot(plot_df["date"], plot_df["rsi"], color="#e67e22", linewidth=1)
    ax_rsi.axhline(y=50, color="gray", linestyle="--", linewidth=0.8)
    ax_rsi.axhline(y=70, color="#ef5350", linestyle="--", linewidth=0.5, alpha=0.6)
    ax_rsi.axhline(y=30, color="#26a69a", linestyle="--", linewidth=0.5, alpha=0.6)
    ax_rsi.set_ylabel("RSI", color="white")
    ax_rsi.set_ylim(15, 85)
    ax_rsi.grid(True, alpha=0.15, color="gray")

    # ---- MACD ----
    colors = ["#26a69a" if v >= 0 else "#ef5350" for v in plot_df["macd_hist"]]
    ax_macd.bar(plot_df["date"], plot_df["macd_hist"], color=colors, width=0.003, alpha=0.7)
    ax_macd.plot(plot_df["date"], plot_df["macd"], color="#3498db", linewidth=1, label="MACD")
    ax_macd.plot(plot_df["date"], plot_df["macd_signal"], color="#e74c3c", linewidth=1, label="Signal")
    ax_macd.legend(loc="upper left", fontsize=8, facecolor="#2a2a2a", edgecolor="#555", labelcolor="white")
    ax_macd.set_ylabel("MACD", color="white")
    ax_macd.grid(True, alpha=0.15, color="gray")

    # X轴格式
    ax_macd.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M ET"))
    plt.xticks(rotation=45, color="white")

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)
    buf.seek(0)
    return buf.read()
