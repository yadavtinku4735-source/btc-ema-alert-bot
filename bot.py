
import os
import time
import base64
import json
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

CANDLE_LIMIT = 1000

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
        raise RuntimeError(f"Telegram error: {result}")

    print("Telegram notification sent successfully!")


# ==========================================
# FETCH BTC CANDLES
# ==========================================

def get_candles():

    now = int(time.time())

    # Exclude currently forming candle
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
        raise RuntimeError(f"Delta API error: {data}")

    candles = data.get("result", [])

    candles = sorted(
        candles,
        key=lambda x: int(x["time"])
    )

    # Completed candles only
    candles = [
        c for c in candles
        if int(c["time"]) < end
    ]

    # Remove duplicate timestamps
    unique = {}

    for candle in candles:
        unique[int(candle["time"])] = candle

    candles = list(unique.values())

    print(f"Completed candles received: {len(candles)}")

    if not candles:
        raise RuntimeError("No completed candles received")

    return candles


# ==========================================
# EMA CALCULATION
# ==========================================

def calculate_ema(prices, period):

    if len(prices) < period:
        raise ValueError(f"Insufficient data for EMA {period}")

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
        print("No previous state found.")
        return None, None

    response.raise_for_status()

    data = response.json()

    content = base64.b64decode(
        data["content"]
    ).decode().strip()

    state = json.loads(content)

    return state.get("last_processed_candle"), data["sha"]


def save_state(timestamp, sha):

    url = (
        f"{GITHUB_API}/repos/{REPOSITORY}"
        f"/contents/{STATE_FILE}"
    )

    state = {
        "last_processed_candle": timestamp
    }

    encoded = base64.b64encode(
        json.dumps(state).encode()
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

    new_sha = response.json()["content"]["sha"]

    print(f"State saved: {timestamp}")

    return new_sha


# ==========================================
# CROSSOVER DETECTION
# ==========================================

def detect_crossover(ema_fast, ema_slow, index):

    previous = index - 1
    current = index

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
# ALERT MESSAGE
# ==========================================

def create_message(signal, candle, close, fast, slow):

    emoji = "🟢" if signal == "BUY" else "🔴"

    candle_time = datetime.fromtimestamp(
        int(candle["time"]),
        timezone.utc
    )

    return (
        f"{emoji} BTC EMA CROSSOVER ALERT\n\n"
        f"Pair: {SYMBOL}\n"
        f"Signal: {signal}\n"
        f"Timeframe: {TIMEFRAME}\n\n"
        f"EMA {FAST_EMA}: {fast:.2f}\n"
        f"EMA {SLOW_EMA}: {slow:.2f}\n"
        f"BTC Close: {close:.2f}\n\n"
        f"Candle Time: {candle_time} UTC\n\n"
        "Manual trading only. Confirm before acting."
    )


# ==========================================
# MAIN BOT
# ==========================================

def main():

    print("=" * 45)
    print("BTC EMA CROSSOVER BOT STARTED")
    print("=" * 45)

    print(f"Pair: {SYMBOL}")
    print(f"Timeframe: {TIMEFRAME}")
    print(f"Fast EMA: {FAST_EMA}")
    print(f"Slow EMA: {SLOW_EMA}")

    # Fetch market data
    candles = get_candles()

    if len(candles) < SLOW_EMA + 2:
        raise RuntimeError("Insufficient historical candles")

    closes = [
        float(c["close"])
        for c in candles
    ]

    # Calculate EMAs
    ema_fast = calculate_ema(closes, FAST_EMA)
    ema_slow = calculate_ema(closes, SLOW_EMA)

    latest = len(candles) - 1

    print("-" * 45)
    print(f"BTC Close: {closes[latest]:.2f}")
    print(f"EMA {FAST_EMA}: {ema_fast[latest]:.2f}")
    print(f"EMA {SLOW_EMA}: {ema_slow[latest]:.2f}")
    print("-" * 45)

    # Retrieve previous processed candle
    last_processed, sha = get_state()

    # First execution: inspect only the latest candle
    if last_processed is None:

        start_index = latest

    else:

        start_index = next(
            (
                i for i, candle in enumerate(candles)
                if int(candle["time"]) > int(last_processed)
            ),
            len(candles)
        )

        start_index = max(1, start_index)

    if start_index > latest:

        print("No new candles to process.")
        print("Bot execution completed.")
        return

    alerts_sent = 0

    # Check every newly completed candle
    for i in range(start_index, len(candles)):

        signal = detect_crossover(
            ema_fast,
            ema_slow,
            i
        )

        candle_time = int(candles[i]["time"])

        if signal:

            print(f"NEW EMA CROSSOVER: {signal}")

            message = create_message(
                signal,
                candles[i],
                closes[i],
                ema_fast[i],
                ema_slow[i]
            )

            # Send notification
            send_alert(message)

            alerts_sent += 1

        # Save progress after processing each candle
        sha = save_state(candle_time, sha)

    if alerts_sent == 0:
        print("No new EMA crossover.")

    print(f"Alerts sent: {alerts_sent}")

    print("=" * 45)
    print("BTC EMA BOT EXECUTION SUCCESSFUL")
    print("=" * 45)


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
