import logging
from datetime import datetime
from sqlalchemy import (create_engine, Column, Integer, String, DateTime, 
                       Boolean, ForeignKey, Text)
from sqlalchemy.orm import sessionmaker, declarative_base, relationship

logger = logging.getLogger(__name__)

# Database setup
Base = declarative_base()
engine = create_engine('sqlite:///data.db', connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)

class User(Base):
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True)
    tg_id = Column(Integer, unique=True, index=True, nullable=False)
    username = Column(String, nullable=True)
    first_name = Column(String, nullable=True)
    coins = Column(Integer, default=0)
    purchased_coins = Column(Integer, default=0)
    tier = Column(String, default="free")
    tier_bought_at = Column(DateTime, nullable=True)
    lockers_used = Column(Integer, default=0)
    last_spin_at = Column(DateTime, nullable=True)
    referral_code = Column(String, nullable=True)
    referred_by = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    
    # Relationships
    referrals = relationship("User", remote_side=[id])

class Order(Base):
    __tablename__ = "orders"
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    amount_coins = Column(Integer)
    usd_amount = Column(Integer)
    status = Column(String, default="PENDING")  # PENDING/APPROVED/REJECTED
    proof_file_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

class Withdrawal(Base):
    __tablename__ = "withdrawals"
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    amount_coins = Column(Integer)
    network = Column(String)  # TRC20/BEP20
    wallet = Column(String)
    status = Column(String, default="PENDING")  # PENDING/APPROVED/REJECTED
    created_at = Column(DateTime, default=datetime.utcnow)

class VaultInvestment(Base):
    __tablename__ = "vaults"
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    amount_coins = Column(Integer)
    tier_at_invest = Column(String)
    unlock_at = Column(DateTime)
    claimed = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)

class Spin(Base):
    __tablename__ = "spins"
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    amount = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)

class CoinFlip(Base):
    __tablename__ = "coin_flips"
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    bet_amount = Column(Integer)
    choice = Column(String)  # heads/tails
    result = Column(String)  # heads/tails
    won = Column(Boolean)
    payout = Column(Integer)
    created_at = Column(DateTime, default=datetime.utcnow)

class Task(Base):
    __tablename__ = "tasks"
    
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"))
    name = Column(String)
    progress = Column(Integer, default=0)
    target = Column(Integer, default=1)
    reward = Column(Integer, default=0)
    completed = Column(Boolean, default=False)

class AdminEvent(Base):
    __tablename__ = "admin_events"
    
    id = Column(Integer, primary_key=True)
    admin_id = Column(Integer)
    action = Column(String)
    target_user_id = Column(Integer, nullable=True)
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

def init_database():
    """Initialize database and create all tables"""
    try:
        Base.metadata.create_all(bind=engine)
        logger.info("Database initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")

def get_session():
    """Get database session"""
    return SessionLocal()

def get_or_create_user(session, tg_user):
    """Get existing user or create new one"""
    user = session.query(User).filter_by(tg_id=tg_user.id).first()
    if not user:
        user = User(
            tg_id=tg_user.id,
            username=tg_user.username,
            first_name=tg_user.first_name,
            referral_code=str(tg_user.id)
        )
        session.add(user)
        session.commit()
        logger.info(f"Created new user: {tg_user.id}")
    return user

def credit_user(session, user, amount, reason=""):
    """Add coins to user account"""
    user.coins += amount
    session.add(user)
    session.commit()
    logger.info(f"Credited {amount} coins to user {user.tg_id} ({reason})")

def debit_user(session, user, amount, reason=""):
    """Remove coins from user account"""
    if user.coins < amount:
        raise ValueError("Insufficient balance")
    user.coins -= amount
    session.add(user)
    session.commit()
    logger.info(f"Debited {amount} coins from user {user.tg_id} ({reason})")
