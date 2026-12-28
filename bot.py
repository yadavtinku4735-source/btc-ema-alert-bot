import os
import time
import base64
import requests
from datetime import datetime, timezone

# ==========================================
# CONFIGURATION
# ==========================================

DELTA_URL = "https://api.india.delta.exchange"
SYMBOL = "BTCUSD"

TIMEFRAME = "15m"
INTERVAL = 900

FAST_EMA = 20
SLOW_EMA = 200

CANDLE_LIMIT = 400

BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]
GITHUB_TOKEN = os.environ["GITHUB_TOKEN"]
REPOSITORY = os.environ["GITHUB_REPOSITORY"]

GITHUB_API = "https://api.github.com"
STATE_FILE = "last_alert.json"

session = requests.Session()


# ==========================================
# TELEGRAM ALERT
# ==========================================

def send_alert(message):

    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"

    response = session.post(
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
        raise RuntimeError(
            f"Telegram rejected message: {result}"
        )

    print("Telegram notification sent successfully!")


# ==========================================
# FETCH BTC CANDLES
# ==========================================

def get_candles():

    now = int(time.time())

    # Exclude the currently forming candle
    end = (now // INTERVAL) * INTERVAL

    start = end - (CANDLE_LIMIT * INTERVAL)

    url = f"{DELTA_URL}/v2/history/candles"

    response = session.get(
        url,
        params={
            "symbol": SYMBOL,
            "resolution": TIMEFRAME,
            "start": start,
            "end": end
        },
        timeout=30
    )

    response.raise_for_status()

    data = response.json()

    if not data.get("success"):
        raise RuntimeError(
            f"Delta Exchange API error: {data}"
        )

    candles = data.get("result", [])

    if not candles:
        raise RuntimeError("No candles received from Delta Exchange")

    candles = sorted(
        candles,
        key=lambda candle: int(candle["time"])
    )

    # Keep completed candles only
    candles = [
        candle for candle in candles
        if int(candle["time"]) < end
    ]

    print(f"Completed candles received: {len(candles)}")

    return candles


# ==========================================
# EMA CALCULATION
# ==========================================

def calculate_ema(prices, period):

    if len(prices) < period:
        raise ValueError(
            f"Not enough candles for EMA {period}"
        )

    multiplier = 2 / (period + 1)

    ema = sum(prices[:period]) / period

    values = [None] * (period - 1)

    values.append(ema)

    for price in prices[period:]:

        ema = (
            (price - ema) * multiplier
            + ema
        )

        values.append(ema)

    return values


# ==========================================
# GITHUB STATE MANAGEMENT
# ==========================================

def github_headers():

    return {
        "Authorization": f"Bearer {GITHUB_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28"
    }


def get_state():

    url = (
        f"{GITHUB_API}/repos/{REPOSITORY}"
        f"/contents/{STATE_FILE}"
    )

    response = session.get(
        url,
        headers=github_headers(),
        timeout=20
    )

    if response.status_code == 404:
        print("No previous alert state found.")
        return None, None

    response.raise_for_status()

    data = response.json()

    content = base64.b64decode(
        data["content"]
    ).decode().strip()

    return content, data["sha"]


def save_state(timestamp, sha):

    url = (
        f"{GITHUB_API}/repos/{REPOSITORY}"
        f"/contents/{STATE_FILE}"
    )

    encoded = base64.b64encode(
        str(timestamp).encode()
    ).decode()

    payload = {
        "message": "Update BTC EMA alert state",
        "content": encoded
    }

    if sha:
        payload["sha"] = sha

    response = session.put(
        url,
        headers=github_headers(),
        json=payload,
        timeout=30
    )

    response.raise_for_status()

    print("Alert state saved successfully.")


# ==========================================
# CROSSOVER DETECTION
# ==========================================

def detect_crossover(ema_fast, ema_slow):

    previous = -2
    current = -1

    bullish = (
        ema_fast[previous] <= ema_slow[previous]
        and ema_fast[current] > ema_slow[current]
    )

    bearish = (
        ema_fast[previous] >= ema_slow[previous]
        and ema_fast[current] < ema_slow[current]
    )

    if bullish:
        return "BUY"

    if bearish:
        return "SELL"

    return None


# ==========================================
# MAIN BOT
# ==========================================

def main():

    print("=" * 40)
    print("BTC EMA CROSSOVER BOT STARTED")
    print("=" * 40)

    print(f"Pair: {SYMBOL}")
    print(f"Timeframe: {TIMEFRAME}")
    print(f"Fast EMA: {FAST_EMA}")
    print(f"Slow EMA: {SLOW_EMA}")

    # Fetch market data
    candles = get_candles()

    if len(candles) < SLOW_EMA + 2:
        raise RuntimeError(
            "Insufficient historical candles for EMA calculation"
        )

    closes = [
        float(candle["close"])
        for candle in candles
    ]

    # Calculate EMAs
    ema_fast = calculate_ema(closes, FAST_EMA)
    ema_slow = calculate_ema(closes, SLOW_EMA)

    current = -1

    print("-" * 40)
    print(f"BTC Close: {closes[current]:.2f}")
    print(f"EMA {FAST_EMA}: {ema_fast[current]:.2f}")
    print(f"EMA {SLOW_EMA}: {ema_slow[current]:.2f}")
    print("-" * 40)

    # Detect crossover
    signal = detect_crossover(
        ema_fast,
        ema_slow
    )

    if signal is None:

        print("No new EMA crossover.")
        print("Bot execution completed.")

        return

    print(f"EMA CROSSOVER DETECTED: {signal}")

    # Get completed candle timestamp
    candle_time = int(candles[-1]["time"])

    # Check previous alert
    previous_state, sha = get_state()

    if previous_state == str(candle_time):

        print("Duplicate alert prevented.")
        return

    # Prepare Telegram message
    emoji = "🟢" if signal == "BUY" else "🔴"

    candle_datetime = datetime.fromtimestamp(
        candle_time,
        timezone.utc
    )

    message = (
        f"{emoji} BTC EMA CROSSOVER ALERT\n\n"
        f"Pair: {SYMBOL}\n"
        f"Signal: {signal}\n"
        f"Timeframe: {TIMEFRAME}\n\n"
        f"EMA {FAST_EMA}: {ema_fast[current]:.2f}\n"
        f"EMA {SLOW_EMA}: {ema_slow[current]:.2f}\n"
        f"BTC Close: {closes[current]:.2f}\n\n"
        f"Candle Time: {candle_datetime} UTC\n\n"
        "Manual trading only. Confirm before acting."
    )

    # Send notification first
    send_alert(message)

    # Save state only after successful delivery
    save_state(candle_time, sha)

    print("=" * 40)
    print("BTC EMA BOT EXECUTION SUCCESSFUL")
    print("=" * 40)


# ==========================================
# EXECUTION
# ==========================================

if __name__ == "__main__":

    try:
        main()

    except Exception as error:

        print(f"BOT ERROR: {error}")

        raise

    finally:
        session.close()
