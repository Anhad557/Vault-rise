import os

# Bot Configuration
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

# Cryptocurrency Addresses
BEP20_ADDR = os.getenv("BEP20_ADDR", "0x...")
TRC20_ADDR = os.getenv("TRC20_ADDR", "T...")
BINANCE_ID = os.getenv("BINANCE_ID", "0")

# Game Economics
COINS_PER_USD = 1000  # 1000 coins = $1
MIN_WITHDRAW_COINS = 10000
WITHDRAW_FEE_COINS = 2000

# Tier Configuration
TIERS = {
    "free": {
        "price": 0,
        "lockers": 1,
        "mult": 15,
        "spin_min": 400,
        "spin_max": 1000,
        "flip_edge": 50
    },
    "silver": {
        "price": 8000,
        "lockers": 1,
        "mult": 22,
        "spin_min": 800,
        "spin_max": 1800,
        "flip_edge": 51
    },
    "gold": {
        "price": 18000,
        "lockers": 2,
        "mult": 33,
        "spin_min": 1600,
        "spin_max": 3200,
        "flip_edge": 53
    },
    "diamond": {
        "price": 28000,
        "lockers": 3,
        "mult": 44,
        "spin_min": 2400,
        "spin_max": 4800,
        "flip_edge": 55
    }
}

# Coin packages for purchase
COIN_PACKAGES = {
    "4": {"coins": 5000, "usd": 4},
    "7": {"coins": 10000, "usd": 7},
    "15": {"coins": 25000, "usd": 15},
    "28": {"coins": 50000, "usd": 28}
}

# Flask Configuration
FLASK_HOST = "0.0.0.0"
FLASK_PORT = 5000
