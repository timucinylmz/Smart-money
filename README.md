# Hyperliquid Smart Money Tracker

Read-only Hyperliquid trader activity monitor with Telegram alerts.

## First version
- Reads the public Hyperliquid leaderboard.
- Selects up to 100 wallets with positive monthly leaderboard PnL.
- Ranks by monthly PnL, then weekly PnL and monthly ROI.
- Checks public user fills every scheduled run.
- Establishes a baseline on first observation; old fills are not alerted.
- Sends alerts for opening fills and direction reversals (LONG / SHORT).
- Stores deduplication state in data/state.json.
- Does not place trades and does not require a Hyperliquid private key.

## Important limitations
- Leaderboard PnL is an initial screening signal, not proof of repeatable skill. It may not represent perpetual-only performance.
- A fill can be an increase or partial execution, not necessarily a completely new independent position.
- The public fills endpoint has bounded history; extremely high activity may require additional catch-up handling.
- GitHub scheduled workflows can be delayed. Every 15 minutes is a target cadence, not an exact-time guarantee.
- Public repositories expose source code. Never commit credentials or private keys.

## Setup
1. Create a Telegram bot with @BotFather and copy its token.
2. Send a message to the bot, then obtain your numeric chat ID.
3. In GitHub: Settings -> Secrets and variables -> Actions -> New repository secret:
   - TELEGRAM_BOT_TOKEN
   - TELEGRAM_CHAT_ID
4. Run Actions -> Hyperliquid Smart Money Tracker -> Run workflow once manually.
5. Check the run log. The first run establishes a baseline and should not send historical trade alerts.
6. To enable scheduled runs, add an Actions repository variable: ENABLE_SCHEDULE=true.

Scheduled runs are intentionally paused until ENABLE_SCHEDULE is set to true.

## Cost
This public repository uses standard GitHub-hosted Linux runners. Standard runners for public repositories are free under GitHub's published policy. Hyperliquid public API and Telegram Bot API are used without paid API subscriptions. No paid cloud server is created.

## Files
- tracker.py: monitoring logic
- .github/workflows/tracker.yml: scheduled workflow
- requirements.txt: Python dependency list
- data/state.json: persisted cursors and deduplication state
