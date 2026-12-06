#!/bin/zsh
# Mac backup for the GitHub Actions block-deals schedule (see ~/Library/LaunchAgents/com.gagan.blockdeals.plist).
# Runs every hour. --quick makes most runs a few seconds: they stop when NSE has no new date and the
# dashboard was already rebuilt today. Safe alongside GitHub: block_deals.py adds each date only once.
cd "$(dirname "$0")"
echo "=== $(date '+%Y-%m-%d %H:%M:%S %Z') ==="
# after waking from sleep Wi-Fi can take a while: wait up to 5 minutes for the network
for i in {1..30}; do
  /usr/bin/curl -s -m 10 -o /dev/null https://www.google.com && break
  sleep 10
done
/Library/Frameworks/Python.framework/Versions/3.14/bin/python3 block_deals.py --quick
echo "exit $?"
