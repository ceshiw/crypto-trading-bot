#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
EMA12/26 金叉 + 价格 > EMA50 过滤器
只做多 | BTC | 5x | TP20% / SL5%
"""

import requests
import hmac
import hashlib
import time
from datetime import datetime
from config import API_KEY, API_SECRET, SYMBOL, LEVERAGE, TAKE_PROFIT_PCT, STOP_LOSS_PCT, INTERVAL, API_BASE, FEE_RATE

EMA50_PERIOD = 50

in_position = False
entry_price = 0
position_qty = 0

def sign_request(params, secret):
    sorted_params = sorted(params.items())
    query = "&".join([f"{k}={v}" for k, v in sorted_params])
    signature = hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()
    return query, signature

def set_leverage():
    try:
        ts = int(time.time() * 1000)
        params = {"symbol": SYMBOL, "leverage": LEVERAGE, "timestamp": ts, "recvWindow": 5000}
        query, sig = sign_request(params, API_SECRET)
        url = f"{API_BASE}/fapi/v1/leverage?{query}&signature={sig}"
        headers = {"X-MBX-APIKEY": API_KEY}
        resp = requests.post(url, headers=headers, timeout=10)
        print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 杠杆设置完成: {LEVERAGE}x")
        return True
    except Exception as e:
        print(f"杠杆设置失败: {e}")
        return False

def get_indicators(symbol, interval):
    try:
        url = f"{API_BASE}/fapi/v1/klines"
        params = {"symbol": symbol, "interval": interval, "limit": EMA50_PERIOD + 12}
        resp = requests.get(url, params=params, timeout=10)
        data = resp.json()
        closes = [float(c[4]) for c in data]
        if len(closes) < EMA50_PERIOD:
            return None, None, None, None
        def ema(values, n):
            k = 2 / (n + 1)
            ema_val = values[0]
            for val in values[1:]:
                ema_val = val * k + ema_val * (1 - k)
            return ema_val
        price = closes[-1]
        ema12 = ema(closes[-40:], 12)
        ema26 = ema(closes[-40:], 26)
        ema50 = ema(closes[-EMA50_PERIOD:], EMA50_PERIOD)
        return price, ema12, ema26, ema50
    except Exception as e:
        print(f"获取指标失败: {e}")
        return None, None, None, None

def has_position(symbol):
    try:
        ts = int(time.time() * 1000)
        params = {"timestamp": ts}
        query, sig = sign_request(params, API_SECRET)
        url = f"{API_BASE}/fapi/v2/account?{query}&signature={sig}"
        headers = {"X-MBX-APIKEY": API_KEY}
        resp = requests.get(url, headers=headers, timeout=10)
        data = resp.json()
        for pos in data.get("positions", []):
            if pos["symbol"] == symbol and abs(float(pos["positionAmt"])) > 0.0001:
                return True
        return False
    except Exception as e:
        print(f"持仓检查失败: {e}")
        return False

def open_long(price):
    global in_position, entry_price, position_qty
    try:
        ts = int(time.time() * 1000)
        params = {"timestamp": ts}
        query, sig = sign_request(params, API_SECRET)
        url = f"{API_BASE}/fapi/v2/account?{query}&signature={sig}"
        headers = {"X-MBX-APIKEY": API_KEY}
        resp = requests.get(url, headers=headers, timeout=10)
        balance = float(resp.json()["totalWalletBalance"])
        usdt_amount = balance * 0.9
        quantity = (usdt_amount * LEVERAGE) / price
        params = {
            "symbol": SYMBOL,
            "side": "BUY",
            "type": "MARKET",
            "quantity": round(quantity, 3),
            "timestamp": int(time.time() * 1000),
            "recvWindow": 5000
        }
        query, sig = sign_request(params, API_SECRET)
        url = f"{API_BASE}/fapi/v1/order?{query}&signature={sig}"
        resp = requests.post(url, headers=headers, timeout=10)
        if resp.status_code == 200:
            in_position = True
            entry_price = price
            position_qty = round(quantity, 3)
            print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 开仓成功 @ {price}")
            set_stop_loss_take_profit()
            return True
        return False
    except Exception as e:
        print(f"开仓失败: {e}")
        return False

def set_stop_loss_take_profit():
    global entry_price, position_qty
    try:
        stop_price = entry_price * (1 - STOP_LOSS_PCT / 100)
        take_price = entry_price * (1 + TAKE_PROFIT_PCT / 100)
        ts = int(time.time() * 1000)
        headers = {"X-MBX-APIKEY": API_KEY}
        sl_params = {
            "symbol": SYMBOL,
            "side": "SELL",
            "type": "STOP_MARKET",
            "stopPrice": round(stop_price, 1),
            "quantity": position_qty,
            "timestamp": ts,
            "recvWindow": 5000,
            "reduceOnly": "true"
        }
        query, sig = sign_request(sl_params, API_SECRET)
        requests.post(f"{API_BASE}/fapi/v1/order?{query}&signature={sig}", headers=headers, timeout=10)
        tp_params = {
            "symbol": SYMBOL,
            "side": "SELL",
            "type": "TAKE_PROFIT_MARKET",
            "stopPrice": round(take_price, 1),
            "quantity": position_qty,
            "timestamp": ts + 1,
            "recvWindow": 5000,
            "reduceOnly": "true"
        }
        query, sig = sign_request(tp_params, API_SECRET)
        requests.post(f"{API_BASE}/fapi/v1/order?{query}&signature={sig}", headers=headers, timeout=10)
        print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] 止盈止损设置完成")
    except Exception as e:
        print(f"设置止盈止损失败: {e}")

def sync_position_state():
    """启动时从交易所同步真实持仓状态，防止 in_position 与实际不符"""
    global in_position, entry_price, position_qty
    try:
        ts = int(time.time() * 1000)
        params = {"timestamp": ts}
        query, sig = sign_request(params, API_SECRET)
        url = f"{API_BASE}/fapi/v2/account?{query}&signature={sig}"
        headers = {"X-MBX-APIKEY": API_KEY}
        resp = requests.get(url, headers=headers, timeout=10)
        data = resp.json()
        for pos in data.get("positions", []):
            if pos["symbol"] == SYMBOL and abs(float(pos["positionAmt"])) > 0.0001:
                in_position = True
                entry_price = float(pos.get("entryPrice", 0))
                position_qty = abs(float(pos["positionAmt"]))
                print(f"[同步] 检测到持仓: 数量={position_qty}, 入场价={entry_price}")
                return
        in_position = False
        print("[同步] 无持仓，状态已重置")
    except Exception as e:
        print(f"[同步] 持仓同步失败: {e}")

def main():
    global in_position
    print("=" * 50)
    print("EMA12/26 + EMA50 过滤器策略")
    print(f"交易对: {SYMBOL} | 杠杆: {LEVERAGE}x")
    print(f"止盈: +{TAKE_PROFIT_PCT}% | 止损: -{STOP_LOSS_PCT}%")
    print(f"过滤条件: 价格 > EMA{EMA50_PERIOD}")
    print("=" * 50)
    sync_position_state()
    set_leverage()
    last_ema12 = None
    last_ema26 = None

    while True:
        try:
            price, ema12, ema26, ema50 = get_indicators(SYMBOL, INTERVAL)
            if None in [price, ema12, ema26, ema50]:
                time.sleep(60)
                continue
            has_pos = has_position(SYMBOL)

            # 获取余额和盈亏
            pnl_display = ""
            try:
                ts = int(time.time() * 1000)
                q, sig = sign_request({"timestamp": ts}, API_SECRET)
                r = requests.get(f"{API_BASE}/fapi/v2/account?{q}&signature={sig}", headers={"X-MBX-APIKEY": API_KEY}, timeout=10)
                acct = r.json()
                balance = float(acct.get("totalWalletBalance", 0))
                for pos in acct.get("positions", []):
                    if pos["symbol"] == SYMBOL and abs(float(pos.get("positionAmt", 0))) > 0.0001:
                        unreal = float(pos.get("unRealizedProfit", 0))
                        pnl_display = f" | 浮动盈亏: {unreal:+.2f} USDT | 余额: {balance:.2f} USDT"
                        break
            except:
                pass

            print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] price={price:.0f} | EMA12={ema12:.0f} | EMA26={ema26:.0f} | EMA50={ema50:.0f}{pnl_display}")

            if not has_pos and not in_position:
                if ema12 > ema26 and price > ema50:
                    if last_ema12 is not None and last_ema12 <= last_ema26:
                        print(f"✅ 金叉 + 价格({price:.0f}) > EMA50({ema50:.0f}) → 开仓")
                        open_long(price)
                    last_ema12, last_ema26 = ema12, ema26
            elif has_pos or in_position:
                print("📊 持仓中")
            time.sleep(60)
        except Exception as e:
            print(f"主循环出错: {e}")
            time.sleep(60)

if __name__ == "__main__":
    main()