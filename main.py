# main.py - Vault Rise final polished single-file
import os
import logging
import random
import threading
import time
import sqlite3
from datetime import datetime, timedelta, date
from flask import Flask, jsonify
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler, filters,
    CallbackQueryHandler, ConversationHandler, ContextTypes
)

from keep_alive import keep_alive
keep_alive()
# ---------------- CONFIG ----------------
BOT_TOKEN = os.getenv("BOT_TOKEN") or "7702731869:AAEnc0oWMC253e_P37-He-_R7ezYdiUJ3uQ"
ADMIN_ID = int(os.getenv("ADMIN_ID") or 7723659390)

BEP20_ADDR = os.getenv("BEP20_ADDR") or "0x2aa4c52f86ba5c2c20aeff273497603f11b11bc7"
TRC20_ADDR = os.getenv("TRC20_ADDR") or "TVeJiN7gztKUHfeT7is3LkymfznnU5BuCk"
BINANCE_ID = os.getenv("BINANCE_ID") or "912947349"

# Business constants
START_COINS = 1000        # free coins for new users (earned coins)
COINS_PER_USD = 1000
MIN_WITHDRAW_COINS = 10000
WITHDRAW_FEE_DEFAULT = 2000

# Tiers/perks mapping (per your last request)
# multipliers stored as integer where 15 -> 1.5x (payout = amount * mult // 10)
TIERS = {
    "free":    {"price": 0,     "lockers_per_week": 1, "mult": 15, "spins": 1, "flip_bonus": 0,  "withdraw_fee": WITHDRAW_FEE_DEFAULT},
    "silver":  {"price": 8000,  "lockers_per_week": 1, "mult": 22, "spins": 2, "flip_bonus": 10, "withdraw_fee": 1000},
    "gold":    {"price": 18000, "lockers_per_week": 2, "mult": 31, "spins": 3, "flip_bonus": 15, "withdraw_fee": 500},
    "diamond": {"price": 28000, "lockers_per_week": 3, "mult": 40, "spins": 3, "flip_bonus": 20, "withdraw_fee": 0},
}

# Buy packages
PACKAGES = [(5000, 4), (10000, 7), (25000, 15), (50000, 28)]

# Withdraw fixed amount options (coins)
WITHDRAW_OPTIONS = [10000, 15000, 20000, 30000, 50000]

# Fake activity config
FAKE_ACTIVITY_ENABLED = True
FAKE_FREQ_SEC = 120
FAKE_DELETE_SEC = 8

# ---------------- Logging ----------------
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------- Database ----------------
DB = "vault_rise_final2.db"
conn = sqlite3.connect(DB, check_same_thread=False)
cur = conn.cursor()

cur.executescript("""
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id INTEGER UNIQUE,
    username TEXT,
    first_name TEXT,
    coins INTEGER DEFAULT 0,           -- earned coins (withdrawable)
    purchased_coins INTEGER DEFAULT 0, -- coins bought (not withdrawable)
    tier TEXT DEFAULT 'free',
    tier_bought_at TEXT,
    referral_of INTEGER DEFAULT NULL,
    bonus_spins INTEGER DEFAULT 0,
    spins_date TEXT,
    spins_used INTEGER DEFAULT 0,
    plays_count INTEGER DEFAULT 0,
    invests_count INTEGER DEFAULT 0,
    last_week_locked INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    coins INTEGER,
    usd INTEGER,
    status TEXT DEFAULT 'PENDING', -- PENDING/APPROVED/REJECTED
    proof_file_id TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS withdrawals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    coins INTEGER,
    network TEXT,
    wallet TEXT,
    status TEXT DEFAULT 'PENDING',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS vaults (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    coins INTEGER,
    tier_at_invest TEXT,
    unlock_at TEXT,
    claimed INTEGER DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS task_claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    task_key TEXT,
    claimed_at TEXT DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS promos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    percent INTEGER,    -- percent extra coins (e.g., 30 -> +30%)
    expires_at TEXT
);

CREATE TABLE IF NOT EXISTS fake_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
""")
conn.commit()

# ---------------- Flask health ----------------
flask_app = Flask(__name__)

@flask_app.route("/")
def home():
    return "Bot is running!"

@flask_app.route("/health")
def health():
    return jsonify({"status": "ok", "time": datetime.utcnow().isoformat()})

def run_flask():
    flask_app.run(host="0.0.0.0", port=3000)

# ---------------- Utilities ----------------
def now_iso(): return datetime.utcnow().isoformat()

def get_user_by_tg(tg_id, create=True, username=None, first_name=None, referral_of=None):
    cur.execute("SELECT id,tg_id,username,first_name,coins,purchased_coins,tier,bonus_spins,spins_date,spins_used,plays_count,invests_count,referral_of FROM users WHERE tg_id=?", (tg_id,))
    r = cur.fetchone()
    if r:
        keys = ["id","tg_id","username","first_name","coins","purchased_coins","tier","bonus_spins","spins_date","spins_used","plays_count","invests_count","referral_of"]
        return dict(zip(keys, r))
    if create:
        cur.execute("INSERT OR IGNORE INTO users (tg_id, username, first_name, referral_of, coins) VALUES (?,?,?,?,?)",
                    (tg_id, username, first_name, referral_of, START_COINS))
        conn.commit()
        return get_user_by_tg(tg_id, create=False)
    return None

def credit_coins_by_type(user_id, amount, purchased=False):
    if amount <= 0: return
    if purchased:
        cur.execute("UPDATE users SET purchased_coins = purchased_coins + ? WHERE id=?", (amount, user_id))
    else:
        cur.execute("UPDATE users SET coins = coins + ? WHERE id=?", (amount, user_id))
    conn.commit()

def consume_spend(user_id, amount):
    """
    Spend amount from purchased_coins first, then earned coins.
    Returns tuple(spent_purchased, spent_earned)
    """
    cur.execute("SELECT purchased_coins, coins FROM users WHERE id=?", (user_id,))
    pc, ec = cur.fetchone()
    pc = pc or 0; ec = ec or 0
    if pc + ec < amount:
        raise Exception("Insufficient total balance.")
    spent_pc = min(pc, amount)
    rem = amount - spent_pc
    spent_ec = rem
    cur.execute("UPDATE users SET purchased_coins = purchased_coins - ?, coins = coins - ? WHERE id=?", (spent_pc, spent_ec, user_id))
    conn.commit()
    return spent_pc, spent_ec

# ---------------- UI builders ----------------
def main_menu_kb(is_admin=False):
    kb = [
        [InlineKeyboardButton("💰 Wallet", callback_data="menu_wallet"), InlineKeyboardButton("🛒 Buy Coins", callback_data="menu_buy")],
        [InlineKeyboardButton("🎡 Daily Spin", callback_data="menu_spin"), InlineKeyboardButton("🪙 Coin Flip", callback_data="menu_flip")],
        [InlineKeyboardButton("🔐 Invest (Vault)", callback_data="menu_invest"), InlineKeyboardButton("📦 My Vaults", callback_data="menu_vaults")],
        [InlineKeyboardButton("🏷️ Buy Tier", callback_data="menu_buytier"), InlineKeyboardButton("💸 Withdraw", callback_data="menu_withdraw")],
        [InlineKeyboardButton("👥 Refer", callback_data="menu_refer"), InlineKeyboardButton("📋 Tasks", callback_data="menu_tasks")]
    ]
    if is_admin:
        kb.append([InlineKeyboardButton("⚙️ Admin Panel", callback_data="menu_admin")])
    return InlineKeyboardMarkup(kb)

def packages_kb():
    kb = [[InlineKeyboardButton(f"{c//1000}K — ${usd}", callback_data=f"pkg_{c}")] for c,usd in PACKAGES]
    kb.append([InlineKeyboardButton("↩️ Back", callback_data="menu_back")])
    return InlineKeyboardMarkup(kb)

def tiers_kb():
    kb=[]
    for tname, info in TIERS.items():
        label = f"{tname.title()} — {info['price']} coins" if info['price']>0 else "Free"
        perk_lines = []
        if info['spins']: perk_lines.append(f"{info['spins']} spins/day")
        perk_lines.append(f"{info['lockers_per_week']} vaults/week")
        if info['flip_bonus']: perk_lines.append(f"+{info['flip_bonus']}% flip")
        fee = info['withdraw_fee']
        perk_lines.append(f"Withdraw fee: {fee} coins" if fee>0 else "Withdraw fee: None")
        kb.append([InlineKeyboardButton(label, callback_data=f"buytier_{tname}")])
    kb.append([InlineKeyboardButton("↩️ Back", callback_data="menu_back")])
    return InlineKeyboardMarkup(kb)

def buy_tier_kb():
    return tiers_kb()

def withdraw_options_kb():
    kb = [[InlineKeyboardButton(f"{amount//1000}K", callback_data=f"withamt_{amount}")] for amount in WITHDRAW_OPTIONS]
    kb.append([InlineKeyboardButton("↩️ Back", callback_data="menu_back")])
    return InlineKeyboardMarkup(kb)

# ---------------- Handlers ----------------
async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    ref = None
    if args:
        try:
            ref = int(args[0])
            if ref == update.effective_user.id:
                ref = None
        except:
            ref = None
    
    # Get or create user first
    user = get_user_by_tg(update.effective_user.id, True, update.effective_user.username, update.effective_user.first_name)
    
    # referral handling (one-time) - process even for existing users if they haven't been referred yet
    if ref and user.get('referral_of') is None:
        cur.execute("SELECT id FROM users WHERE tg_id=?", (ref,))
        found = cur.fetchone()
        if found and found[0] != user['id']:  # Can't refer yourself
            ref_id = found[0]
            # Give 1000 coins to both new user and referrer
            cur.execute("UPDATE users SET coins = coins + 1000, bonus_spins = bonus_spins + 1, referral_of = ? WHERE id=?", (ref_id, user['id']))
            cur.execute("UPDATE users SET coins = coins + 1000, bonus_spins = bonus_spins + 1 WHERE id=?", (ref_id,))
            conn.commit()
            # Notify both users
            try:
                await context.bot.send_message(ref, f"🎉 You earned 1000 coins for referring {update.effective_user.first_name or 'someone'}!")
                await update.message.reply_text("🎁 Welcome! You received 1000 bonus coins for using a referral link!")
            except Exception as e:
                logger.error(f"Failed to send referral notifications: {e}")
    cur.execute("SELECT coins,purchased_coins,tier FROM users WHERE tg_id=?", (update.effective_user.id,))
    r = cur.fetchone()
    coins = r[0] or 0; pcoins = r[1] or 0; tier = r[2] or "free"
    is_admin = (update.effective_user.id == ADMIN_ID)
    text = (f"🏦 *Vault Rise*\n\n👋 Hello {update.effective_user.first_name or ''}\n"
            f"💠 Tier: *{tier.title()}*\n💰 Earned: *{coins}*  |  🛒 Purchased: *{pcoins}*\n\n"
            "Use the buttons below to play, invest, buy coins, or withdraw.")
    await update.message.reply_text(text, parse_mode="Markdown", reply_markup=main_menu_kb(is_admin))

async def callback_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    data = q.data
    tg = q.from_user.id
    user = get_user_by_tg(tg)
    if not user:
        await q.edit_message_text("User error. Please /start.")
        return
    uid = user["id"]

    # Wallet view
    if data == "menu_wallet":
        cur.execute("SELECT coins,purchased_coins,tier FROM users WHERE id=?", (uid,))
        coins,pcoins,tier = cur.fetchone()
        returns_map = {"free": "1.5x", "silver": "2.2x", "gold": "3.1x", "diamond": "4x"}
        vault_return = returns_map.get(tier, "1.5x")
        text = f"💳 *Your Wallet*\n\nTier: *{tier.title()}* ({vault_return} Vault Returns)\nEarned (withdrawable): *{coins}*\nPurchased (non-withdrawable): *{pcoins}*"
        await q.edit_message_text(text, parse_mode="Markdown", reply_markup=main_menu_kb(tg==ADMIN_ID))
        return

    # Buy coins
    if data == "menu_buy":
        await q.edit_message_text("🛒 Choose package:", reply_markup=packages_kb()); return

    if data.startswith("pkg_"):
        coins_pkg = int(data.split("_",1)[1])
        cur.execute("SELECT id, username FROM users WHERE tg_id=?", (tg,))
        userrow = cur.fetchone()
        if not userrow:
            await q.edit_message_text("User error."); return
        uid = userrow[0]
        usd = next((usd for c,usd in PACKAGES if c==coins_pkg), 0)
        # check promo
        cur.execute("SELECT percent, expires_at FROM promos ORDER BY id DESC LIMIT 1")
        promo = cur.fetchone()
        extra = 0
        promo_text = ""
        if promo:
            pct, expires_at = promo
            if expires_at and datetime.fromisoformat(expires_at) > datetime.utcnow():
                extra = coins_pkg * pct // 100
                promo_text = f"\n🎉 Promo active: +{pct}% -> +{extra} coins"
        cur.execute("INSERT INTO orders (user_id, coins, usd, status) VALUES (?,?,?,?)", (uid, coins_pkg + extra, usd, "PENDING"))
        conn.commit()
        # notify user with payment addresses
        out_txt = (f"💸 Order created: *{coins_pkg + extra} coins* (${usd}).{promo_text}\n\n"
                   f"Send payment to one of these addresses and upload the screenshot here:\n\n"
                   f"*USDT BEP20*: `{BEP20_ADDR}`\n*USDT TRC20*: `{TRC20_ADDR}`\n*Binance ID*: `{BINANCE_ID}`\n\n"
                   "After you upload screenshot, admin will approve/reject.")
        # notify admin that user started purchase (with username & id)
        uname = (userrow[1] or "NoUsername")
        await q.edit_message_text(out_txt, parse_mode="Markdown")
        await context.bot.send_message(ADMIN_ID, f"🛒 New purchase started by @{uname} ({tg}) — {coins_pkg} coins (pending proof).")
        return

    # Daily spin
    if data == "menu_spin":
        cur.execute("SELECT id,tier,bonus_spins,spins_date,spins_used FROM users WHERE tg_id=?", (tg,))
        r = cur.fetchone()
        if not r:
            await q.edit_message_text("User not found."); return
        uid, tier, bonus_spins, spins_date, spins_used = r
        bonus_spins = bonus_spins or 0; spins_used = spins_used or 0
        today = date.today().isoformat()
        if spins_date != today:
            cur.execute("UPDATE users SET spins_date=?, spins_used=0 WHERE id=?", (today, uid)); conn.commit()
            spins_used = 0
        allowed = TIERS[tier]["spins"] + bonus_spins
        if spins_used >= allowed:
            await q.edit_message_text("⏳ You have no spins left today.", reply_markup=main_menu_kb(tg==ADMIN_ID)); return
        rng = TIERS[tier]
        amount = random.randint(rng["spin_min"] if "spin_min" in rng else 400, rng.get("spin_max", 1000))
        # credit to earned coins
        cur.execute("UPDATE users SET coins = coins + ?, spins_used = spins_used + 1, plays_count = plays_count + 1 WHERE id=?", (amount, uid))
        cur.execute("INSERT INTO fake_events (text) VALUES (?)", (f"{user['first_name'] or 'User'} spun and won {amount} coins",))
        conn.commit()
        await q.edit_message_text(f"🎡 You spun and won *{amount} coins*!", parse_mode="Markdown", reply_markup=main_menu_kb(tg==ADMIN_ID))
        return

    # Coin flip menu
    if data == "menu_flip":
        bets = [1000,2000,5000,10000]
        kb = [[InlineKeyboardButton(f"Bet {b}", callback_data=f"bet_{b}")] for b in bets]
        kb.append([InlineKeyboardButton("↩️ Back", callback_data="menu_back")])
        await q.edit_message_text("🪙 Choose a bet (uses purchased coins first):", reply_markup=InlineKeyboardMarkup(kb)); return

    if data.startswith("bet_"):
        bet = int(data.split("_",1)[1])
        cur.execute("SELECT id, purchased_coins, coins, tier FROM users WHERE tg_id=?", (tg,))
        r = cur.fetchone()
        if not r:
            await q.edit_message_text("User not found."); return
        uid, pc, ec, tier = r
        total = (pc or 0) + (ec or 0)
        if total < bet:
            await q.edit_message_text("❌ Insufficient total balance to make this bet.", reply_markup=main_menu_kb(tg==ADMIN_ID)); return
        # compute flip chance
        base = 50
        bonus = TIERS[tier]["flip_bonus"]
        edge = min(95, base + bonus)  # cap
        roll = random.randint(1,100)
        # consume bet amount (purchased first)
        spend_pc = min(pc or 0, bet)
        rem = bet - spend_pc
        cur.execute("UPDATE users SET purchased_coins = purchased_coins - ?, coins = coins - ? WHERE id=?", (spend_pc, rem, uid))
        cur.execute("UPDATE users SET plays_count = plays_count + 1 WHERE id=?", (uid,))
        if roll <= edge:
            win = bet * 2
            # wins go to earned coins
            cur.execute("UPDATE users SET coins = coins + ? WHERE id=?", (win, uid))
            conn.commit()
            await q.edit_message_text(f"🟢 You won *{win} coins*! (edge {edge}%)", parse_mode="Markdown", reply_markup=main_menu_kb(tg==ADMIN_ID))
        else:
            conn.commit()
            await q.edit_message_text(f"🔴 You lost the bet. (edge {edge}%)", reply_markup=main_menu_kb(tg==ADMIN_ID))
        return

    # Invest (vault) options
    if data == "menu_invest":
        kb = [
            [InlineKeyboardButton("Invest 5K", callback_data="invest_5000"), InlineKeyboardButton("Invest 10K", callback_data="invest_10000")],
            [InlineKeyboardButton("Invest 25K", callback_data="invest_25000")],
            [InlineKeyboardButton("↩️ Back", callback_data="menu_back")]
        ]
        await q.edit_message_text("🔐 Choose amount to invest in a 7-day vault (locks coins):", reply_markup=InlineKeyboardMarkup(kb)); return

    if data.startswith("invest_"):
        amt = int(data.split("_",1)[1])
        cur.execute("SELECT id,purchased_coins,coins,tier FROM users WHERE tg_id=?", (tg,))
        r = cur.fetchone()
        if not r:
            await q.edit_message_text("User not found."); return
        uid, pc, ec, tier = r
        cur.execute("SELECT COUNT(*) FROM vaults WHERE user_id=? AND claimed=0", (uid,))
        active = cur.fetchone()[0]
        allowed = TIERS[tier]["lockers_per_week"]
        if active >= allowed:
            await q.edit_message_text(f"❌ Vault limit reached for your tier ({active}/{allowed}).", reply_markup=main_menu_kb(tg==ADMIN_ID)); return
        total = (pc or 0) + (ec or 0)
        if total < amt:
            await q.edit_message_text("❌ Insufficient total balance.", reply_markup=main_menu_kb(tg==ADMIN_ID)); return
        # spend purchased first
        spend_pc = min(pc or 0, amt)
        rem = amt - spend_pc
        cur.execute("UPDATE users SET purchased_coins = purchased_coins - ?, coins = coins - ?, invests_count = invests_count + 1 WHERE id=?", (spend_pc, rem, uid))
        unlock = (datetime.utcnow() + timedelta(days=7)).isoformat()
        cur.execute("INSERT INTO vaults (user_id, coins, tier_at_invest, unlock_at) VALUES (?,?,?,?)", (uid, amt, tier, unlock))
        conn.commit()
        await q.edit_message_text(f"🔒 Invested {amt} coins. Unlocks on {unlock.split('T')[0]}.", reply_markup=main_menu_kb(tg==ADMIN_ID))
        return

    # My vaults
    if data == "menu_vaults":
        cur.execute("SELECT id,coins,tier_at_invest,unlock_at,claimed FROM vaults WHERE user_id=(SELECT id FROM users WHERE tg_id=?)", (tg,))
        rows = cur.fetchall()
        if not rows:
            await q.edit_message_text("📦 No vaults found.", reply_markup=main_menu_kb(tg==ADMIN_ID)); return
        lines=[]; kb=[]
        returns_map = {"free": "1.5x", "silver": "2.2x", "gold": "3.1x", "diamond": "4x"}
        for vid, coins, tinv, unlock_at, claimed in rows:
            if claimed:
                status = "Claimed"
                lines.append(f"#{vid} — {coins} coins — {tinv.title()} — {status}")
            else:
                mult = TIERS[tinv]["mult"]
                expected_return = coins * mult // 10
                vault_return = returns_map.get(tinv, "1.5x")
                status = f"Unlocks {unlock_at.split('T')[0]}"
                lines.append(f"#{vid} — {coins} coins → {expected_return} coins ({vault_return}) — {tinv.title()} — {status}")
                kb.append([InlineKeyboardButton(f"Claim {vid}", callback_data=f"claim_{vid}")])
        kb.append([InlineKeyboardButton("↩️ Back", callback_data="menu_back")])
        await q.edit_message_text("📦 Your vaults:\n" + "\n".join(lines), reply_markup=InlineKeyboardMarkup(kb)); return

    if data.startswith("claim_"):
        vid = int(data.split("_",1)[1])
        cur.execute("SELECT user_id,coins,tier_at_invest,unlock_at,claimed FROM vaults WHERE id=?", (vid,))
        row = cur.fetchone()
        if not row:
            await q.edit_message_text("Vault not found."); return
        v_user, coins, tinv, unlock_at, claimed = row
        cur.execute("SELECT id FROM users WHERE tg_id=?", (tg,)); caller = cur.fetchone()[0]
        if v_user != caller:
            await q.edit_message_text("This vault is not yours."); return
        if claimed:
            await q.edit_message_text("Already claimed."); return
        if datetime.fromisoformat(unlock_at) > datetime.utcnow():
            await q.edit_message_text("Vault still locked."); return
        mult = TIERS[tinv]["mult"]
        payout = coins * mult // 10
        # payout goes to earned coins
        cur.execute("UPDATE vaults SET claimed=1 WHERE id=?", (vid,))
        cur.execute("UPDATE users SET coins = coins + ? WHERE id=?", (payout, caller))
        conn.commit()
        await q.edit_message_text(f"✅ Claimed {payout} earned coins from vault #{vid}.", reply_markup=main_menu_kb(tg==ADMIN_ID))
        return

    if data == "menu_buytier":
        # show tier perks summary with vault returns
        lines=[]
        returns_map = {"free": "1.5x", "silver": "2.2x", "gold": "3.1x", "diamond": "4x"}
        for tname,info in TIERS.items():
            vault_return = returns_map.get(tname, "1.5x")
            lines.append(f"*{tname.title()}* — Price: {info['price']} coins\n• {info['spins']} spins/day • {info['lockers_per_week']} vaults/week • +{info['flip_bonus']}% flip • Vault Returns: {vault_return} • Withdraw fee: {info['withdraw_fee']} coins")
        await q.edit_message_text("🏷️ Tier perks:\n\n" + "\n\n".join(lines), parse_mode="Markdown", reply_markup=buy_tier_kb()); return

    if data.startswith("buytier_"):
        tname = data.split("_",1)[1]
        price = TIERS[tname]["price"]
        cur.execute("SELECT id,purchased_coins,coins FROM users WHERE tg_id=?", (tg,))
        r = cur.fetchone()
        if not r:
            await q.edit_message_text("User not found."); return
        uid, pc, ec = r
        total = (pc or 0) + (ec or 0)
        if total < price:
            await q.edit_message_text("❌ Insufficient total coins.", reply_markup=main_menu_kb(tg==ADMIN_ID)); return
        # consume purchased first then earned
        spent_pc = min(pc or 0, price)
        rem = price - spent_pc
        cur.execute("UPDATE users SET purchased_coins = purchased_coins - ?, coins = coins - ?, tier = ?, tier_bought_at = ? WHERE id=?", (spent_pc, rem, tname, now_iso(), uid))
        conn.commit()
        # notify admin with username & id
        cur.execute("SELECT tg_id, username FROM users WHERE id=?", (uid,))
        tg_user, uname = cur.fetchone()
        uname = uname or "NoUsername"
        await q.edit_message_text(f"✅ You upgraded to *{tname.title()}* tier.", parse_mode="Markdown", reply_markup=main_menu_kb(tg==ADMIN_ID))
        await context.bot.send_message(ADMIN_ID, f"🏆 Tier Purchase: @{uname} ({tg_user}) bought {tname.title()} tier for {price} coins.")
        return

    if data == "menu_withdraw":
        # start withdraw via options buttons for amounts
        await q.edit_message_text("💸 Withdraw — choose amount:", reply_markup=withdraw_options_kb()); return

    if data.startswith("withamt_"):
        amount = int(data.split("_",1)[1])
        # check for existing pending withdrawal for this user
        cur.execute("SELECT id FROM withdrawals WHERE user_id=(SELECT id FROM users WHERE tg_id=?) AND status='PENDING'", (tg,))
        if cur.fetchone():
            await q.edit_message_text("❌ You have a pending withdrawal. Wait for admin to process it first.", reply_markup=main_menu_kb(tg==ADMIN_ID)); return
        # check available earned coins and fee
        cur.execute("SELECT id, coins, tier FROM users WHERE tg_id=?", (tg,))
        r = cur.fetchone()
        if not r:
            await q.edit_message_text("User error."); return
        uid, ec, tier = r
        fee = TIERS[tier]["withdraw_fee"]
        if ec < amount + fee:
            await q.edit_message_text(f"❌ Insufficient earned coins for this withdrawal (need {amount+fee}).", reply_markup=main_menu_kb(tg==ADMIN_ID)); return
        # store amount in user_data and ask for network
        context.user_data["withdraw_amt"] = amount
        context.user_data["withdraw_fee"] = fee
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔁 USDT TRC-20", callback_data="net_trc"), InlineKeyboardButton("🔗 USDT BEP-20", callback_data="net_bep")]])
        await q.edit_message_text(f"Fee: {fee} coins. Choose network:", reply_markup=kb); return

    if data in ("net_trc","net_bep"):
        net = "TRC20" if data=="net_trc" else "BEP20"
        context.user_data["withdraw_network"] = net
        await q.edit_message_text(f"Selected {net}. Now please paste your wallet address (send as text)."); return

    if data == "menu_refer":
        await q.edit_message_text(f"👥 Invite friends: share this link:\nhttps://t.me/{context.bot.username}?start={tg}", reply_markup=main_menu_kb(tg==ADMIN_ID)); return

    if data == "menu_tasks":
        # show tasks progress and Check button
        cur.execute("SELECT plays_count, invests_count, id FROM users WHERE tg_id=?", (tg,))
        plays, invests, uid = cur.fetchone()
        plays = plays or 0; invests = invests or 0
        cur.execute("SELECT COUNT(*) FROM users WHERE referral_of=?", (uid,))
        referrals = cur.fetchone()[0]
        text = (f"📋 *Tasks*\n\n1️⃣ Invite 3 friends — {referrals}/3 — Reward: *4000 coins*\n"
                f"2️⃣ Play 5 games — {plays}/5 — Reward: *3000 coins*\n"
                f"3️⃣ Invest in vault — {1 if invests>0 else 0}/1 — Reward: *2000 coins*\n\n"
                "Press *Check & Claim* to claim all completed rewards.")
        kb = [[InlineKeyboardButton("✅ Check & Claim", callback_data="tasks_check")],[InlineKeyboardButton("↩️ Back", callback_data="menu_back")]]
        await q.edit_message_text(text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb)); return

    if data == "tasks_check":
        cur.execute("SELECT plays_count, invests_count, id FROM users WHERE tg_id=?", (tg,))
        plays, invests, uid = cur.fetchone()
        plays = plays or 0; invests = invests or 0
        cur.execute("SELECT COUNT(*) FROM users WHERE referral_of=?", (uid,))
        referrals = cur.fetchone()[0]
        awarded = []
        # referral 3 -> 4000 (one-time)
        cur.execute("SELECT COUNT(*) FROM task_claims WHERE user_id=? AND task_key=?", (uid, "invite3"))
        already_inv = cur.fetchone()[0]
        if referrals >= 3 and already_inv == 0:
            credit_coins_by_type(uid, 4000, purchased=False)
            cur.execute("INSERT INTO task_claims (user_id,task_key) VALUES (?,?)", (uid, "invite3"))
            conn.commit()
            awarded.append("Invite 3 → 4000")
        # play 5 -> 3000 (one-time)
        cur.execute("SELECT COUNT(*) FROM task_claims WHERE user_id=? AND task_key=?", (uid, "play5"))
        already_play = cur.fetchone()[0]
        if plays >= 5 and already_play == 0:
            credit_coins_by_type(uid, 3000, purchased=False)
            cur.execute("INSERT INTO task_claims (user_id,task_key) VALUES (?,?)", (uid, "play5"))
            # reset plays_count to 0 for new progress
            cur.execute("UPDATE users SET plays_count=0 WHERE id=?", (uid,))
            conn.commit()
            awarded.append("Play 5 → 3000")
        # invest once -> 2000
        cur.execute("SELECT COUNT(*) FROM task_claims WHERE user_id=? AND task_key=?", (uid, "invest1"))
        already_invst = cur.fetchone()[0]
        if invests > 0 and already_invst == 0:
            credit_coins_by_type(uid, 2000, purchased=False)
            cur.execute("INSERT INTO task_claims (user_id,task_key) VALUES (?,?)", (uid, "invest1"))
            # reset invests_count
            cur.execute("UPDATE users SET invests_count=0 WHERE id=?", (uid,))
            conn.commit()
            awarded.append("Invest 1 → 2000")
        if awarded:
            await q.edit_message_text("🎉 Rewards claimed:\n" + "\n".join(awarded), reply_markup=main_menu_kb(tg==ADMIN_ID))
        else:
            await q.edit_message_text("No claimable task rewards yet. Keep playing!", reply_markup=main_menu_kb(tg==ADMIN_ID))
        return

    if data == "menu_admin" and tg == ADMIN_ID:
        kb = [
            [InlineKeyboardButton("➕ Add Coins", callback_data="admin_addcoins")],
            [InlineKeyboardButton("✅ Pending Purchases", callback_data="admin_purchases")],
            [InlineKeyboardButton("💵 Pending Withdrawals", callback_data="admin_withdrawals")],
            [InlineKeyboardButton("📊 User Stats", callback_data="admin_stats")],
            [InlineKeyboardButton("🎫 Create Promo", callback_data="admin_promo")],
            [InlineKeyboardButton("📢 Broadcast", callback_data="admin_broadcast")],
            [InlineKeyboardButton("🔁 Toggle Fake", callback_data="admin_fake")],
        ]
        await q.edit_message_text("⚙️ Admin Panel", reply_markup=InlineKeyboardMarkup(kb)); return

    # Admin: list purchases
    if data == "admin_purchases" and tg == ADMIN_ID:
        cur.execute("SELECT o.id,u.tg_id,o.coins,o.proof_file_id FROM orders o JOIN users u ON u.id=o.user_id WHERE o.status='PENDING' ORDER BY o.created_at DESC")
        rows = cur.fetchall()
        if not rows:
            await q.edit_message_text("No pending purchases."); return
        text = "Pending purchases:\n"
        kb=[]
        for oid, utg, coins, proof in rows:
            text += f"#{oid} — @{(None) }{utg} — {coins} coins\n"
            kb.append([InlineKeyboardButton(f"Approve #{oid}", callback_data=f"admin_approve_order_{oid}"), InlineKeyboardButton(f"Reject #{oid}", callback_data=f"admin_reject_order_{oid}")])
        await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb)); return

    if data.startswith("admin_approve_order_") and tg == ADMIN_ID:
        oid = int(data.split("_")[-1])
        cur.execute("SELECT user_id,coins,status FROM orders WHERE id=?", (oid,))
        r = cur.fetchone()
        if not r:
            await q.edit_message_text("Order missing."); return
        user_id, coins, status = r
        if status != "PENDING":
            await q.edit_message_text(f"Already {status}."); return
        cur.execute("UPDATE orders SET status='APPROVED' WHERE id=?", (oid,))
        cur.execute("UPDATE users SET purchased_coins = purchased_coins + ? WHERE id=?", (coins, user_id))
        conn.commit()
        cur.execute("SELECT tg_id, username FROM users WHERE id=?", (user_id,))
        tg_user, uname = cur.fetchone()
        uname = uname or "NoUsername"
        await q.edit_message_text(f"Order #{oid} approved. {coins} purchased coins credited to @{uname} ({tg_user}).")
        await context.bot.send_message(tg_user, f"✅ Your purchase #{oid} is approved. {coins} purchased coins added to your account.")
        return

    if data.startswith("admin_reject_order_") and tg == ADMIN_ID:
        oid = int(data.split("_")[-1])
        cur.execute("SELECT user_id,coins,status FROM orders WHERE id=?", (oid,))
        r = cur.fetchone()
        if not r:
            await q.edit_message_text("Order missing."); return
        user_id, coins, status = r
        if status != "PENDING":
            await q.edit_message_text(f"Already {status}."); return
        cur.execute("UPDATE orders SET status='REJECTED' WHERE id=?", (oid,))
        conn.commit()
        cur.execute("SELECT tg_id FROM users WHERE id=?", (user_id,)); tg_user = cur.fetchone()[0]
        await q.edit_message_text(f"Order #{oid} rejected.")
        await context.bot.send_message(tg_user, f"❌ Your purchase #{oid} was rejected by admin. Contact support if you paid.")
        return

    # Admin withdrawals listing
    if data == "admin_withdrawals" and tg == ADMIN_ID:
        cur.execute("SELECT w.id,u.tg_id,w.coins,w.network,w.wallet FROM withdrawals w JOIN users u ON u.id=w.user_id WHERE w.status='PENDING' ORDER BY w.created_at DESC")
        rows = cur.fetchall()
        if not rows:
            await q.edit_message_text("No pending withdrawals."); return
        text="Pending withdrawals:\n"; kb=[]
        for wid, utg, coins, net, wallet in rows:
            text += f"#{wid} — @{utg} — {coins} coins — {net}\nWallet: {wallet}\n"
            kb.append([InlineKeyboardButton(f"Approve #{wid}", callback_data=f"admin_approve_withdraw_{wid}"), InlineKeyboardButton(f"Reject #{wid}", callback_data=f"admin_reject_withdraw_{wid}")])
        await q.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb)); return

    if data.startswith("admin_approve_withdraw_") and tg == ADMIN_ID:
        wid = int(data.split("_")[-1])
        cur.execute("SELECT user_id,coins,status FROM withdrawals WHERE id=?", (wid,))
        r = cur.fetchone()
        if not r:
            await q.edit_message_text("Withdrawal missing."); return
        user_id, coins, status = r
        if status != "PENDING":
            await q.edit_message_text(f"Already {status}."); return
        cur.execute("UPDATE withdrawals SET status='APPROVED' WHERE id=?", (wid,))
        conn.commit()
        cur.execute("SELECT tg_id FROM users WHERE id=?", (user_id,)); utg = cur.fetchone()[0]
        await q.edit_message_text(f"Withdrawal #{wid} approved. (Process on-chain manually.)")
        await context.bot.send_message(utg, f"✅ Your withdrawal #{wid} is approved. Admin will process the transfer to your wallet.")
        return

    if data.startswith("admin_reject_withdraw_") and tg == ADMIN_ID:
        wid = int(data.split("_")[-1])
        cur.execute("SELECT user_id,coins,status FROM withdrawals WHERE id=?", (wid,))
        r = cur.fetchone()
        if not r:
            await q.edit_message_text("Missing."); return
        user_id, coins, status = r
        if status != "PENDING":
            await q.edit_message_text(f"Already {status}."); return
        cur.execute("SELECT tier FROM users WHERE id=?", (user_id,)); tier = cur.fetchone()[0]
        fee = TIERS[tier]["withdraw_fee"] if tier in TIERS else WITHDRAW_FEE_DEFAULT
        refund = coins + fee
        cur.execute("UPDATE users SET coins = coins + ? WHERE id=?", (refund, user_id))
        cur.execute("UPDATE withdrawals SET status='REJECTED' WHERE id=?", (wid,))
        conn.commit()
        cur.execute("SELECT tg_id FROM users WHERE id=?", (user_id,)); utg = cur.fetchone()[0]
        await q.edit_message_text(f"Withdrawal #{wid} rejected & refunded.")
        await context.bot.send_message(utg, f"❌ Your withdrawal #{wid} was rejected. {refund} coins refunded to your account.")
        return

    if data == "admin_addcoins" and tg == ADMIN_ID:
        await q.edit_message_text("Use /addcoins <tg_id> <amount> <type>\nType = earned|purchased (earned withdrawable). Example:\n/addcoins 123456789 5000 earned")
        return

    if data == "admin_promo" and tg == ADMIN_ID:
        await q.edit_message_text("Use /promo <percent> <minutes> to create a promo. Example: /promo 30 60 (30% extra coins for 60 minutes).")
        return

    if data == "admin_broadcast" and tg == ADMIN_ID:
        await q.edit_message_text("Use /broadcast <message> to send a message to all users. Example: /broadcast 🎉 Welcome to our new update!")
        return

    if data == "admin_stats" and tg == ADMIN_ID:
        cur.execute("SELECT COUNT(*) FROM users")
        total_users = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM users WHERE tier='free'")
        free_users = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM users WHERE tier='silver'")
        silver_users = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM users WHERE tier='gold'")
        gold_users = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM users WHERE tier='diamond'")
        diamond_users = cur.fetchone()[0]
        
        cur.execute("SELECT SUM(coins), SUM(purchased_coins) FROM users")
        total_earned, total_purchased = cur.fetchone()
        total_earned = total_earned or 0
        total_purchased = total_purchased or 0
        
        cur.execute("SELECT COUNT(*) FROM orders WHERE status='PENDING'")
        pending_orders = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM withdrawals WHERE status='PENDING'")
        pending_withdrawals = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM vaults WHERE claimed=0")
        active_vaults = cur.fetchone()[0]
        
        stats_text = (
            f"📊 *User Statistics*\n\n"
            f"👥 Total Users: *{total_users:,}*\n\n"
            f"🏷️ *Tier Distribution:*\n"
            f"• Free: {free_users:,}\n"
            f"• Silver: {silver_users:,}\n" 
            f"• Gold: {gold_users:,}\n"
            f"• Diamond: {diamond_users:,}\n\n"
            f"💰 *Economy:*\n"
            f"• Total Earned Coins: {total_earned:,}\n"
            f"• Total Purchased Coins: {total_purchased:,}\n\n"
            f"⏳ *Pending Actions:*\n"
            f"• Orders: {pending_orders:,}\n"
            f"• Withdrawals: {pending_withdrawals:,}\n"
            f"• Active Vaults: {active_vaults:,}"
        )
        
        kb = [[InlineKeyboardButton("🔄 Refresh", callback_data="admin_stats"), InlineKeyboardButton("↩️ Back", callback_data="menu_admin")]]
        await q.edit_message_text(stats_text, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(kb))
        return

    if data == "admin_fake" and tg == ADMIN_ID:
        global FAKE_ACTIVITY_ENABLED
        FAKE_ACTIVITY_ENABLED = not FAKE_ACTIVITY_ENABLED
        await q.edit_message_text(f"Fake activity toggled: {FAKE_ACTIVITY_ENABLED}"); return

    if data == "menu_back":
        await q.edit_message_text("Main Menu", reply_markup=main_menu_kb(tg==ADMIN_ID)); return

# ----------------- Photo proof handler -----------------
async def photo_proof_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tg = update.effective_user.id
    cur.execute("SELECT o.id,o.coins,u.id,u.username FROM orders o JOIN users u ON u.id=o.user_id WHERE u.tg_id=? AND o.status='PENDING' ORDER BY o.created_at DESC LIMIT 1", (tg,))
    r = cur.fetchone()
    if not r:
        await update.message.reply_text("No pending order found. Use Buy Coins to create an order first.")
        return
    order_id, coins, uid, uname = r
    file_id = update.message.photo[-1].file_id
    cur.execute("UPDATE orders SET proof_file_id=? WHERE id=?", (file_id, order_id))
    conn.commit()
    uname = uname or "NoUsername"
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Approve", callback_data=f"admin_approve_order_{order_id}"), InlineKeyboardButton("❌ Reject", callback_data=f"admin_reject_order_{order_id}")]])
    caption = f"📥 Order #{order_id}\nUser: @{uname} ({tg})\nCoins: {coins}\nApprove or Reject."
    try:
        await context.bot.send_photo(chat_id=ADMIN_ID, photo=file_id, caption=caption, reply_markup=kb)
        await update.message.reply_text("✅ Proof uploaded. Admin notified.")
    except Exception as e:
        logger.exception("Failed to notify admin: %s", e)
        await update.message.reply_text("❌ Failed to notify admin. Try again later.")

# ---------------- Withdraw Conversation ----------------
W_AMOUNT, W_NETWORK, W_WALLET = range(3)

async def withdraw_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"💸 Withdraw — choose amount from menu (or /withdraw to start):", reply_markup=withdraw_options_kb())
    return ConversationHandler.END  # handled via buttons

# We handle amounts via callback (withamt_), then network and wallet by input text:
async def withdraw_amount_text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # This will be used if user types /withdraw and then types an amount manually (makes flexible)
    try:
        amt = int(update.message.text.strip())
    except:
        await update.message.reply_text("Enter a valid number of coins.")
        return
    tg = update.effective_user.id
    cur.execute("SELECT id,coins,tier FROM users WHERE tg_id=?", (tg,))
    r = cur.fetchone()
    if not r:
        await update.message.reply_text("User not found."); return
    uid, ec, tier = r
    fee = TIERS[tier]["withdraw_fee"]
    if ec < amt + fee:
        await update.message.reply_text(f"Insufficient available earned coins (need {amt+fee})."); return
    # mark in user_data and ask network
    context.user_data["withdraw_amt"] = amt; context.user_data["withdraw_fee"] = fee
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("🔁 USDT TRC-20", callback_data="net_trc"), InlineKeyboardButton("🔗 USDT BEP-20", callback_data="net_bep")]])
    await update.message.reply_text(f"Fee: {fee}. Choose network:", reply_markup=kb)

# network callback handled in callback_router earlier via net_trc/net_bep; wallet text handler:
async def withdraw_wallet_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if "withdraw_amt" not in context.user_data or "withdraw_network" not in context.user_data:
        await update.message.reply_text("Start withdrawal first via the menu."); return
    wallet = update.message.text.strip()
    tg = update.effective_user.id
    cur.execute("SELECT id, coins FROM users WHERE tg_id=?", (tg,))
    uid, ec = cur.fetchone()
    amt = context.user_data["withdraw_amt"]; fee = context.user_data["withdraw_fee"]; net = context.user_data["withdraw_network"]
    # double-check balance
    if ec < amt + fee:
        await update.message.reply_text("Insufficient earned coins now (balance changed)."); context.user_data.clear(); return
    # deduct earned coins immediately
    cur.execute("UPDATE users SET coins = coins - ? WHERE id=?", (amt + fee, uid))
    cur.execute("INSERT INTO withdrawals (user_id, coins, network, wallet, status) VALUES (?,?,?,?,?)", (uid, amt, net, wallet, "PENDING"))
    conn.commit()
    cur.execute("SELECT last_insert_rowid()"); wid = cur.fetchone()[0]
    # notify admin with approve/reject buttons
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Approve", callback_data=f"admin_approve_withdraw_{wid}"), InlineKeyboardButton("❌ Reject", callback_data=f"admin_reject_withdraw_{wid}")]])
    await context.bot.send_message(ADMIN_ID, f"📤 New withdrawal #{wid}\nUser: @{(update.effective_user.username or 'NoUsername')} ({tg})\nAmount: {amt}\nFee: {fee}\nNetwork: {net}\nWallet: {wallet}", reply_markup=kb)
    await update.message.reply_text("✅ Withdrawal requested. Admin will review and approve/reject shortly.")
    context.user_data.clear()

# ---------------- Commands ----------------
async def addcoins_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Unauthorized.")
        return
    if len(context.args) < 3:
        await update.message.reply_text("Usage: /addcoins <tg_id> <amount> <earned|purchased>")
        return
    try:
        tg = int(context.args[0]); amt = int(context.args[1]); typ = context.args[2].lower()
    except:
        await update.message.reply_text("Invalid args.")
        return
    cur.execute("SELECT id, tg_id FROM users WHERE tg_id=?", (tg,))
    r = cur.fetchone()
    if not r:
        await update.message.reply_text("User not found.")
        return
    uid = r[0]
    if typ == "earned":
        credit_coins_by_type(uid, amt, purchased=False)
    else:
        credit_coins_by_type(uid, amt, purchased=True)
    await update.message.reply_text(f"✅ Added {amt} {typ} coins to {tg}.")
    await context.bot.send_message(tg, f"🔸 Admin added {amt} {typ} coins to your account.")

async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Unauthorized.")
        return
    cur.execute("SELECT COUNT(*), COALESCE(SUM(coins),0), COALESCE(SUM(purchased_coins),0) FROM users")
    total, sum_coins, sum_purchased = cur.fetchone()
    await update.message.reply_text(f"📊 Users: {total}\nTotal earned coins: {sum_coins}\nTotal purchased coins: {sum_purchased}")

async def promo_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # /promo <percent> <minutes>
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Unauthorized.")
        return
    if len(context.args) < 2:
        await update.message.reply_text("Usage: /promo <percent> <minutes>")
        return
    try:
        pct = int(context.args[0]); minutes = int(context.args[1])
    except:
        await update.message.reply_text("Invalid args.")
        return
    expires = (datetime.utcnow() + timedelta(minutes=minutes)).isoformat()
    cur.execute("INSERT INTO promos (percent, expires_at) VALUES (?,?)", (pct, expires)); conn.commit()
    await update.message.reply_text(f"✅ Promo set: +{pct}% coins for next {minutes} minutes.")
    return

async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # /broadcast <message>
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("Unauthorized.")
        return
    if not context.args:
        await update.message.reply_text("Usage: /broadcast <message>")
        return
    
    message = " ".join(context.args)
    cur.execute("SELECT tg_id FROM users")
    users = cur.fetchall()
    
    sent_count = 0
    failed_count = 0
    
    await update.message.reply_text(f"📢 Starting broadcast to {len(users)} users...")
    
    for (tg_id,) in users:
        try:
            await context.bot.send_message(tg_id, f"📢 *Admin Broadcast*\n\n{message}", parse_mode="Markdown")
            sent_count += 1
        except Exception:
            failed_count += 1
    
    await update.message.reply_text(f"✅ Broadcast completed!\nSent: {sent_count}\nFailed: {failed_count}")
    return

# ---------------- Background fake activity ----------------
def fake_activity_worker(bot):
    names = ["Karan Mexxa","Priya Singh","Noah Brown","Aisha Khan","Liam Gomez","Sara Lee","Ali Khan"]
    while True:
        try:
            if FAKE_ACTIVITY_ENABLED:
                name = random.choice(names)
                usd = random.choice([10,12,15,20,25,30,40,50])
                text = f"💸 {name} just withdrew ${usd} successfully."
                # This is just for fake activity - no actual message sending in background thread
                cur.execute("INSERT INTO fake_events (text) VALUES (?)", (text,))
                conn.commit()
        except:
            pass
        time.sleep(FAKE_FREQ_SEC)

# ----------------- Text handlers -----------------
async def claim_text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    txt = update.message.text.strip().lower()
    if not txt.startswith("claim "):
        # treat as possible wallet address during withdraw flow
        if "withdraw_amt" in context.user_data and "withdraw_network" in context.user_data:
            # proceed as wallet
            await withdraw_wallet_handler(update, context)
        return
    try:
        vid = int(txt.split()[1])
    except:
        await update.message.reply_text("Use: claim <vault_id>"); return
    cur.execute("SELECT user_id,coins,tier_at_invest,unlock_at,claimed FROM vaults WHERE id=?", (vid,))
    r = cur.fetchone()
    if not r:
        await update.message.reply_text("Vault not found."); return
    v_user, coins, tinv, unlock_at, claimed = r
    cur.execute("SELECT id FROM users WHERE tg_id=?", (update.effective_user.id,))
    r2 = cur.fetchone()
    if not r2: await update.message.reply_text("User not found."); return
    caller = r2[0]
    if v_user != caller:
        await update.message.reply_text("This vault is not yours."); return
    if claimed:
        await update.message.reply_text("Already claimed."); return
    if datetime.fromisoformat(unlock_at) > datetime.utcnow():
        await update.message.reply_text("Vault still locked."); return
    mult = TIERS[tinv]["mult"]; payout = coins * mult // 10
    cur.execute("UPDATE vaults SET claimed=1 WHERE id=?", (vid,))
    cur.execute("UPDATE users SET coins = coins + ? WHERE id=?", (payout, caller)); conn.commit()
    await update.message.reply_text(f"✅ Claimed {payout} earned coins from vault #{vid}.")

# ----------------- Setup and run -----------------
def start_bot():
    if not BOT_TOKEN or ADMIN_ID == 0:
        print("ERROR: Set BOT_TOKEN and ADMIN_ID environment variables.")
        return
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start_handler))
    app.add_handler(CallbackQueryHandler(callback_router))
    app.add_handler(MessageHandler(filters.PHOTO, photo_proof_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, claim_text_handler))

    # withdraw conversation: handled via callbacks and text
    conv = ConversationHandler(entry_points=[CommandHandler("withdraw", withdraw_start)],
                               states={},
                               fallbacks=[])
    app.add_handler(conv)

    # admin commands
    app.add_handler(CommandHandler("addcoins", addcoins_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("promo", promo_cmd))
    app.add_handler(CommandHandler("broadcast", broadcast_cmd))

    # background threads  
    t_fake = threading.Thread(target=fake_activity_worker, args=(app.bot,), daemon=True)
    t_fake.start()
    t_flask = threading.Thread(target=run_flask, daemon=True)
    t_flask.start()

    logger.info("Bot starting (polling)...")
    app.run_polling()

if __name__ == "__main__":
    start_bot()