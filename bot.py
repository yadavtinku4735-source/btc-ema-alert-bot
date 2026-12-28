import os
import time
import base64
import requests
from datetime import datetime, timezone

# =====================================
# CONFIGURATION
# =====================================

DELTA_URL = "https://api.india.delta.exchange"
SYMBOL = "BTCUSD"
RESOLUTION = "15m"
INTERVAL = 900

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GITHUB_TOKEN = os.environ["GITHUB_TOKEN"]
REPOSITORY = os.environ["GITHUB_REPOSITORY"]

API = "https://api.github.com"
STATE_FILE = "last_alert.json"

# =====================================
# TELEGRAM NOTIFICATION
# =====================================

def send_alert(message):

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    response = requests.post(
        url,
        json={
            "chat_id": CHAT_ID,
            "text": message
        },
        timeout=20
    )

    response.raise_for_status()

    result = response.json()

    if not result.get("ok"):
        raise RuntimeError(f"Telegram error: {result}")

    print("Telegram notification sent successfully!")


# =====================================
# GET BTC CANDLES
# =====================================

def get_candles():

    now = int(time.time())
    end = (now // INTERVAL) * INTERVAL
    start = end - (400 * INTERVAL)

    response = requests.get(
        f"{DELTA_URL}/v2/history/candles",
        params={
            "symbol": SYMBOL,
            "resolution": RESOLUTION,
            "start": start,
            "end": end
        },
        timeout=20
    )

    response.raise_for_status()

    data = response.json()

    if not data.get("success"):
        raise RuntimeError(f"Delta API error: {data}")

    candles = sorted(
        data["result"],
        key=lambda x: x["time"]
    )

    # Only completed candles
    return [
        candle for candle in candles
        if int(candle["time"]) < end
    ]


# =====================================
# EMA CALCULATION
# =====================================

def ema_series(prices, period):

    if len(prices) < period:
        raise ValueError("Not enough candles for EMA")

    multiplier = 2 / (period + 1)

    ema = sum(prices[:period]) / period

    result = [None] * (period - 1) + [ema]

    for price in prices[period:]:

        ema = (price - ema) * multiplier + ema

        result.append(ema)

    return result


# =====================================
# GITHUB STATE MANAGEMENT
# =====================================

def get_state():

    url = f"{API}/repos/{REPOSITORY}/contents/{STATE_FILE}"

    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json"
    }

    response = requests.get(
        url,
        headers=headers,
        timeout=20
    )

    if response.status_code == 404:
        return None, None

    response.raise_for_status()

    data = response.json()

    content = base64.b64decode(
        data["content"]
    ).decode()

    return content.strip(), data["sha"]


def save_state(timestamp, sha):

    url = f"{API}/repos/{REPOSITORY}/contents/{STATE_FILE}"

    headers = {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json"
    }

    content = str(timestamp)

    encoded = base64.b64encode(
        content.encode()
    ).decode()

    payload = {
        "message": "Update last EMA alert candle",
        "content": encoded
    }

    if sha:
        payload["sha"] = sha

    response = requests.put(
        url,
        headers=headers,
        json=payload,
        timeout=20
    )

    response.raise_for_status()

    print("Alert state saved successfully!")


# =====================================
# MAIN BOT
# =====================================

def main():

    print("BTC EMA Bot Started")

    print("Fetching BTC candles...")

    candles = get_candles()

    if len(candles) < 202:
        raise RuntimeError(
            "Not enough historical candles"
        )

    closes = [
        float(candle["close"])
        for candle in candles
    ]

    ema20 = ema_series(closes, 20)
    ema200 = ema_series(closes, 200)

    previous = -2
    current = -1

    print(f"BTC Close: {closes[current]}")
    print(f"EMA 20: {ema20[current]:.2f}")
    print(f"EMA 200: {ema200[current]:.2f}")

    # =================================
    # CROSSOVER DETECTION
    # =================================

    bullish = (
        ema20[previous] <= ema200[previous]
        and ema20[current] > ema200[current]
    )

    bearish = (
        ema20[previous] >= ema200[previous]
        and ema20[current] < ema200[current]
    )

    if not bullish and not bearish:

        print("No new EMA crossover.")

        return

    # =================================
    # DUPLICATE ALERT PROTECTION
    # =================================

    candle_time = int(candles[-1]["time"])

    previous_state, sha = get_state()

    if previous_state == str(candle_time):

        print("This candle has already been alerted.")

        return

    # =================================
    # PREPARE ALERT
    # =================================

    direction = "BUY" if bullish else "SELL"

    emoji = "🟢" if bullish else "🔴"

    candle_datetime = datetime.fromtimestamp(
        candle_time,
        timezone.utc
    )

    message = (
        f"{emoji} BTC EMA CROSSOVER ALERT\n\n"
        f"Pair: {SYMBOL}\n"
        f"Signal: {direction}\n"
        f"Timeframe: 15 Minutes\n\n"
        f"EMA 20: {ema20[current]:.2f}\n"
        f"EMA 200: {ema200[current]:.2f}\n"
        f"Close: {closes[current]:.2f}\n\n"
        f"Candle: {candle_datetime} UTC\n\n"
        "Manual trading only. Confirm before acting."
    )

    # =================================
    # SEND TELEGRAM FIRST
    # =================================

    print("Crossover detected!")

    send_alert(message)

    # Save only after successful Telegram delivery
    save_state(candle_time, sha)

    print("BOT EXECUTION COMPLETED")


# =====================================
# RUN BOT
# =====================================

if __name__ == "__main__":
    try:
        print("Testing Telegram connection...")

        send_alert(
            "TEST SUCCESSFUL! Your BTC EMA Bot is connected to Telegram."
        )

        print("Telegram test completed.")

    except Exception as error:
        print(f"TELEGRAM TEST FAILED: {error}")
        raise
