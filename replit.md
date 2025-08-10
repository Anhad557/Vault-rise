# Overview

This is a Telegram gaming bot that provides users with a coin-based economy system featuring various games (spin wheel, coin flip), tier upgrades, vault investments, and cryptocurrency withdrawals. The bot implements a freemium model where users can purchase tier upgrades for enhanced game rewards and features.

# User Preferences

Preferred communication style: Simple, everyday language.

# System Architecture

## Core Architecture
- **Backend Framework**: Python-based Telegram bot using the `python-telegram-bot` library
- **Database**: SQLite with SQLAlchemy ORM for data persistence
- **Web Framework**: Flask for health check endpoints and monitoring
- **Deployment**: Designed for free hosting platforms with multi-threading support

## Database Design
- **User Management**: Comprehensive user profiles with tier system, coin balances, and referral tracking
- **Game Records**: Separate tables for tracking spins, coin flips, vault investments, and withdrawals
- **Admin System**: Event logging and administrative oversight capabilities
- **Transaction System**: Credit/debit operations with detailed transaction history

## Game Economy
- **Tier System**: Four-tier upgrade system (free, silver, gold, diamond) with escalating benefits
- **Currency**: Coin-based economy with USD conversion rate (1000 coins = $1)
- **Games**: 
  - Daily spin wheel with tier-based reward ranges
  - Coin flip betting with slight house edge
  - Vault investment system with time-locked returns
- **Monetization**: Tier purchases and withdrawal fees

## Security & Administration
- **Access Control**: Admin-only commands with ID verification
- **User Authorization**: Role-based permissions for different bot features
- **Transaction Safety**: Proper session management and error handling for financial operations

## Integration Points
- **Cryptocurrency**: Support for BEP20, TRC20, and Binance Pay withdrawals
- **Referral System**: Built-in user acquisition mechanism with bonus rewards
- **Monitoring**: Health check endpoints for uptime monitoring

# External Dependencies

## Core Dependencies
- **python-telegram-bot**: Telegram Bot API wrapper for user interactions
- **SQLAlchemy**: ORM for database operations and schema management
- **Flask**: Lightweight web server for health checks and monitoring endpoints

## Database
- **SQLite**: File-based database for development and small-scale deployment
- Note: Architecture supports easy migration to PostgreSQL for production scaling

## Cryptocurrency Infrastructure
- **BEP20 Network**: Binance Smart Chain wallet integration
- **TRC20 Network**: TRON network wallet support  
- **Binance Pay**: Direct Binance exchange integration for withdrawals

## Hosting Requirements
- **Environment Variables**: Bot token, admin credentials, and wallet addresses
- **Multi-threading**: Background task processing for vault claims and scheduled operations
- **Port Configuration**: Configurable Flask server for health monitoring