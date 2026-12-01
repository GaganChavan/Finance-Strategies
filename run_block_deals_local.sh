#!/bin/zsh
# Mac backup for the GitHub Actions block-deals schedule (see ~/Library/LaunchAgents/com.gagan.blockdeals.plist).
# Runs 19:30, 22:30 and 08:45 IST; if the Mac was asleep, macOS runs it once on wake.
# Safe alongside GitHub: block_deals.py adds each date only once.
cd "$(dirname "$0")"
echo "=== $(date '+%Y-%m-%d %H:%M:%S %Z') ==="
/Library/Frameworks/Python.framework/Versions/3.14/bin/python3 block_deals.py
echo "exit $?"
