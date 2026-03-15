#!/usr/bin/env python3
"""
Rosette - ES/GC 期货技术信号监控系统
连接 IB Gateway，监控 5 分钟K线，检测信号并推送 Telegram。
"""

import sys
import logging
import argparse
from datetime import datetime

import pandas as pd
from ib_insync import IB, Future, util

from config import (
    IB_HOST, IB_PORT, IB_CLIENT_ID, CONTRACTS, BAR_SIZE,
    EMA_FAST, EMA_SLOW, RSI_PERIOD, MACD_FAST, MACD_SLOW, MACD_SIGNAL,
)
from indicators import compute_all, calc_vwap, calc_vwap_from_ticks
from signals import evaluate_signals
from chart import generate_chart
from notifier import send_alert_sync

# 日志配置
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def connect_ib() -> IB:
    """连接 IB Gateway。"""
    ib = IB()
    logger.info(f"正在连接 IB Gateway {IB_HOST}:{IB_PORT} ...")
    ib.connect(IB_HOST, IB_PORT, clientId=IB_CLIENT_ID)
    logger.info("IB Gateway 连接成功")
    return ib


def make_contract(cfg: dict) -> Future:
    """创建期货合约对象。"""
    contract = Future(
        symbol=cfg["symbol"],
        lastTradeDateOrContractMonth=cfg["expiry"],
        exchange=cfg["exchange"],
        currency=cfg["currency"],
    )
    return contract


def fetch_bars(ib: IB, contract: Future) -> pd.DataFrame | None:
    """获取5分钟K线数据。"""
    try:
        bars = ib.reqHistoricalData(
            contract,
            endDateTime="",
            durationStr="2 D",
            barSizeSetting=BAR_SIZE,
            whatToShow="TRADES",
            useRTH=False,
            formatDate=1,
        )
        if not bars:
            logger.warning(f"{contract.symbol}: 无K线数据")
            return None

        df = util.df(bars)
        return df
    except Exception as e:
        logger.error(f"{contract.symbol} 获取K线失败: {e}")
        return None


def fetch_vwap_bars(ib: IB, contract: Future) -> pd.DataFrame | None:
    """获取1分钟K线用于 VWAP 计算。"""
    try:
        bars = ib.reqHistoricalData(
            contract,
            endDateTime="",
            durationStr="1 D",
            barSizeSetting="1 min",
            whatToShow="TRADES",
            useRTH=False,
            formatDate=1,
        )
        if not bars:
            return None
        return util.df(bars)
    except Exception as e:
        logger.error(f"{contract.symbol} 获取1分钟K线失败: {e}")
        return None


def fetch_ticks(ib: IB, contract: Future) -> pd.DataFrame | None:
    """获取当天 tick 数据用于高精度 VWAP 计算。
    IB 每次最多返回 1000 个 tick，需要分页获取。
    """
    from datetime import timezone
    import pytz

    try:
        et = pytz.timezone("US/Eastern")
        now_et = datetime.now(et)

        # 期货交易日从 18:00 ET 开始
        if now_et.hour >= 18:
            session_start = now_et.replace(hour=18, minute=0, second=0, microsecond=0)
        else:
            session_start = (now_et - pd.Timedelta(days=1)).replace(hour=18, minute=0, second=0, microsecond=0)

        all_ticks = []
        start_dt = session_start.strftime("%Y%m%d %H:%M:%S")
        max_pages = 50  # 安全上限，避免无限循环

        for _ in range(max_pages):
            ticks = ib.reqHistoricalTicks(
                contract,
                startDateTime=start_dt,
                endDateTime="",
                numberOfTicks=1000,
                whatToShow="Trades",
                useRth=False,
            )
            if not ticks:
                break

            all_ticks.extend(ticks)

            # 用最后一个 tick 的时间作为下一页的起点（+1秒避免重复）
            last_time = ticks[-1].time
            start_dt = (last_time + pd.Timedelta(seconds=1)).strftime("%Y%m%d %H:%M:%S")

            # 如果返回不足 1000 个，说明已经到最新了
            if len(ticks) < 1000:
                break

        if not all_ticks:
            logger.warning(f"{contract.symbol}: 无 tick 数据")
            return None

        tick_df = pd.DataFrame([
            {"time": t.time, "price": t.price, "size": t.size}
            for t in all_ticks
        ])
        logger.info(f"{contract.symbol}: 获取 {len(tick_df)} 个 ticks (VWAP)")
        return tick_df

    except Exception as e:
        logger.error(f"{contract.symbol} 获取 tick 数据失败: {e}")
        return None


# 震荡检测：记录每个品种的信号状态变化时间
# key: symbol, value: [datetime, datetime, ...]
_state_changes: dict[str, list[datetime]] = {}

CHOP_WINDOW_MINUTES = 30  # 震荡检测窗口
CHOP_THRESHOLD = 3        # 窗口内变化次数阈值


def _record_state_change(symbol: str):
    """记录一次信号状态变化。"""
    now = datetime.now()
    if symbol not in _state_changes:
        _state_changes[symbol] = []
    _state_changes[symbol].append(now)
    # 清理窗口外的记录
    cutoff = now - pd.Timedelta(minutes=CHOP_WINDOW_MINUTES)
    _state_changes[symbol] = [t for t in _state_changes[symbol] if t > cutoff]


def _is_choppy(symbol: str) -> bool:
    """判断品种是否处于震荡市。"""
    now = datetime.now()
    if symbol not in _state_changes:
        return False
    cutoff = now - pd.Timedelta(minutes=CHOP_WINDOW_MINUTES)
    recent = [t for t in _state_changes[symbol] if t > cutoff]
    return len(recent) >= CHOP_THRESHOLD


def _chop_suffix(symbol: str) -> str:
    """如果震荡市，返回警告后缀。"""
    if _is_choppy(symbol):
        count = len(_state_changes.get(symbol, []))
        return f"\n\n⚠️ 目前震荡市,仅供参考 (近{CHOP_WINDOW_MINUTES}分钟变化{count}次)"
    return ""


def process_contract(ib: IB, contract: Future, symbol: str, last_alert: dict, vwap_buffer: float = 2):
    """处理单个合约：获取数据 → 计算指标 → 判断信号 → 推送。

    last_alert[symbol] = {
        "state": (ema, rsi, macd, vwap),  # 信号状态快照
        "result": SignalResult,             # 上次的结果
    }
    """
    df = fetch_bars(ib, contract)
    if df is None or len(df) < 30:
        logger.warning(f"{symbol}: 数据不足，跳过")
        return

    # 计算技术指标
    df = compute_all(df, EMA_FAST, EMA_SLOW, RSI_PERIOD, MACD_FAST, MACD_SLOW, MACD_SIGNAL)

    # --- VWAP 数据源切换 ---
    # 方案A: 1分钟K线 VWAP（当前使用）
    df_1min = fetch_vwap_bars(ib, contract)
    if df_1min is not None and len(df_1min) > 0:
        vwap_1min = calc_vwap(df_1min)
        if len(vwap_1min) > 0 and not pd.isna(vwap_1min.iloc[-1]):
            df.loc[df.index[-1], "vwap"] = vwap_1min.iloc[-1]

    # 方案B: Tick 级别 VWAP（精度更高，暂时注释）
    # tick_df = fetch_ticks(ib, contract)
    # if tick_df is not None and len(tick_df) > 0:
    #     tick_vwap_df = calc_vwap_from_ticks(tick_df)
    #     if len(tick_vwap_df) > 0:
    #         latest_tick_vwap = tick_vwap_df["vwap"].iloc[-1]
    #         if not pd.isna(latest_tick_vwap):
    #             df.loc[df.index[-1], "vwap"] = latest_tick_vwap
    #             logger.info(f"{symbol}: tick VWAP = {latest_tick_vwap:.2f}")

    # 上次的结果，用于预警判断
    prev_result = last_alert.get(symbol, {}).get("result")

    # 评估信号
    result = evaluate_signals(df, symbol, prev_result, vwap_buffer=vwap_buffer)
    if result is None:
        return

    logger.info(
        f"{symbol} | Price: {result.price:.2f} | "
        f"EMA上方: {result.ema_cross} | RSI: {result.rsi_val:.1f} | "
        f"MACD上方: {result.macd_cross} | VWAP上方: {result.vwap_above} | "
        f"信号数: {result.active_count}/4"
    )

    # 当前信号状态快照（包含质量等级）
    signal_state = (result.ema_cross, result.rsi_above_50, result.macd_cross, result.vwap_above)
    prev_data = last_alert.get(symbol, {})
    prev_state = prev_data.get("state")
    prev_quality = prev_data.get("quality")
    curr_quality = result.quality_label

    was_alerting = symbol in last_alert

    if result.should_alert:
        # VWAP 跌破警告：信号还在但 VWAP 刚从上方穿到下方
        if prev_result and prev_result.vwap_above and not result.vwap_above:
            vwap_diff = result.price - result.vwap_val
            vwap_pct = (vwap_diff / result.vwap_val) * 100 if result.vwap_val else 0
            msg = (f"⚠️🔻 {symbol} 价格跌破 VWAP！注意止盈/止损\n"
                   f"价格: {result.price:.2f} | VWAP: {result.vwap_val:.2f} ({vwap_diff:+.2f} / {vwap_pct:+.2f}%)\n"
                   f"当前信号: {result.active_count}/4 | ⏰ {result.timestamp}")
            msg += _chop_suffix(symbol)
            send_alert_sync(msg)
            logger.info(f"⚠️ {symbol} VWAP 跌破警告")

        if prev_state != signal_state:
            if not was_alerting:
                # 信号新出现，计数
                _record_state_change(symbol)
            # 信号状态变化，推送完整信号+图
            message = result.format_message() + _chop_suffix(symbol)
            try:
                chart_png = generate_chart(df, symbol, result)
            except Exception as e:
                logger.error(f"图表生成失败: {e}")
                chart_png = None
            send_alert_sync(message, chart_png)
            logger.info(f"🔔 {symbol} 信号已推送！({result.alert_level}, {curr_quality})")
        elif prev_quality and prev_quality != curr_quality:
            # 只有质量变化，发轻量提醒（附图）
            msg = f"📈 {symbol} 动能变化 {prev_quality}→{curr_quality} | 信号: {result.active_count}/4 ({result.alert_level})\n{result.format_quality()}\n💰 {result.price:.2f} | ⏰ {result.timestamp}"
            msg += _chop_suffix(symbol)
            try:
                chart_png = generate_chart(df, symbol, result)
            except Exception as e:
                logger.error(f"图表生成失败: {e}")
                chart_png = None
            send_alert_sync(msg, chart_png)
            logger.info(f"📈 {symbol} 质量变化: {prev_quality}→{curr_quality}")

        last_alert[symbol] = {"state": signal_state, "result": result, "quality": curr_quality}

    else:
        if symbol in last_alert:
            _record_state_change(symbol)
            chop = _chop_suffix(symbol)
            # EMA 跌破或 VWAP 跌破 → 详细确认消息
            if result.has_lost:
                send_alert_sync(result.format_lost() + chop)
                logger.info(f"🔻 {symbol} 信号消失确认已推送")
            else:
                # 其他原因不满足
                msg = f"📉 {symbol} 信号已消失 ({result.active_count}/4)\n"
                msg += f"EMA5{'>' if result.ema_cross else '<'}EMA10 | "
                msg += f"RSI: {result.rsi_val:.1f} | "
                msg += f"MACD{'>' if result.macd_cross else '<'}Signal | "
                msg += f"{'>' if result.vwap_above else '<'}VWAP\n"
                msg += f"💰 {result.price:.2f} | ⏰ {result.timestamp}"
                msg += chop
                send_alert_sync(msg)
                logger.info(f"📉 {symbol} 信号消失已通知")
            del last_alert[symbol]


def process_reference(ib: IB, contract: Future, symbol: str, last_alert: dict, vwap_buffer: float = 0.03):
    """处理 reference 模式合约（如 CL）：双向信号，2/4 即推，纯文字。"""
    df = fetch_bars(ib, contract)
    if df is None or len(df) < 30:
        logger.warning(f"{symbol}: 数据不足，跳过")
        return

    df = compute_all(df, EMA_FAST, EMA_SLOW, RSI_PERIOD, MACD_FAST, MACD_SLOW, MACD_SIGNAL)

    # 1分钟 VWAP 覆盖
    df_1min = fetch_vwap_bars(ib, contract)
    if df_1min is not None and len(df_1min) > 0:
        vwap_1min = calc_vwap(df_1min)
        if len(vwap_1min) > 0 and not pd.isna(vwap_1min.iloc[-1]):
            df.loc[df.index[-1], "vwap"] = vwap_1min.iloc[-1]

    result = evaluate_signals(df, symbol, None, vwap_buffer=vwap_buffer)
    if result is None:
        return

    # 判断多空方向
    long_count = result.active_count
    short_count = 4 - long_count

    # 2-2 平局时，以 EMA 和 VWAP 为优先判断方向
    push_long = False
    push_short = False
    if long_count >= 3:
        push_long = True
    elif short_count >= 3:
        push_short = True
    elif long_count == 2 and short_count == 2:
        # 平局：EMA 或 VWAP 有一个满足多头就推多头，否则推空头
        if result.ema_cross or result.vwap_above:
            push_long = True
        else:
            push_short = True

    logger.info(
        f"{symbol} | Price: {result.price:.2f} | "
        f"多: {long_count}/4 | 空: {short_count}/4 | "
        f"推送: {'多' if push_long else '空' if push_short else '无'}"
    )

    signal_state = (result.ema_cross, result.rsi_above_50, result.macd_cross, result.vwap_above)

    # --- 第1步：检测方向级变化 ---
    ref_key_long = f"{symbol}_long"
    ref_key_short = f"{symbol}_short"
    was_long = ref_key_long in last_alert
    was_short = ref_key_short in last_alert

    changed = False
    # 多头方向变化检测
    if push_long and not was_long:
        changed = True  # 多头新出现
    elif not push_long and was_long:
        changed = True  # 多头消失
    # 空头方向变化检测
    if push_short and not was_short:
        changed = True  # 空头新出现
    elif not push_short and was_short:
        changed = True  # 空头消失

    # --- 第2步：先记录变化（这样 _chop_suffix 能反映最新计数）---
    if changed:
        _record_state_change(symbol)

    # --- 第3步：发送消息 ---
    # 检查多头信号
    if push_long:
        result.direction = "long"
        state_long = ("long",) + signal_state
        prev_state = last_alert.get(ref_key_long, {}).get("state")
        if prev_state != state_long:
            send_alert_sync(result.format_reference() + _chop_suffix(symbol))
            logger.info(f"🛢️📈 {symbol} 多头信号已推送 ({long_count}/4)")
            last_alert[ref_key_long] = {"state": state_long, "result": result}
    else:
        if was_long:
            msg = f"🛢️📈 {symbol} 多头信号消失 ({long_count}/4)\n💰 {result.price:.2f} | ⏰ {result.timestamp}"
            msg += _chop_suffix(symbol)
            send_alert_sync(msg)
            logger.info(f"🛢️ {symbol} 多头信号消失")
            del last_alert[ref_key_long]

    # 检查空头信号
    if push_short:
        result.direction = "short"
        state_short = ("short",) + signal_state
        prev_state = last_alert.get(ref_key_short, {}).get("state")
        if prev_state != state_short:
            send_alert_sync(result.format_reference() + _chop_suffix(symbol))
            logger.info(f"🛢️📉 {symbol} 空头信号已推送 ({short_count}/4)")
            last_alert[ref_key_short] = {"state": state_short, "result": result}
    else:
        if was_short:
            msg = f"🛢️📉 {symbol} 空头信号消失 ({short_count}/4)\n💰 {result.price:.2f} | ⏰ {result.timestamp}"
            msg += _chop_suffix(symbol)
            send_alert_sync(msg)
            logger.info(f"🛢️ {symbol} 空头信号消失")
            del last_alert[ref_key_short]


def resolve_contracts(ib: IB, contracts_cfg: list) -> list[tuple[Future, str]]:
    """解析合约，按到期日排序取最近的活跃合约。"""
    resolved = []
    today = datetime.now().strftime("%Y%m%d")
    for cfg in contracts_cfg:
        contract = make_contract(cfg)
        details = ib.reqContractDetails(contract)
        if not details:
            logger.error(f"无法解析合约: {cfg['symbol']}")
            continue
        # 按到期日排序，取还没过期的最近合约
        details.sort(key=lambda d: d.contract.lastTradeDateOrContractMonth)
        resolved_contract = None
        for d in details:
            expiry = d.contract.lastTradeDateOrContractMonth
            if expiry >= today:
                resolved_contract = d.contract
                break
        if resolved_contract is None:
            resolved_contract = details[0].contract
        logger.info(
            f"合约解析成功: {cfg['symbol']} → "
            f"{resolved_contract.localSymbol} (到期: {resolved_contract.lastTradeDateOrContractMonth})"
        )
        resolved.append((resolved_contract, cfg["symbol"], cfg.get("vwap_buffer", 2), cfg.get("mode", "trade")))
    return resolved


def parse_args():
    parser = argparse.ArgumentParser(description="Rosette 期货信号监控")
    parser.add_argument("--es", type=str, help="ES 合约月份，如 202603")
    parser.add_argument("--gc", type=str, help="GC 合约月份，如 202604")
    parser.add_argument("--cl", type=str, help="CL 合约月份，如 202604")
    return parser.parse_args()


def build_contracts(args) -> list[dict]:
    """根据命令行参数覆盖 config 中的合约配置。
    reference 模式的合约（如 CL）默认不启用，需要用 --cl 参数才加入。
    """
    contracts = []
    for cfg in CONTRACTS:
        cfg = cfg.copy()
        if cfg["symbol"] == "ES" and args.es:
            cfg["expiry"] = args.es
        elif cfg["symbol"] == "GC" and args.gc:
            cfg["expiry"] = args.gc
        elif cfg["symbol"] == "CL":
            if not args.cl:
                continue  # 没指定 --cl 就跳过
            cfg["expiry"] = args.cl
        contracts.append(cfg)
    return contracts


def main():
    args = parse_args()
    contracts = build_contracts(args)

    # 先显示配置，让用户确认（在 patchAsyncio 之前，避免 stdin 被影响）
    print("\n📋 即将监控以下合约：")
    for cfg in contracts:
        mode_label = "交易信号" if cfg.get("mode", "trade") == "trade" else "参考信号"
        print(f"   {cfg['symbol']} (到期: {cfg['expiry']}, VWAP缓冲: {cfg.get('vwap_buffer', 2)}, {mode_label})")
    print()
    confirm = input("确认无误请按 Enter 开始监控，输入 q 退出: ").strip()
    if confirm.lower() == "q":
        print("已退出")
        sys.exit(0)

    # 确认后再 patch event loop 并连接
    util.patchAsyncio()

    logger.info("=" * 50)
    logger.info("Rosette 信号监控系统启动")
    logger.info("=" * 50)

    ib = connect_ib()

    # 解析合约
    resolved = resolve_contracts(ib, contracts)
    if not resolved:
        logger.error("没有有效合约，退出")
        ib.disconnect()
        sys.exit(1)

    logger.info(f"K线周期: {BAR_SIZE}")
    logger.info("-" * 50)
    print("\n✅ 合约解析结果：")
    for contract, symbol, vbuf, mode in resolved:
        mode_label = "交易信号" if mode == "trade" else "参考信号"
        print(f"   {symbol} → {contract.localSymbol} (到期: {contract.lastTradeDateOrContractMonth}, VWAP缓冲: {vbuf}, {mode_label})")

    # 发送启动通知
    symbols = ", ".join(s for _, s, _, _ in resolved)
    send_alert_sync(f"🟢 Rosette 监控已启动\n品种: {symbols}\n周期: {BAR_SIZE}")

    # 记录上次提醒状态，避免同一个信号重复推送
    # key: (symbol, alert_level), value: 上次推送时的K线时间
    last_alert = {}

    # 主循环：每30秒检查一次
    try:
        while True:
            now = datetime.now()
            logger.info(f"--- 检查信号 {now.strftime('%H:%M:%S')} ---")

            for contract, symbol, vbuf, mode in resolved:
                if mode == "reference":
                    process_reference(ib, contract, symbol, last_alert, vwap_buffer=vbuf)
                else:
                    process_contract(ib, contract, symbol, last_alert, vwap_buffer=vbuf)

            logger.info("下次检查: 30秒后")
            ib.sleep(30)

    except KeyboardInterrupt:
        logger.info("用户中断，正在退出...")
        send_alert_sync("🔴 Rosette 监控已停止")
    finally:
        ib.disconnect()
        logger.info("IB 已断开连接")


if __name__ == "__main__":
    main()
