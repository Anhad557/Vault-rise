import random
import logging
from datetime import datetime, timedelta
from database import VaultInvestment, Spin, CoinFlip, credit_user, debit_user
from config import TIERS

logger = logging.getLogger(__name__)

def play_spin(session, user):
    """Handle spin wheel game logic"""
    try:
        # Check if user already spun today
        now = datetime.utcnow()
        if user.last_spin_at and (now - user.last_spin_at) < timedelta(hours=24):
            time_left = timedelta(hours=24) - (now - user.last_spin_at)
            hours_left = int(time_left.total_seconds() // 3600)
            return {"error": f"You already used your daily spin. Try again in {hours_left} hours."}
        
        # Get spin range based on tier
        tier_info = TIERS[user.tier]
        spin_amount = random.randint(tier_info["spin_min"], tier_info["spin_max"])
        
        # Credit user and update last spin time
        credit_user(session, user, spin_amount, "daily spin reward")
        user.last_spin_at = now
        session.add(user)
        session.commit()
        
        # Record spin
        spin_record = Spin(user_id=user.id, amount=spin_amount)
        session.add(spin_record)
        session.commit()
        
        return {
            "amount": spin_amount,
            "new_balance": user.coins
        }
        
    except Exception as e:
        logger.error(f"Error in play_spin: {e}")
        return {"error": "An error occurred while spinning. Please try again."}

def play_coin_flip(session, user, bet_amount, choice):
    """Handle coin flip game logic"""
    try:
        # Validate bet amount
        if bet_amount <= 0:
            return {"error": "Bet amount must be positive."}
        
        if bet_amount > user.coins:
            return {"error": f"Insufficient coins. You have {user.coins:,} coins."}
        
        # Validate choice
        if choice not in ["heads", "tails"]:
            return {"error": "Choice must be 'heads' or 'tails'."}
        
        # Debit bet amount
        debit_user(session, user, bet_amount, "coin flip bet")
        
        # Determine result with slight house edge based on tier
        tier_info = TIERS[user.tier]
        house_edge = 100 - tier_info["flip_edge"]  # Convert edge to percentage
        
        # Generate random result with house edge
        rand_num = random.randint(1, 100)
        
        if rand_num <= tier_info["flip_edge"]:
            # Player wins
            result = choice
            won = True
            payout = bet_amount * 2  # Double the bet
        else:
            # Player loses
            result = "tails" if choice == "heads" else "heads"
            won = False
            payout = 0
        
        # Credit payout if won
        if won:
            credit_user(session, user, payout, "coin flip win")
        
        # Record flip
        flip_record = CoinFlip(
            user_id=user.id,
            bet_amount=bet_amount,
            choice=choice,
            result=result,
            won=won,
            payout=payout
        )
        session.add(flip_record)
        session.commit()
        
        return {
            "result": result,
            "won": won,
            "payout": payout,
            "new_balance": user.coins
        }
        
    except Exception as e:
        logger.error(f"Error in play_coin_flip: {e}")
        return {"error": "An error occurred during coin flip. Please try again."}

def process_vault_investment(session, user, amount):
    """Handle vault investment logic"""
    try:
        # Validate investment amount
        if amount <= 0:
            return {"error": "Investment amount must be positive."}
        
        if amount > user.coins:
            return {"error": f"Insufficient coins. You have {user.coins:,} coins."}
        
        # Check tier locker limits
        tier_info = TIERS[user.tier]
        current_week_start = datetime.utcnow() - timedelta(days=datetime.utcnow().weekday())
        
        weekly_investments = session.query(VaultInvestment).filter(
            VaultInvestment.user_id == user.id,
            VaultInvestment.created_at >= current_week_start
        ).count()
        
        if weekly_investments >= tier_info["lockers"]:
            return {"error": f"You've reached your weekly limit of {tier_info['lockers']} investments for {user.tier} tier."}
        
        # Debit investment amount
        debit_user(session, user, amount, "vault investment")
        
        # Calculate unlock date (7 days from now)
        unlock_date = datetime.utcnow() + timedelta(days=7)
        
        # Create vault investment record
        vault = VaultInvestment(
            user_id=user.id,
            amount_coins=amount,
            tier_at_invest=user.tier,
            unlock_at=unlock_date
        )
        session.add(vault)
        session.commit()
        
        # Calculate expected return
        multiplier = tier_info["mult"] / 10  # Convert from integer multiplier
        expected_return = int(amount * multiplier)
        
        return {
            "unlock_date": unlock_date.strftime('%Y-%m-%d %H:%M'),
            "expected_return": expected_return
        }
        
    except Exception as e:
        logger.error(f"Error in process_vault_investment: {e}")
        return {"error": "An error occurred during investment. Please try again."}

def process_vault_claims(session):
    """Process vault claims that are ready to unlock"""
    try:
        now = datetime.utcnow()
        ready_vaults = session.query(VaultInvestment).filter(
            VaultInvestment.unlock_at <= now,
            VaultInvestment.claimed == False
        ).all()
        
        for vault in ready_vaults:
            # Get user and tier info at time of investment
            from database import User
            user = session.query(User).filter_by(id=vault.user_id).first()
            if not user:
                continue
                
            tier_info = TIERS[vault.tier_at_invest]
            multiplier = tier_info["mult"] / 10
            payout = int(vault.amount_coins * multiplier)
            
            # Credit user with payout
            credit_user(session, user, payout, f"vault claim #{vault.id}")
            
            # Mark vault as claimed
            vault.claimed = True
            session.add(vault)
        
        session.commit()
        logger.info(f"Processed {len(ready_vaults)} vault claims")
        
    except Exception as e:
        logger.error(f"Error processing vault claims: {e}")

def update_task_progress(session, user, task_type, amount=1):
    """Update user task progress"""
    try:
        from database import Task
        
        task_mappings = {
            "coin_flip": "Play 5 coin flips",
            "referral": "Refer 1 friend",
            "invest": "Invest 10,000 coins"
        }
        
        task_name = task_mappings.get(task_type)
        if not task_name:
            return
        
        task = session.query(Task).filter_by(
            user_id=user.id,
            name=task_name,
            completed=False
        ).first()
        
        if task:
            if task_type == "invest":
                task.progress += amount
            else:
                task.progress += 1
            
            # Check if task is completed
            if task.progress >= task.target:
                task.completed = True
                credit_user(session, user, task.reward, f"task completion: {task.name}")
            
            session.add(task)
            session.commit()
            
    except Exception as e:
        logger.error(f"Error updating task progress: {e}")
