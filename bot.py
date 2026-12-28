import os
import time
import requests
from datetime import datetime, timezone

# Configuration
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

    candles = sorted(data["result"], key=lambda x: x["time"])
    return [c for c in candles if int(c["time"]) < end]


def calculate_ema(values, period):
    if len(values) < period:
        raise ValueError("Not enough candles for EMA")

    ema = sum(values[:period]) / period
    multiplier = 2 / (period + 1)

    for price in values[period:]:
        ema = (price - ema) * multiplier + ema

    return ema


def get_state():
    url = f"{API}/repos/{REPOSITORY}/contents/{STATE_FILE}"
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}"}

    response = requests.get(url, headers=headers, timeout=20)

    if response.status_code == 404:
        return None, None

    response.raise_for_status()
    data = response.json()

    import base64
    content = base64.b64decode(data["content"]).decode()
    return content.strip(), data["sha"]


def save_state(timestamp, sha):
    import base64

    url = f"{API}/repos/{REPOSITORY}/contents/{STATE_FILE}"
    headers = {"Authorization": f"Bearer {GITHUB_TOKEN}"}

    content = str(timestamp)
    encoded = base64.b64encode(content.encode()).decode()

    payload = {
        "message": "Update last EMA alert candle",
        "content": encoded
    }

    if sha:
        payload["sha"] = sha

    response = requests.put(
        url, headers=headers, json=payload, timeout=20
    )
    response.raise_for_status()


def send_alert(message):
    response = requests.post(
        f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
        json={"chat_id": CHAT_ID, "text": message},
        timeout=20
    )
    response.raise_for_status()


def main():
    candles = get_candles()

    if len(candles) < 202:
        raise RuntimeError("Not enough historical candles")

    closes = [float(c["close"]) for c in candles]

    # Calculate EMA values for each candle
    def ema_series(prices, period):
        multiplier = 2 / (period + 1)
        ema = sum(prices[:period]) / period
        result = [None] * (period - 1) + [ema]

        for price in prices[period:]:
            ema = (price - ema) * multiplier + ema
            result.append(ema)

        return result

    ema20 = ema_series(closes, 20)
    ema200 = ema_series(closes, 200)

    previous = -2
    current = -1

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

    candle_time = int(candles[-1]["time"])
    previous_state, sha = get_state()

    if previous_state == str(candle_time):
        print("This candle has already been alerted.")
        return

    direction = "BUY" if bullish else "SELL"
    emoji = "🟢" if bullish else "🔴"

    message = (
        f"{emoji} BTC EMA CROSSOVER ALERT\n\n"
        f"Signal: {direction}\n"
        f"Timeframe: 15 Minutes\n"
        f"EMA 20: {ema20[current]:.2f}\n"
        f"EMA 200: {ema200[current]:.2f}\n"
        f"Close: {closes[-1]:.2f}\n"
        f"Candle: {datetime.fromtimestamp(candle_time, timezone.utc)} UTC\n\n"
        "Manual trading only. Confirm before acting."
    )

    # Save the candle before sending to avoid duplicate alerts.
    save_state(candle_time, sha)
    send_alert(message)

    print(message)


if __name__ == "__main__":
    main()
