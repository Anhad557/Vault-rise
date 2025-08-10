import logging
import threading
import time
from datetime import datetime
from flask import Flask, jsonify
from database import get_session
from game_logic import process_vault_claims
from config import FLASK_HOST, FLASK_PORT

logger = logging.getLogger(__name__)

# Flask app for health checks
flask_app = Flask(__name__)

@flask_app.route("/health")
def health_check():
    """Health check endpoint for monitoring"""
    return jsonify({
        "status": "ok",
        "timestamp": datetime.utcnow().isoformat(),
        "service": "telegram_game_bot"
    })

@flask_app.route("/")
def root():
    """Root endpoint"""
    return jsonify({
        "message": "Telegram Game Bot API",
        "status": "running",
        "timestamp": datetime.utcnow().isoformat()
    })

def run_flask_app():
    """Run Flask app for health checks"""
    try:
        flask_app.run(host=FLASK_HOST, port=FLASK_PORT, debug=False)
    except Exception as e:
        logger.error(f"Flask app error: {e}")

def run_background_tasks():
    """Run background tasks like vault claim processing"""
    while True:
        try:
            session = get_session()
            process_vault_claims(session)
            session.close()
            
            # Sleep for 1 hour before next check
            time.sleep(3600)
            
        except Exception as e:
            logger.error(f"Background task error: {e}")
            time.sleep(60)  # Wait 1 minute before retry

def start_background_worker():
    """Start background worker thread"""
    worker_thread = threading.Thread(target=run_background_tasks)
    worker_thread.daemon = True
    worker_thread.start()
    logger.info("Background worker started")

def format_large_number(number):
    """Format large numbers with appropriate suffixes"""
    if number >= 1_000_000:
        return f"{number / 1_000_000:.1f}M"
    elif number >= 1_000:
        return f"{number / 1_000:.1f}K"
    else:
        return str(number)

def calculate_coin_value_usd(coins):
    """Calculate USD value of coins"""
    from config import COINS_PER_USD
    return coins / COINS_PER_USD

def calculate_coins_from_usd(usd_amount):
    """Calculate coins from USD amount"""
    from config import COINS_PER_USD
    return usd_amount * COINS_PER_USD

def validate_wallet_address(address, network):
    """Basic wallet address validation"""
    if network.upper() == "BEP20":
        return address.startswith("0x") and len(address) == 42
    elif network.upper() == "TRC20":
        return address.startswith("T") and len(address) == 34
    return False

def get_time_until_next_spin(last_spin_time):
    """Calculate time until next spin is available"""
    if not last_spin_time:
        return "Available now"
    
    from datetime import timedelta
    next_spin = last_spin_time + timedelta(hours=24)
    now = datetime.utcnow()
    
    if now >= next_spin:
        return "Available now"
    
    time_left = next_spin - now
    hours = int(time_left.total_seconds() // 3600)
    minutes = int((time_left.total_seconds() % 3600) // 60)
    
    if hours > 0:
        return f"{hours}h {minutes}m"
    else:
        return f"{minutes}m"

def log_user_action(user_id, action, details=None):
    """Log user actions for analytics"""
    try:
        log_entry = {
            "user_id": user_id,
            "action": action,
            "details": details,
            "timestamp": datetime.utcnow().isoformat()
        }
        logger.info(f"User action: {log_entry}")
    except Exception as e:
        logger.error(f"Failed to log user action: {e}")

def get_user_stats(session, user):
    """Get comprehensive user statistics"""
    from database import Spin, CoinFlip, VaultInvestment
    
    total_spins = session.query(Spin).filter_by(user_id=user.id).count()
    total_flips = session.query(CoinFlip).filter_by(user_id=user.id).count()
    total_investments = session.query(VaultInvestment).filter_by(user_id=user.id).count()
    
    flip_wins = session.query(CoinFlip).filter_by(user_id=user.id, won=True).count()
    flip_win_rate = (flip_wins / total_flips * 100) if total_flips > 0 else 0
    
    return {
        "total_spins": total_spins,
        "total_flips": total_flips,
        "total_investments": total_investments,
        "flip_win_rate": round(flip_win_rate, 1)
    }
