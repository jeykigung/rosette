from dataclasses import dataclass, field
import pandas as pd


@dataclass
class SignalResult:
    symbol: str
    price: float
    timestamp: str

    # 主信号
    ema_cross: bool  # EMA5 > EMA10
    ema_fast_val: float
    ema_slow_val: float

    # 确认信号
    rsi_above_50: bool
    rsi_val: float

    macd_cross: bool
    macd_val: float
    macd_signal_val: float

    vwap_above: bool
    vwap_val: float

    # 方向: "long" 或 "short"（reference 模式用）
    direction: str = "long"

    # 消失确认
    ema_lost: bool = False       # EMA5 刚跌破 EMA10
    vwap_lost: bool = False      # 价格刚跌破 VWAP

    # VWAP session 开盘后经过的分钟数
    vwap_minutes: int = 999

    # 信号质量
    momentum: float = 0.0        # 最近3根K线价格变化
    vol_ratio: float = 0.0       # 当前成交量 / 均量
    consec_bars: int = 0         # 连续同方向K线数
    body_ratio: float = 0.0      # 平均实体占比（实体/振幅）

    @property
    def quality_label(self) -> str:
        score = 0
        if abs(self.momentum) > 5:
            score += 1
        if self.vol_ratio > 1.2:
            score += 1
        if self.consec_bars >= 3:
            score += 1
        if self.body_ratio > 0.6:
            score += 1
        if score >= 3:
            return "⚡ Sharp"
        elif score >= 2:
            return "💪 中等"
        else:
            return "🐌 弱势"

    def format_quality(self) -> str:
        return (
            f"{self.quality_label} | "
            f"动量: {'📈' if self.momentum >= 0 else '📉'}{self.momentum:+.1f}/3根 | "
            f"量能: {self.vol_ratio:.1f}x | "
            f"连续: {self.consec_bars}根 | "
            f"实体: {self.body_ratio:.0%}"
        )

    @property
    def active_count(self) -> int:
        count = 0
        if self.ema_cross:
            count += 1
        if self.rsi_above_50:
            count += 1
        if self.macd_cross:
            count += 1
        if self.vwap_above:
            count += 1
        return count

    @property
    def should_alert(self) -> bool:
        """主信号必须触发，且总共至少2个条件满足。"""
        return self.ema_cross and self.active_count >= 2

    @property
    def has_lost(self) -> bool:
        return self.ema_lost or self.vwap_lost

    @property
    def alert_level(self) -> str:
        count = self.active_count
        if count >= 4:
            return "STRONGEST"
        elif count >= 3:
            return "STRONG"
        else:
            return "NORMAL"

    def format_message(self) -> str:
        count = self.active_count
        # 提醒等级标识
        if count >= 4:
            header = f"🔥🔥🔥 {self.symbol} 最强信号 ({count}/4)"
        elif count >= 3:
            header = f"🔥🔥 {self.symbol} 强信号 ({count}/4)"
        else:
            header = f"⚠️ {self.symbol} 普通信号 ({count}/4)"

        lines = [header, ""]

        # EMA
        ema_diff = self.ema_fast_val - self.ema_slow_val
        if self.ema_cross:
            lines.append(f"✅ EMA5 > EMA10 (差值: {ema_diff:+.2f})")
        else:
            lines.append(f"❌ EMA5 < EMA10 (差值: {ema_diff:+.2f})")

        # RSI
        rsi_diff = self.rsi_val - 50
        if self.rsi_above_50:
            rsi_line = f"✅ RSI: {self.rsi_val:.1f} (高于50, +{rsi_diff:.1f})"
            if self.rsi_val >= 70:
                rsi_line += " ⚠️ 超买"
            lines.append(rsi_line)
        else:
            rsi_line = f"❌ RSI: {self.rsi_val:.1f} (低于50, {rsi_diff:.1f})"
            if self.rsi_val <= 30:
                rsi_line += " ⚠️ 超卖"
            lines.append(rsi_line)

        # MACD
        macd_diff = self.macd_val - self.macd_signal_val
        if self.macd_cross:
            lines.append(f"✅ MACD > 信号线 (MACD: {self.macd_val:.4f}, 信号线: {self.macd_signal_val:.4f}, 差值: {macd_diff:+.4f})")
        else:
            lines.append(f"❌ MACD < 信号线 (MACD: {self.macd_val:.4f}, 信号线: {self.macd_signal_val:.4f}, 差距: {macd_diff:+.4f})")

        # VWAP
        vwap_diff = self.price - self.vwap_val
        vwap_pct = (vwap_diff / self.vwap_val) * 100 if self.vwap_val else 0
        vwap_warn = " ⚠️ VWAP刚重置,参考价值不足" if self.vwap_minutes < 30 else ""
        if self.vwap_above and vwap_diff < 0:
            lines.append(f"🔜 即将上穿 VWAP (价格: {self.price:.2f}, VWAP: {self.vwap_val:.2f}, {vwap_diff:+.2f}, 趋势向上){vwap_warn}")
        elif self.vwap_above:
            lines.append(f"✅ 价格 > VWAP (价格: {self.price:.2f}, VWAP: {self.vwap_val:.2f}, +{vwap_diff:.2f} / +{vwap_pct:.2f}%){vwap_warn}")
        else:
            lines.append(f"❌ 价格 < VWAP (价格: {self.price:.2f}, VWAP: {self.vwap_val:.2f}, {vwap_diff:.2f} / {vwap_pct:.2f}%){vwap_warn}")

        lines.append("")
        lines.append(f"💰 价格: {self.price:.2f} | ⏰ {self.timestamp}")
        lines.append(self.format_quality())

        return "\n".join(lines)

    @property
    def should_alert_ref(self) -> bool:
        """Reference 模式：不要求 EMA 主信号，2/4 就推。"""
        return self.active_count >= 2

    def format_reference(self) -> str:
        """Reference 模式的消息格式（纯文字，带方向）。"""
        if self.direction == "long":
            icon = "🛢️📈"
            dir_label = "多头"
            count = self.active_count
        else:
            icon = "🛢️📉"
            dir_label = "空头"
            count = 4 - self.active_count

        if count >= 4:
            header = f"{icon} {self.symbol} {dir_label}最强信号 ({count}/4)"
        elif count >= 3:
            header = f"{icon} {self.symbol} {dir_label}强信号 ({count}/4)"
        else:
            header = f"{icon} {self.symbol} {dir_label}信号 ({count}/4)"

        lines = [header, ""]

        ema_diff = self.ema_fast_val - self.ema_slow_val
        vwap_diff = self.price - self.vwap_val
        rsi_warn = ""
        if self.rsi_val >= 70:
            rsi_warn = " ⚠️ 超买"
        elif self.rsi_val <= 30:
            rsi_warn = " ⚠️ 超卖"
        vwap_warn = " ⚠️ VWAP刚重置" if self.vwap_minutes < 30 else ""

        if self.direction == "long":
            lines.append(f"{'✅' if self.ema_cross else '❌'} EMA5{'>' if self.ema_cross else '<'}EMA10 ({ema_diff:+.2f})")
            lines.append(f"{'✅' if self.rsi_above_50 else '❌'} RSI: {self.rsi_val:.1f}{rsi_warn}")
            lines.append(f"{'✅' if self.macd_cross else '❌'} MACD{'>' if self.macd_cross else '<'}Signal")
            lines.append(f"{'✅' if self.vwap_above else '❌'} {'>' if self.vwap_above else '<'}VWAP (价格: {self.price:.2f}, VWAP: {self.vwap_val:.2f}, {vwap_diff:+.2f}){vwap_warn}")
        else:
            ema_bear = not self.ema_cross
            rsi_bear = not self.rsi_above_50
            macd_bear = not self.macd_cross
            vwap_bear = not self.vwap_above
            lines.append(f"{'✅' if ema_bear else '❌'} EMA5{'<' if ema_bear else '>'}EMA10 ({ema_diff:+.2f})")
            lines.append(f"{'✅' if rsi_bear else '❌'} RSI: {self.rsi_val:.1f}{rsi_warn}")
            lines.append(f"{'✅' if macd_bear else '❌'} MACD{'<' if macd_bear else '>'}Signal")
            lines.append(f"{'✅' if vwap_bear else '❌'} {'<' if vwap_bear else '>'}VWAP (价格: {self.price:.2f}, VWAP: {self.vwap_val:.2f}, {vwap_diff:+.2f}){vwap_warn}")

        lines.append("")
        lines.append(f"💰 {self.price:.2f} | ⏰ {self.timestamp}")
        return "\n".join(lines)

    def format_lost(self) -> str:
        """格式化信号消失确认消息。"""
        lines = [f"🔻 {self.symbol} 信号消失确认", ""]
        ema_diff = self.ema_fast_val - self.ema_slow_val
        vwap_diff = self.price - self.vwap_val

        if self.ema_lost:
            lines.append(f"❌ EMA5 已跌破 EMA10 (差值: {ema_diff:+.2f})")
        if self.vwap_lost:
            vwap_pct = (vwap_diff / self.vwap_val) * 100 if self.vwap_val else 0
            lines.append(f"❌ 价格已跌破 VWAP ⚠️ 注意止盈/止损 (价格: {self.price:.2f}, VWAP: {self.vwap_val:.2f}, {vwap_diff:+.2f} / {vwap_pct:+.2f}%)")

        lines.append("")
        lines.append(f"当前信号: {self.active_count}/4")
        lines.append(f"💰 价格: {self.price:.2f} | ⏰ {self.timestamp}")
        return "\n".join(lines)


def evaluate_signals(df, symbol: str, prev_result=None, vwap_buffer: float = 2) -> SignalResult | None:
    """基于最新K线判断信号。prev_result 用于判断消失确认。"""
    if len(df) < 2:
        return None

    curr = df.iloc[-1]
    prev = df.iloc[-2]

    # 主信号：EMA5 在 EMA10 上方
    ema_cross = curr["ema_fast"] > curr["ema_slow"]

    # RSI：超过50触发，跌破48消失
    if curr["rsi"] > 50:
        rsi_above = True
    elif curr["rsi"] < 48:
        rsi_above = False
    else:
        rsi_above = prev["rsi"] >= 48

    # MACD 在信号线上方
    macd_cross = curr["macd"] > curr["macd_signal"]

    # 价格 vs VWAP（带趋势预测 + 品种缓冲）
    buf = vwap_buffer
    vwap_valid = not (curr["vwap"] != curr["vwap"])  # NaN check
    if vwap_valid:
        vwap_diff = curr["close"] - curr["vwap"]
        # 最近3根K线趋势
        if len(df) >= 4:
            recent_trend = curr["close"] - df.iloc[-4]["close"]
        else:
            recent_trend = curr["close"] - prev["close"]

        if vwap_diff > buf:
            # 明确在上方
            vwap_above = True
        elif vwap_diff < -buf:
            # 明确在下方
            vwap_above = False
        elif vwap_diff > 0:
            # 在上方但接近缓冲区内，看趋势
            vwap_above = True if recent_trend >= 0 else False
        elif vwap_diff >= -buf:
            # 在下方但接近，看是否在涨（预测上穿）
            vwap_above = True if recent_trend > buf else False
        else:
            vwap_above = False
    else:
        vwap_above = False

    timestamp = str(curr.get("date", ""))

    # 计算 VWAP session 开盘后经过的分钟数
    vwap_minutes = 999
    try:
        bar_time = curr["date"]
        if not isinstance(bar_time, pd.Timestamp):
            bar_time = pd.to_datetime(bar_time)
        if bar_time.tzinfo is not None:
            bar_et = bar_time.tz_convert("US/Eastern")
        else:
            bar_et = bar_time.tz_localize("US/Eastern")
        h = bar_et.hour
        if h >= 18:
            mins_since = (h - 18) * 60 + bar_et.minute
        else:
            # 18:00 到午夜 = 360 分钟, 加上午夜到现在
            mins_since = (24 - 18 + h) * 60 + bar_et.minute
        vwap_minutes = mins_since
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"vwap_minutes 计算失败: {e}")

    # 消失确认判断
    ema_lost = False
    if prev_result and prev_result.ema_cross and not ema_cross:
        ema_lost = True

    vwap_lost = False
    if prev_result and prev_result.vwap_above and not vwap_above:
        vwap_lost = True

    # 信号质量计算
    # 1. 动量：最近3根K线价格变化
    momentum = curr["close"] - df.iloc[-4]["close"] if len(df) >= 4 else curr["close"] - prev["close"]

    # 2. 量能：当前成交量 vs 最近20根均量
    avg_vol = df["volume"].tail(20).mean()
    vol_ratio = curr["volume"] / avg_vol if avg_vol > 0 else 0

    # 3. 连续同方向K线
    consec = 0
    direction = 1 if curr["close"] >= curr["open"] else -1
    for i in range(len(df) - 1, max(len(df) - 10, -1), -1):
        bar = df.iloc[i]
        bar_dir = 1 if bar["close"] >= bar["open"] else -1
        if bar_dir == direction:
            consec += 1
        else:
            break

    # 4. 最近3根K线平均实体占比
    body_ratios = []
    for i in range(-1, max(-4, -len(df)) - 1, -1):
        bar = df.iloc[i]
        rng = bar["high"] - bar["low"]
        body = abs(bar["close"] - bar["open"])
        body_ratios.append(body / rng if rng > 0 else 0)
    body_ratio = sum(body_ratios) / len(body_ratios) if body_ratios else 0

    return SignalResult(
        symbol=symbol,
        price=curr["close"],
        timestamp=timestamp,
        ema_cross=ema_cross,
        ema_fast_val=curr["ema_fast"],
        ema_slow_val=curr["ema_slow"],
        rsi_above_50=rsi_above,
        rsi_val=curr["rsi"],
        macd_cross=macd_cross,
        macd_val=curr["macd"],
        macd_signal_val=curr["macd_signal"],
        vwap_above=vwap_above,
        vwap_val=curr["vwap"],
        ema_lost=ema_lost,
        vwap_lost=vwap_lost,
        vwap_minutes=vwap_minutes,
        momentum=momentum,
        vol_ratio=vol_ratio,
        consec_bars=consec,
        body_ratio=body_ratio,
    )
