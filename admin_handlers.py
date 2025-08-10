import logging
from telegram import Update
from telegram.ext import ContextTypes, CommandHandler, MessageHandler, filters
from database import (get_session, User, Order, Withdrawal, AdminEvent,
                     credit_user, debit_user)
from config import ADMIN_ID

logger = logging.getLogger(__name__)

async def admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show admin statistics"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Unauthorized")
        return
    
    session = get_session()
    try:
        # Get basic stats
        total_users = session.query(User).count()
        total_coins = session.query(User).with_entities(User.coins).all()
        total_coins_sum = sum([coins[0] for coins in total_coins])
        
        pending_orders = session.query(Order).filter_by(status="PENDING").count()
        pending_withdrawals = session.query(Withdrawal).filter_by(status="PENDING").count()
        
        stats_text = (
            f"📊 Admin Statistics\n\n"
            f"👥 Total Users: {total_users:,}\n"
            f"🪙 Total Coins in System: {total_coins_sum:,}\n"
            f"📦 Pending Orders: {pending_orders}\n"
            f"💸 Pending Withdrawals: {pending_withdrawals}"
        )
        
        await update.message.reply_text(stats_text)
        
        # Log admin action
        admin_event = AdminEvent(
            admin_id=update.effective_user.id,
            action="view_stats"
        )
        session.add(admin_event)
        session.commit()
        
    finally:
        session.close()

async def admin_user_info(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Get user information by Telegram ID"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Unauthorized")
        return
    
    if not context.args:
        await update.message.reply_text("Usage: /userinfo <telegram_id>")
        return
    
    session = get_session()
    try:
        tg_id = int(context.args[0])
        user = session.query(User).filter_by(tg_id=tg_id).first()
        
        if not user:
            await update.message.reply_text("❌ User not found")
            return
        
        user_info = (
            f"👤 User Information\n\n"
            f"🆔 Telegram ID: {user.tg_id}\n"
            f"📝 Username: @{user.username or 'N/A'}\n"
            f"👤 Name: {user.first_name or 'N/A'}\n"
            f"🪙 Coins: {user.coins:,}\n"
            f"🔒 Purchased Coins: {user.purchased_coins:,}\n"
            f"💎 Tier: {user.tier}\n"
            f"📅 Joined: {user.created_at.strftime('%Y-%m-%d %H:%M')}"
        )
        
        await update.message.reply_text(user_info)
        
        # Log admin action
        admin_event = AdminEvent(
            admin_id=update.effective_user.id,
            action="view_user_info",
            target_user_id=user.id,
            details=f"Viewed info for TG ID: {tg_id}"
        )
        session.add(admin_event)
        session.commit()
        
    except ValueError:
        await update.message.reply_text("❌ Invalid Telegram ID")
    finally:
        session.close()

async def admin_credit_coins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Credit coins to a user"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Unauthorized")
        return
    
    if len(context.args) < 2:
        await update.message.reply_text("Usage: /credit <telegram_id> <amount>")
        return
    
    session = get_session()
    try:
        tg_id = int(context.args[0])
        amount = int(context.args[1])
        
        user = session.query(User).filter_by(tg_id=tg_id).first()
        if not user:
            await update.message.reply_text("❌ User not found")
            return
        
        credit_user(session, user, amount, f"admin credit by {update.effective_user.id}")
        
        await update.message.reply_text(
            f"✅ Credited {amount:,} coins to user {tg_id}\n"
            f"New balance: {user.coins:,} coins"
        )
        
        # Log admin action
        admin_event = AdminEvent(
            admin_id=update.effective_user.id,
            action="credit_coins",
            target_user_id=user.id,
            details=f"Credited {amount} coins to TG ID: {tg_id}"
        )
        session.add(admin_event)
        session.commit()
        
    except ValueError:
        await update.message.reply_text("❌ Invalid parameters")
    finally:
        session.close()

async def admin_debit_coins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Debit coins from a user"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Unauthorized")
        return
    
    if len(context.args) < 2:
        await update.message.reply_text("Usage: /debit <telegram_id> <amount>")
        return
    
    session = get_session()
    try:
        tg_id = int(context.args[0])
        amount = int(context.args[1])
        
        user = session.query(User).filter_by(tg_id=tg_id).first()
        if not user:
            await update.message.reply_text("❌ User not found")
            return
        
        if user.coins < amount:
            await update.message.reply_text(f"❌ Insufficient balance. User has {user.coins:,} coins")
            return
        
        debit_user(session, user, amount, f"admin debit by {update.effective_user.id}")
        
        await update.message.reply_text(
            f"✅ Debited {amount:,} coins from user {tg_id}\n"
            f"New balance: {user.coins:,} coins"
        )
        
        # Log admin action
        admin_event = AdminEvent(
            admin_id=update.effective_user.id,
            action="debit_coins",
            target_user_id=user.id,
            details=f"Debited {amount} coins from TG ID: {tg_id}"
        )
        session.add(admin_event)
        session.commit()
        
    except ValueError:
        await update.message.reply_text("❌ Invalid parameters")
    finally:
        session.close()

async def admin_approve_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Approve a pending order"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Unauthorized")
        return
    
    if not context.args:
        await update.message.reply_text("Usage: /approve <order_id>")
        return
    
    session = get_session()
    try:
        order_id = int(context.args[0])
        order = session.query(Order).filter_by(id=order_id, status="PENDING").first()
        
        if not order:
            await update.message.reply_text("❌ Order not found or already processed")
            return
        
        user = session.query(User).filter_by(id=order.user_id).first()
        if not user:
            await update.message.reply_text("❌ User not found")
            return
        
        # Approve order and credit coins
        order.status = "APPROVED"
        credit_user(session, user, order.amount_coins, f"order #{order_id} approval")
        
        session.add(order)
        session.commit()
        
        await update.message.reply_text(
            f"✅ Order #{order_id} approved\n"
            f"Credited {order.amount_coins:,} coins to user {user.tg_id}"
        )
        
        # Log admin action
        admin_event = AdminEvent(
            admin_id=update.effective_user.id,
            action="approve_order",
            target_user_id=user.id,
            details=f"Approved order #{order_id} for {order.amount_coins} coins"
        )
        session.add(admin_event)
        session.commit()
        
    except ValueError:
        await update.message.reply_text("❌ Invalid order ID")
    finally:
        session.close()

async def admin_reject_order(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Reject a pending order"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Unauthorized")
        return
    
    if not context.args:
        await update.message.reply_text("Usage: /reject <order_id>")
        return
    
    session = get_session()
    try:
        order_id = int(context.args[0])
        order = session.query(Order).filter_by(id=order_id, status="PENDING").first()
        
        if not order:
            await update.message.reply_text("❌ Order not found or already processed")
            return
        
        user = session.query(User).filter_by(id=order.user_id).first()
        
        # Reject order
        order.status = "REJECTED"
        session.add(order)
        session.commit()
        
        await update.message.reply_text(f"✅ Order #{order_id} rejected")
        
        # Log admin action
        admin_event = AdminEvent(
            admin_id=update.effective_user.id,
            action="reject_order",
            target_user_id=user.id if user else None,
            details=f"Rejected order #{order_id}"
        )
        session.add(admin_event)
        session.commit()
        
    except ValueError:
        await update.message.reply_text("❌ Invalid order ID")
    finally:
        session.close()

async def admin_pending_orders(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """List pending orders"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Unauthorized")
        return
    
    session = get_session()
    try:
        orders = session.query(Order).filter_by(status="PENDING").limit(10).all()
        
        if not orders:
            await update.message.reply_text("📦 No pending orders")
            return
        
        text = "📦 Pending Orders:\n\n"
        for order in orders:
            user = session.query(User).filter_by(id=order.user_id).first()
            text += (
                f"🆔 Order #{order.id}\n"
                f"👤 User: {user.tg_id if user else 'Unknown'}\n"
                f"💰 Amount: ${order.usd_amount} → {order.amount_coins:,} coins\n"
                f"📅 Date: {order.created_at.strftime('%Y-%m-%d %H:%M')}\n\n"
            )
        
        await update.message.reply_text(text)
        
    finally:
        session.close()

async def admin_pending_withdrawals(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """List pending withdrawals"""
    if update.effective_user.id != ADMIN_ID:
        await update.message.reply_text("❌ Unauthorized")
        return
    
    session = get_session()
    try:
        withdrawals = session.query(Withdrawal).filter_by(status="PENDING").limit(10).all()
        
        if not withdrawals:
            await update.message.reply_text("💸 No pending withdrawals")
            return
        
        text = "💸 Pending Withdrawals:\n\n"
        for withdrawal in withdrawals:
            user = session.query(User).filter_by(id=withdrawal.user_id).first()
            text += (
                f"🆔 Withdrawal #{withdrawal.id}\n"
                f"👤 User: {user.tg_id if user else 'Unknown'}\n"
                f"💰 Amount: {withdrawal.amount_coins:,} coins\n"
                f"🌐 Network: {withdrawal.network}\n"
                f"💳 Wallet: {withdrawal.wallet}\n"
                f"📅 Date: {withdrawal.created_at.strftime('%Y-%m-%d %H:%M')}\n\n"
            )
        
        await update.message.reply_text(text)
        
    finally:
        session.close()

def setup_admin_handlers(application):
    """Setup admin command handlers"""
    application.add_handler(CommandHandler("stats", admin_stats))
    application.add_handler(CommandHandler("userinfo", admin_user_info))
    application.add_handler(CommandHandler("credit", admin_credit_coins))
    application.add_handler(CommandHandler("debit", admin_debit_coins))
    application.add_handler(CommandHandler("approve", admin_approve_order))
    application.add_handler(CommandHandler("reject", admin_reject_order))
    application.add_handler(CommandHandler("orders", admin_pending_orders))
    application.add_handler(CommandHandler("withdrawals", admin_pending_withdrawals))
