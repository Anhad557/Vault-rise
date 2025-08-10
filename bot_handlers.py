import re
import logging
from datetime import datetime, timedelta
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (ContextTypes, CommandHandler, MessageHandler, 
                         CallbackQueryHandler, ConversationHandler, filters)
from database import (get_session, get_or_create_user, credit_user, debit_user,
                     User, Order, Withdrawal, VaultInvestment, Task, CoinFlip)
from config import TIERS, COIN_PACKAGES, MIN_WITHDRAW_COINS, WITHDRAW_FEE_COINS
from game_logic import play_spin, play_coin_flip, process_vault_investment

logger = logging.getLogger(__name__)

# Conversation states
BUYCOINS_AMOUNT, BUYCOINS_WAIT_PROOF = range(2)
WITHDRAW_AMOUNT, WITHDRAW_NETWORK, WITHDRAW_WALLET = range(3)

async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle /start command"""
    session = get_session()
    try:
        tg_user = update.effective_user
        user = get_or_create_user(session, tg_user)
        
        # Handle referral
        if context.args:
            try:
                ref_id = int(context.args[0])
                if ref_id != tg_user.id and not user.referred_by:
                    ref_user = session.query(User).filter_by(tg_id=ref_id).first()
                    if ref_user:
                        user.referred_by = ref_user.id
                        credit_user(session, user, 1000, "referral signup bonus")
                        credit_user(session, ref_user, 1000, "referral reward")
            except (ValueError, IndexError):
                pass
        
        welcome_text = (
            f"🎮 Welcome {user.first_name or 'Player'}!\n\n"
            f"💎 Tier: {user.tier.title()}\n"
            f"🪙 Coins: {user.coins:,}\n"
            f"🔗 Referral Code: {user.referral_code}\n\n"
            "Use the buttons below to start playing!"
        )
        
        await update.message.reply_text(welcome_text)
        await send_main_menu(update, context)
        
    finally:
        session.close()

async def send_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Send main menu keyboard"""
    keyboard = [
        [InlineKeyboardButton("🎰 Spin Wheel", callback_data="spin"),
         InlineKeyboardButton("🪙 Coin Flip", callback_data="flip")],
        [InlineKeyboardButton("💰 Invest", callback_data="invest"),
         InlineKeyboardButton("🏦 Vault Status", callback_data="vault_status")],
        [InlineKeyboardButton("🛒 Buy Coins", callback_data="buy_coins"),
         InlineKeyboardButton("⬆️ Buy Tier", callback_data="buy_tier")],
        [InlineKeyboardButton("💸 Withdraw", callback_data="withdraw"),
         InlineKeyboardButton("📋 Tasks", callback_data="tasks")],
        [InlineKeyboardButton("👤 Profile", callback_data="profile"),
         InlineKeyboardButton("👥 Referral", callback_data="referral")]
    ]
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text("🎮 Main Menu", reply_markup=reply_markup)
    else:
        await update.message.reply_text("🎮 Main Menu", reply_markup=reply_markup)

async def button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle button callbacks"""
    query = update.callback_query
    data = query.data
    session = get_session()
    
    try:
        user = get_or_create_user(session, query.from_user)
        
        if data == "profile":
            await handle_profile(query, user)
        elif data == "buy_coins":
            await handle_buy_coins_menu(query)
        elif data == "buy_tier":
            await handle_buy_tier_menu(query, session, user)
        elif data.startswith("buytier_"):
            await handle_buy_tier(query, session, user, data)
        elif data == "spin":
            await handle_spin_wheel(query, session, user)
        elif data == "flip":
            await handle_coin_flip_menu(query)
        elif data == "invest":
            await handle_invest_menu(query)
        elif data == "vault_status":
            await handle_vault_status(query, session, user)
        elif data == "tasks":
            await handle_tasks(query, session, user)
        elif data == "referral":
            await handle_referral(query, user, context)
        elif data == "withdraw":
            await handle_withdraw_menu(query)
        elif data == "main_menu":
            await send_main_menu(update, context)
        else:
            await query.answer("Unknown action")
            
    finally:
        session.close()

async def handle_profile(query, user):
    """Show user profile"""
    await query.answer()
    
    profile_text = (
        f"👤 Profile - {user.first_name or 'Player'}\n\n"
        f"💎 Tier: {user.tier.title()}\n"
        f"🪙 Available Coins: {user.coins:,}\n"
        f"🔒 Purchased Coins: {user.purchased_coins:,}\n"
        f"📅 Member Since: {user.created_at.strftime('%Y-%m-%d')}\n"
        f"🔗 Referral Code: {user.referral_code}"
    )
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(profile_text, reply_markup=reply_markup)

async def handle_buy_coins_menu(query):
    """Show coin purchase options"""
    await query.answer()
    
    text = "💰 Choose a coin package:\n\n"
    keyboard = []
    
    for price, package in COIN_PACKAGES.items():
        text += f"${price} → {package['coins']:,} coins\n"
        keyboard.append([InlineKeyboardButton(
            f"${price} - {package['coins']:,} coins", 
            callback_data=f"buycoins_{price}"
        )])
    
    text += "\nUse /buycoins <amount> to start purchase process."
    keyboard.append([InlineKeyboardButton("🔙 Back", callback_data="main_menu")])
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    await query.edit_message_text(text, reply_markup=reply_markup)

async def handle_buy_tier_menu(query, session, user):
    """Show tier purchase options"""
    await query.answer()
    
    text = "⬆️ Choose tier to upgrade:\n\n"
    keyboard = []
    
    for tier_name, tier_info in TIERS.items():
        if tier_name == user.tier:
            continue
            
        text += f"💎 {tier_name.title()}: {tier_info['price']:,} coins\n"
        keyboard.append([InlineKeyboardButton(
            f"{tier_name.title()} - {tier_info['price']:,} coins",
            callback_data=f"buytier_{tier_name}"
        )])
    
    keyboard.append([InlineKeyboardButton("🔙 Back", callback_data="main_menu")])
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(text, reply_markup=reply_markup)

async def handle_buy_tier(query, session, user, data):
    """Process tier purchase"""
    await query.answer()
    
    tier_name = data.split("_", 1)[1]
    tier_info = TIERS[tier_name]
    
    if user.coins >= tier_info["price"]:
        debit_user(session, user, tier_info["price"], f"tier upgrade to {tier_name}")
        user.tier = tier_name
        user.tier_bought_at = datetime.utcnow()
        session.add(user)
        session.commit()
        
        text = f"🎉 Congratulations! You are now {tier_name.title()} tier!"
    else:
        text = f"❌ Insufficient coins. You need {tier_info['price']:,} coins but have {user.coins:,}."
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(text, reply_markup=reply_markup)

async def handle_spin_wheel(query, session, user):
    """Handle spin wheel game"""
    await query.answer()
    
    result = play_spin(session, user)
    
    if "error" in result:
        text = f"❌ {result['error']}"
    else:
        text = f"🎰 Spin Result!\n\n🪙 You won {result['amount']:,} coins!\n\n💰 New Balance: {result['new_balance']:,} coins"
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(text, reply_markup=reply_markup)

async def handle_coin_flip_menu(query):
    """Show coin flip betting interface"""
    await query.answer()
    
    text = (
        "🪙 Coin Flip Game\n\n"
        "Send a message with your bet:\n"
        "Format: `bet <amount> <heads/tails>`\n\n"
        "Example: `bet 1000 heads`"
    )
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(text, reply_markup=reply_markup)

async def handle_invest_menu(query):
    """Show investment options"""
    await query.answer()
    
    text = (
        "💰 Vault Investment\n\n"
        "Invest your coins in the vault for 7 days\n"
        "and earn based on your tier multiplier!\n\n"
        "Send: `invest <amount>`\n"
        "Example: `invest 5000`"
    )
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(text, reply_markup=reply_markup)

async def handle_vault_status(query, session, user):
    """Show user's vault investments"""
    await query.answer()
    
    vaults = session.query(VaultInvestment).filter_by(user_id=user.id, claimed=False).all()
    
    if not vaults:
        text = "🏦 No active vault investments."
    else:
        text = "🏦 Your Vault Investments:\n\n"
        for vault in vaults:
            unlock_date = vault.unlock_at.strftime('%Y-%m-%d %H:%M')
            text += f"💰 {vault.amount_coins:,} coins\n"
            text += f"📅 Unlocks: {unlock_date}\n"
            text += f"🔗 ID: {vault.id}\n\n"
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(text, reply_markup=reply_markup)

async def handle_tasks(query, session, user):
    """Show user tasks"""
    await query.answer()
    
    tasks = session.query(Task).filter_by(user_id=user.id).all()
    
    if not tasks:
        # Create default tasks
        default_tasks = [
            Task(user_id=user.id, name="Play 5 coin flips", progress=0, target=5, reward=500),
            Task(user_id=user.id, name="Refer 1 friend", progress=0, target=1, reward=1000),
            Task(user_id=user.id, name="Invest 10,000 coins", progress=0, target=10000, reward=2000)
        ]
        session.add_all(default_tasks)
        session.commit()
        tasks = default_tasks
    
    text = "📋 Your Tasks:\n\n"
    for task in tasks:
        status = "✅" if task.completed else "⏳"
        text += f"{status} {task.name}\n"
        text += f"Progress: {task.progress}/{task.target}\n"
        text += f"Reward: {task.reward:,} coins\n\n"
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(text, reply_markup=reply_markup)

async def handle_referral(query, user, context):
    """Show referral information"""
    await query.answer()
    
    bot_username = context.bot.username
    referral_link = f"https://t.me/{bot_username}?start={user.tg_id}"
    
    text = (
        f"👥 Referral Program\n\n"
        f"🔗 Your referral link:\n{referral_link}\n\n"
        f"💰 Earn 1,000 coins for each friend you refer!\n"
        f"🎁 Your friend also gets 1,000 coins!"
    )
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(text, reply_markup=reply_markup)

async def handle_withdraw_menu(query):
    """Show withdrawal options"""
    await query.answer()
    
    text = (
        f"💸 Withdrawal\n\n"
        f"Minimum withdrawal: {MIN_WITHDRAW_COINS:,} coins\n"
        f"Fee: {WITHDRAW_FEE_COINS:,} coins\n\n"
        f"Use /withdraw to start the process."
    )
    
    keyboard = [[InlineKeyboardButton("🔙 Back", callback_data="main_menu")]]
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    await query.edit_message_text(text, reply_markup=reply_markup)

async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle text messages for game commands"""
    text = update.message.text.lower().strip()
    session = get_session()
    
    try:
        user = get_or_create_user(session, update.effective_user)
        
        # Handle bet command
        bet_match = re.match(r'bet (\d+) (heads|tails)', text)
        if bet_match:
            amount = int(bet_match.group(1))
            choice = bet_match.group(2)
            
            result = play_coin_flip(session, user, amount, choice)
            
            if "error" in result:
                await update.message.reply_text(f"❌ {result['error']}")
            else:
                outcome = "won" if result['won'] else "lost"
                await update.message.reply_text(
                    f"🪙 Coin Flip Result!\n\n"
                    f"Your choice: {choice}\n"
                    f"Result: {result['result']}\n"
                    f"You {outcome}!\n"
                    f"Payout: {result['payout']:,} coins\n"
                    f"New balance: {result['new_balance']:,} coins"
                )
        
        # Handle invest command
        invest_match = re.match(r'invest (\d+)', text)
        if invest_match:
            amount = int(invest_match.group(1))
            
            result = process_vault_investment(session, user, amount)
            
            if "error" in result:
                await update.message.reply_text(f"❌ {result['error']}")
            else:
                await update.message.reply_text(
                    f"💰 Investment Successful!\n\n"
                    f"Amount: {amount:,} coins\n"
                    f"Unlock date: {result['unlock_date']}\n"
                    f"Expected return: {result['expected_return']:,} coins"
                )
        
    finally:
        session.close()

def setup_handlers(application):
    """Setup all bot handlers"""
    # Command handlers
    application.add_handler(CommandHandler("start", start_command))
    
    # Callback query handler
    application.add_handler(CallbackQueryHandler(button_callback))
    
    # Message handler for game commands
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
