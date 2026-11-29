"""
NIFTY 500 WEEKLY MACD SCANNER — what this script does
======================================================
WHAT IT DOES (in one paragraph)
  Every weekend run, it scans all Nifty 500 stocks listed in column B of the
  "NSE 500" tab and writes, per stock: price, returns, volatility, % from ATH,
  weekly MACD (12,24,3) signal, swing structure (HH/HL), a plain Action
  (BUY / WATCH / AVOID / EXIT…) and a Data check. Prices come from NSE's
  official data (via nse_data.py) and every value is cross-checked against
  Yahoo Finance. Signal scanner only — it does NOT place trades.
  Indian-market twin of us500.py (same signal logic, kept as a separate copy).

HOW TO RUN
  python3 nifty500.py                 normal weekly run (Saturday/Sunday is ideal)
  python3 nifty500.py --mcap          also force a market-cap + Rank refresh
  N500_LIMIT=10 python3 nifty500.py   test on the first 10 stocks only

FLOW
  1. Read tickers from column B; compare with NSE's official Nifty 500 list
  2. Bring the local NSE price copy up to date (nse_data.py) — ~15 s weekly
  3. Download Yahoo prices in batches of 50 (missing ticker → individual retry)
  4. Per stock: compute every column from NSE AND from Yahoo, write NSE's value,
     and put the agreement result in column P
  5. Write each batch to the sheet (rate-limit errors → wait 15/30/45/60s, retry)
  6. Read the sheet back and confirm it holds exactly what was computed
  7. Monthly: refresh market cap + Rank; always: update the status box Q1:R6

COLUMNS WRITTEN
  A  Rank             by market cap, 1 = largest (rows are not re-sorted)
  E  Market Cap (₹ Cr) Yahoo market cap ÷ 1 crore
  F  Price (₹)         latest daily close
  G  1-Day Change %    latest daily close vs previous daily close
  H  1 year returns   % change, latest close vs ~365 days ago
  I  Daily volatility std dev of daily % returns, last 1 year
                      (single-day moves >50% ignored as split noise)
  J  Weekly Returns   last completed week, Fri close vs prior Fri
  K  % from ATH       latest close vs highest-ever intraday high
                      (0 = at all-time high, -25 = 25% below it)
  L  Weekly MACD      histogram = MACD line − signal line
  M  MACD Signal      label below
  N  Higher Highs     weekly swing-structure label
  O  Action           combined decision from M + N (see bottom)
  P  Data check       NSE vs Yahoo agreement for this row (see DATA SOURCES)

DATA SOURCES — NSE official data first, Yahoo as the independent check (nse_data.py)
  • Every column F:O is computed TWICE, from NSE and from Yahoo, with identical code
  • Prices: adjusted for splits/bonuses, NOT dividends (same basis as NSE and broker charts)
  • NSE value is written; column P says whether Yahoo agrees:
      ✅ NSE ✓ Yahoo            both agree within tolerance
      ✅ NSE · <explanation>    differ for a known, harmless reason (e.g. Yahoo pre-adjusted a bonus)
      ⚠️ <column> NSE vs Yahoo  real disagreement — NSE (official) value written; check before acting
      ℹ️ Yahoo used / only      NSE unusable for this stock: demerger in the window (NSE gives no
                                adjustment), bond rows mixed into NSE history (PFC, IRFC, REC…),
                                or not on NSE yet. ℹ️ NSE only = Yahoo has no data (e.g. BAGMANE)
  • % from ATH: higher of NSE's 3-year high and Yahoo's full-history high (Yahoo bad prints
    above 1.75× surrounding closes ignored — e.g. IOC/CANBK/CESC 2005 spikes)
  • Local NSE copy: data/nse_cache.pkl (git-ignored). First run ~5–6 min, weekly runs ~1.5 min
  • After writing, the sheet is read back and compared with what was computed (status R5)
  • NSE unreachable → Yahoo is used for every stock and the run still completes

AUTOMATIC — nothing to remember, just run `python3 nifty500.py` every week
  • Market cap (E) + Rank (A): refreshed automatically on the first run of each
    new calendar month (date kept in the sheet, cell R2). Other runs keep the
    existing values. Force one any time: `python3 nifty500.py --mcap`
    If a lookup fails, the old market cap is kept (listed in R2).
  • Index changes: every run downloads NSE's official Nifty 500 list and
    compares it with column B. Result is shown in the terminal (big banner at
    the end if it changed) and in the sheet, cell R3.
  • Status box Q1:R6 — market-cap refresh, list check, last run, data check, NSE data date.
  • Test mode: `N500_LIMIT=10 python3 nifty500.py` → first 10 stocks only

TICKER LIST
  • Column B holds NSE symbols (RELIANCE, M&M, BAJAJ-AUTO); ".NS" is added here
  • Source: archives.nseindia.com/content/indices/ind_nifty500list.csv
  • NSE rebalances the index in March and September — refresh the list then
  • Completed week = Friday NSE close (3:30 pm IST); run Friday evening or later

MACD SETUP
  • Weekly bars, Friday close; current unfinished week excluded
  • MACD line   = EMA(12) − EMA(24) of weekly close
  • Signal line = EMA(3) of MACD line
  • Histogram   = MACD line − Signal line
  • Uses the last 3 years of data; needs ≥ 27 weekly bars, else
    "Insufficient Data"

ENTRY / EXIT RULES (column M)
  ENTRY  "Strong Buy"     histogram turned positive THIS week (week 1)
  HOLD   "Green N weeks"  histogram positive N weeks in a row
  EXIT   "Strong Sell"    histogram turned negative THIS week (week 1)
  AVOID  "Red N weeks"    histogram negative N weeks in a row
  • Streak counted backwards from latest week, capped at 52+
  • Labels assigned

HIGHER HIGHS FILTER (column N)
  • Weekly bars, last 52 completed weeks; settings
  • A swing counts as higher/lower only if it differs by more than 1%
  • Swing high = weekly high above 2 weeks before & not beaten 2 weeks after
  • Swing low  = weekly low  below 2 weeks before & not broken 2 weeks after
  • Swings are forced to alternate H/L/H/L: if two swing highs have no swing
    low between them, the lowest weekly low between them is used (and vice versa)
  • "Uptrend: HH+HL"       last swing high > previous AND last swing low > previous
  • "Downtrend: LH+LL"     lower swing high AND lower swing low
  • "Expanding: HH+LL"     higher swing high but lower swing low
  • "Contracting: LH+HL"   lower swing high but higher swing low
  • "Higher Highs only" / "Higher Lows only" / "Lower Highs only" / "Lower Lows only"
                           one side moved >1%, the other stayed within ±1%
  • "Sideways"             both sides within ±1% of the previous swing
  • "+ Breakout"           latest weekly close above the last swing high
  • "+ Breakdown"          latest weekly close below the last swing low (structure broken)
  • Suggested combo: MACD "Strong Buy" + "Uptrend: HH+HL" WITHOUT "+ Breakdown"

ACTION (column O) — combines M (timing) + N (trend), first matching rule wins
  • "EXIT / AVOID"  structure has "+ Breakdown" (close below last swing low)
  • "EXIT"          MACD "Strong Sell"
  • "BUY"           Uptrend: HH+HL + MACD "Strong Buy"
  • "BUY (late)"    Uptrend: HH+HL + MACD Green 2–4 weeks
  • "HOLD"          Uptrend: HH+HL + MACD Green 5+ weeks
  • "WAIT"          Uptrend: HH+HL + MACD Red (pullback)
  • "WATCH"         Downtrend + Breakout + MACD green (reversal attempt), or
                    mixed structure with MACD green
  • "EARLY BUY"     mixed structure + Breakout + MACD "Strong Buy" (small size)
  • "AVOID"         Downtrend without breakout, or mixed structure + MACD red
"""

import yfinance as yf
import pandas as pd
from google.oauth2.service_account import Credentials
import gspread
import gspread.utils
from datetime import date, timedelta
from gspread.exceptions import APIError
import time
import os
import sys
import csv
import io
import urllib.request
import ssl

import nse_data   # NSE official data layer (same folder)

# ── Config ─────────────────────────────────────────────────────────────────────
CREDS_PATH = r'/Users/gagankumarchavan/Documents/API Cred/noble-aquifer-437514-k4-a50658fe7247.json'
SPREADSHEET_KEY = "1eK9hzfu6LvIhWCg1D1tVN5YOnYtTwJGJ5B451TjNqek"
WORKSHEET_NAME = "NSE 500"

HEADER_ROW = 1
START_ROW = 2
COL_RANK = 1         # A  Rank by market cap
COL_SYMBOL = 2       # B  (Ticker — NSE symbol)
COL_MCAP = 5         # E  Market Cap (₹ Cr)
COL_PRICE = 6        # F  Price (₹)
COL_DAY_CHG = 7      # G  1-Day Change %

COL_1Y_RETURN = 8    # H  1 year returns
COL_VOLATILITY = 9   # I  Daily volatility
COL_WEEKLY_RET = 10  # J  Weekly Returns
COL_ATH = 11         # K  % from ATH
COL_MACD_DIFF = 12   # L  Weekly MACD
COL_SIGNAL = 13      # M  MACD Signal
COL_HH = 14          # N  Higher Highs (swing-structure filter)
COL_ACTION = 15      # O  Action (combines M + N into one decision)
COL_CHECK = 16       # P  Data check (NSE vs Yahoo)
# E:P must stay contiguous — one row is written as a single 12-cell range

ATH_SPIKE = 1.75     # Yahoo daily high > 1.75× surrounding closes = bad print, ignored for ATH
# NSE-vs-Yahoo tolerances: (kind, tolerance). 'abs' = absolute units, 'rel' = fraction
CHECK_TOL = {
    'price': ('rel', 0.001), 'chg': ('abs', 0.05), 'r1y': ('abs', 0.2), 'rvol': ('rel', 0.03),
    'rwk': ('abs', 0.1), 'rath': ('abs', 0.2), 'rmacd': ('macd', 0.01),
    'rsig': ('eq', None), 'rhh': ('eq', None), 'act': ('eq', None),
}
CHECK_NAMES = {'price': 'Price', 'chg': '1-Day', 'r1y': '1Y', 'rvol': 'Vol', 'rwk': 'Week',
               'rath': 'ATH', 'rmacd': 'MACD', 'rsig': 'Signal', 'rhh': 'Structure', 'act': 'Action'}

MACD_FAST = 12
MACD_SLOW = 24
MACD_SIG = 3
MAX_WEEKS = 52

PIVOT_WINDOW = 2          # a swing high/low must beat 2 weekly bars on each side
HH_LOOKBACK_WEEKS = 52    # look for swing points within the last 52 completed weeks
HH_TOLERANCE = 0.01       # swing must be >1% above/below the previous one to count

BATCH_SIZE = 50               # tickers per yfinance batch call (500 stocks → 10 batches)
SLEEP_BETWEEN_BATCHES = 3.0   # seconds between batch downloads
SLEEP_INDIVIDUAL = 2.0        # seconds before an individual retry download
MAX_RETRIES = 3               # retry attempts per individual ticker
TEST_LIMIT = int(os.environ.get('N500_LIMIT', '0'))   # >0 → only first N stocks, no market-cap refresh
FORCE_MCAP = '--mcap' in sys.argv                     # force a market-cap + Rank refresh this run

NSE_LIST_URL = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
# Status box in the sheet (Q:R) — the script keeps it up to date, nothing to remember
STATUS_LABEL_COL = 17   # Q
STATUS_VALUE_COL = 18   # R
STATUS_ROWS = {'mcap': 2, 'index': 3, 'run': 4, 'check': 5, 'nse': 6}   # row 1 is the box title
WRITE_MAX_RETRIES = 5         # retries if Google Sheets returns a rate-limit / server error


def get_yf_ticker(symbol):
    """NSE symbol → Yahoo ticker (RELIANCE → RELIANCE.NS). Symbols like M&M work as-is."""
    s = symbol.strip().upper()
    return s if s.endswith(('.NS', '.BO')) else s + '.NS'


def price_and_change(closes):
    """(latest close, 1-day change %) from the daily data already downloaded."""
    price = chg = ''
    if closes is not None and len(closes):
        price = round(float(closes.iloc[-1]), 2)
        if len(closes) >= 2 and float(closes.iloc[-2]) > 0:
            chg = round((float(closes.iloc[-1]) / float(closes.iloc[-2]) - 1) * 100, 2)
    return price, chg


def fetch_mcap(ticker):
    """Market cap in ₹ crore, or None. One Yahoo request per stock, so retried gently."""
    for attempt in range(3):
        try:
            mc = yf.Ticker(ticker).fast_info['market_cap']
            return round(float(mc) / 1e7) if mc else None   # rupees → crore
        except Exception:
            time.sleep(2 * (attempt + 1))
    return None


def to_number(v):
    try:
        return float(str(v).replace(',', ''))
    except (TypeError, ValueError):
        return None


def check_nse_list(sheet_symbols):
    """Compare column B with NSE's official Nifty 500 list. Returns a one-line status."""
    today_s = date.today().isoformat()
    try:
        req = urllib.request.Request(NSE_LIST_URL, headers={'User-Agent': 'Mozilla/5.0'})
        try:
            import certifi                     # macOS python.org builds ship without CA certs
            ctx = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            ctx = ssl.create_default_context()
        text = urllib.request.urlopen(req, timeout=30, context=ctx).read().decode('utf-8-sig')
        nse = {r['Symbol'].strip().upper() for r in csv.DictReader(io.StringIO(text)) if r.get('Symbol')}
    except Exception as e:
        return False, f"⚠️ Could not reach NSE to check the list ({today_s}): {e}"
    if len(nse) < 400:
        return False, f"⚠️ NSE list looked incomplete ({len(nse)} symbols) — not compared ({today_s})"
    mine = {x.strip().upper() for x in sheet_symbols}
    added, removed = sorted(nse - mine), sorted(mine - nse)
    if not added and not removed:
        return False, f"✅ In sync with NSE Nifty 500 ({len(nse)} stocks) — checked {today_s}"
    return True, (f"⚠️ NIFTY 500 LIST CHANGED (checked {today_s}) — "
                  f"added {len(added)}: {', '.join(added) or '-'} | "
                  f"removed {len(removed)}: {', '.join(removed) or '-'} — update column B")


def extract_price_col(df, ticker):
    if isinstance(df.columns, pd.MultiIndex):
        for label in ['Adj Close', 'Close']:
            if (label, ticker) in df.columns:
                return (label, ticker)
        return None
    for label in ['Adj Close', 'Close']:
        if label in df.columns:
            return label
    return None


def last_completed_friday():
    """Most recent Friday whose market session is fully closed."""
    today = date.today()
    days_back = (today.weekday() - 4) % 7
    if days_back == 0:   # today IS Friday — session may still be open
        days_back = 7
    return today - timedelta(days=days_back)


def download_individual(ticker, symbol):
    """Download a single ticker with exponential backoff retry."""
    for attempt in range(MAX_RETRIES):
        try:
            df = yf.download(ticker, period="max", interval="1d", progress=False, auto_adjust=False)
            if not df.empty:
                return df
            print(f"  ⚠️  {symbol} ({ticker}): empty response")
            return pd.DataFrame()
        except Exception as e:
            wait = 2 ** (attempt + 1)   # 2s, 4s, 8s
            if attempt < MAX_RETRIES - 1:
                print(f"  ↩️  {symbol} retry {attempt + 1}/{MAX_RETRIES - 1} in {wait}s — {e}")
                time.sleep(wait)
            else:
                print(f"  ❌ {symbol}: all retries exhausted — {e}")
    return pd.DataFrame()


def _col(df, label, ticker, multi):
    """Return a clean Series for one OHLC field, or None."""
    key = (label, ticker) if multi else label
    if key not in df.columns:
        return None
    col = df[key]
    if isinstance(col, pd.DataFrame):   # single-ticker download can still be MultiIndex
        col = col.iloc[:, 0]
    col = col.dropna()
    return col if len(col) > 0 else None


def _split(df, ticker, multi):
    """
    (close, high, low, close) adjusted for splits/bonuses but NOT dividends — the same
    basis as NSE and broker charts. Yahoo's NSE-holiday placeholder rows (volume 0) dropped.
    """
    close = _col(df, 'Close', ticker, multi)
    high, low = _col(df, 'High', ticker, multi), _col(df, 'Low', ticker, multi)
    vol = _col(df, 'Volume', ticker, multi)
    if close is None:
        return None, None, None, None
    if vol is not None:
        dead = vol[vol == 0].index
        close, high, low = (x[~x.index.isin(dead)] if x is not None else None for x in (close, high, low))
    return close, high, low, close


def get_price_data(batch_df, ticker, batch_tickers, symbol):
    """Use the batch result when valid; fall back to an individual download."""
    if not batch_df.empty:
        multi = isinstance(batch_df.columns, pd.MultiIndex) and len(batch_tickers) > 1
        if not multi and isinstance(batch_df.columns, pd.MultiIndex):
            multi = (('Close', ticker) in batch_df.columns)
        adj, high, low, close = _split(batch_df, ticker, multi)
        if adj is not None:
            return adj, high, low, close

    print(f"  ↩️  {symbol} ({ticker}): not in batch, downloading individually...")
    time.sleep(SLEEP_INDIVIDUAL)
    ind_df = download_individual(ticker, symbol)
    if ind_df.empty:
        return None, None, None, None
    multi = isinstance(ind_df.columns, pd.MultiIndex) and ('Close', ticker) in ind_df.columns
    return _split(ind_df, ticker, multi)


def higher_highs_status(highs, lows, closes, completed_fri):
    """
    Swing-structure filter on completed weekly bars (classic Dow-theory definition).
      Swing high = weekly high above the 2 weeks before it and not exceeded by the 2 weeks after.
      Swing low  = weekly low below the 2 weeks before it and not undercut by the 2 weeks after.
      HH = latest swing high >1% above the previous one; HL = latest swing low >1% above the previous one.
      "+ Breakout" = latest weekly close is above the latest swing high (a new HH is forming,
      not yet confirmed because a swing needs 2 more weeks to be confirmed).
    """
    if highs is None or lows is None or closes is None:
        return 'Insufficient Data'
    wh = highs.resample('W-FRI').max().dropna()
    wl = lows.resample('W-FRI').min().dropna()
    wc = closes.resample('W-FRI').last().dropna()
    wh = wh[wh.index.date <= completed_fri].iloc[-HH_LOOKBACK_WEEKS:].values
    wl = wl[wl.index.date <= completed_fri].iloc[-HH_LOOKBACK_WEEKS:].values
    wc = wc[wc.index.date <= completed_fri]
    k = PIVOT_WINDOW

    # Raw pivot candidates: (bar index, 'H'/'L', price)
    is_ph = {i for i in range(k, len(wh) - k)
             if wh[i] > wh[i - k:i].max() and wh[i] >= wh[i + 1:i + k + 1].max()}
    is_pl = {i for i in range(k, len(wl) - k)
             if wl[i] < wl[i - k:i].min() and wl[i] <= wl[i + 1:i + k + 1].min()}

    # Build a strictly alternating H/L sequence (as a chart reader would): between two
    # swing highs there is always a swing low (the lowest low between them), and vice versa.
    seq = []
    for i in sorted(is_ph | is_pl):
        if i in is_ph and i in is_pl:          # outside week — use only the side that alternates
            kinds = ['L'] if seq and seq[-1][1] == 'H' else ['H']
        else:
            kinds = ['H'] if i in is_ph else ['L']
        for kind in kinds:
            price = wh[i] if kind == 'H' else wl[i]
            if seq and seq[-1][0] == i:
                continue
            if seq and seq[-1][1] == kind:
                j0 = seq[-1][0]
                if i - j0 > 1:                  # insert the missing opposite swing in between
                    if kind == 'H':
                        j = j0 + 1 + int(wl[j0 + 1:i].argmin())
                        seq.append((j, 'L', wl[j]))
                    else:
                        j = j0 + 1 + int(wh[j0 + 1:i].argmax())
                        seq.append((j, 'H', wh[j]))
                    seq.append((i, kind, price))
                elif (kind == 'H' and price > seq[-1][2]) or (kind == 'L' and price < seq[-1][2]):
                    seq[-1] = (i, kind, price)  # adjacent bars: keep the more extreme one
            else:
                seq.append((i, kind, price))

    swing_highs = [p for _, t, p in seq if t == 'H']
    swing_lows = [p for _, t, p in seq if t == 'L']
    if len(swing_highs) < 2 or len(swing_lows) < 2 or wc.empty:
        return 'Insufficient Data'

    tol = HH_TOLERANCE
    hh = swing_highs[-1] > swing_highs[-2] * (1 + tol)   # higher high
    lh = swing_highs[-1] < swing_highs[-2] * (1 - tol)   # lower high
    hl = swing_lows[-1] > swing_lows[-2] * (1 + tol)     # higher low
    ll = swing_lows[-1] < swing_lows[-2] * (1 - tol)     # lower low
    if hh and hl:
        label = 'Uptrend: HH+HL'
    elif lh and ll:
        label = 'Downtrend: LH+LL'
    elif hh and ll:
        label = 'Expanding: HH+LL'
    elif lh and hl:
        label = 'Contracting: LH+HL'
    elif hh:
        label = 'Higher Highs only'
    elif hl:
        label = 'Higher Lows only'
    elif lh:
        label = 'Lower Highs only'
    elif ll:
        label = 'Lower Lows only'
    else:
        label = 'Sideways'

    last_close = float(wc.iloc[-1])
    if last_close > swing_highs[-1]:
        label += ' + Breakout'        # closed above the last confirmed swing high
    elif last_close < swing_lows[-1]:
        label += ' + Breakdown'       # closed below the last confirmed swing low — structure broken
    return label


def action_status(rsig, rhh):
    """
    Combine MACD signal (column M = timing) with swing structure (column N = trend)
    into one plain action. Rules are checked top to bottom; the first match wins.
    """
    if not rsig or not rhh or 'Insufficient' in rsig or 'Insufficient' in rhh:
        return 'NO DATA'

    uptrend = rhh.startswith('Uptrend')
    downtrend = rhh.startswith('Downtrend')
    breakout = 'Breakout' in rhh
    breakdown = 'Breakdown' in rhh
    strong_buy = rsig == 'Strong Buy'
    strong_sell = rsig == 'Strong Sell'
    green = rsig.startswith('Green')
    green_weeks = 0
    if green:
        try:
            green_weeks = int(rsig.split()[1].rstrip('+'))
        except (IndexError, ValueError):
            green_weeks = 99

    # 1. Exits / hard avoids
    if breakdown:
        return 'EXIT / AVOID – broke last swing low'
    if strong_sell:
        return 'EXIT – momentum turned down'

    # 2. Confirmed uptrend
    if uptrend:
        if strong_buy:
            return 'BUY – uptrend + fresh MACD cross'
        if green and green_weeks <= 4:
            return 'BUY (late entry) – uptrend, momentum up'
        if green:
            return 'HOLD – uptrend, extended move'
        return 'WAIT – pullback in uptrend'          # red weeks

    # 3. Confirmed downtrend
    if downtrend:
        if breakout and (strong_buy or green):
            return 'WATCH – reversal attempt, not confirmed'
        return 'AVOID – downtrend'

    # 4. Mixed / transitional structures
    if breakout and strong_buy:
        return 'EARLY BUY – small size, trend not confirmed'
    if strong_buy or green:
        return 'WATCH – momentum up, no trend yet'
    return 'AVOID – no trend, momentum down'


def compute_metrics(prices_all, highs, lows, closes, completed_fri):
    """Return (1y_ret%, daily_vol%, weekly_ret%, pct_from_ath%, macd_diff, signal, hh_status)."""
    r1y = rvol = rwk = rath = rmacd = rsig = ''
    rhh = higher_highs_status(highs, lows, closes, completed_fri)
    last_date = prices_all.index.max()

    # % from All-Time High — highest split-adjusted intraday High over full history
    # vs latest Close (same split-adjusted basis). 0 = at ATH, -25 = 25% below ATH.
    if highs is not None and closes is not None and len(highs) and len(closes):
        ath = float(highs.max())
        if ath > 0:
            rath = round((float(closes.iloc[-1]) / ath - 1) * 100, 2)

    # Weekly Return — last completed week (Friday close vs previous Friday close),
    # same week boundary the MACD uses
    weekly_all = prices_all.resample('W-FRI').last().dropna()
    weekly_all = weekly_all[weekly_all.index.date <= completed_fri]
    if len(weekly_all) >= 2:
        rwk = round((float(weekly_all.iloc[-1]) / float(weekly_all.iloc[-2]) - 1) * 100, 2)

    # Everything below uses the last 3 years only, so 1Y / volatility / MACD
    # values are identical to the previous version of this script
    prices = prices_all[prices_all.index >= last_date - pd.DateOffset(years=3)]

    # 1-Year Return
    year_ago = last_date - pd.Timedelta(days=365)
    idx = prices.index.get_indexer([year_ago], method='nearest')[0]
    if idx >= 0:
        ret = float(prices.iloc[-1]) / float(prices.iloc[idx]) - 1
        r1y = round(ret * 100, 2)

    # Daily Volatility (1 year) — ignore >50% single-day moves (split artefacts)
    prices_1y = prices[prices.index >= year_ago]
    if len(prices_1y) > 1:
        daily_rets = prices_1y.pct_change().dropna()
        daily_rets = daily_rets[daily_rets.abs() <= 0.50]
        if len(daily_rets) > 1:
            rvol = round(float(daily_rets.std()) * 100, 4)

    # Weekly MACD (12, 24, 3) — completed weeks only
    weekly = prices.resample('W-FRI').last().dropna()
    weekly = weekly[weekly.index.date <= completed_fri]

    if len(weekly) < MACD_SLOW + MACD_SIG:
        rsig = 'Insufficient Data'
    else:
        ema_fast = weekly.ewm(span=MACD_FAST, adjust=False).mean()
        ema_slow = weekly.ewm(span=MACD_SLOW, adjust=False).mean()
        macd_line = ema_fast - ema_slow
        signal_line = macd_line.ewm(span=MACD_SIG, adjust=False).mean()
        diff = macd_line - signal_line

        current_diff = float(diff.iloc[-1])
        rmacd = round(current_diff, 4)
        is_bullish = current_diff > 0

        weeks = 0
        for j in range(len(diff) - 1, -1, -1):
            val = float(diff.iloc[j])
            if (is_bullish and val > 0) or (not is_bullish and val <= 0):
                weeks += 1
            else:
                break
            if weeks >= MAX_WEEKS:
                break

        w_str = f"{weeks}+" if weeks >= MAX_WEEKS else str(weeks)
        if is_bullish:
            rsig = "Strong Buy" if weeks == 1 else f"Green {w_str} weeks"
        else:
            rsig = "Strong Sell" if weeks == 1 else f"Red {w_str} weeks"

    return r1y, rvol, rwk, rath, rmacd, rsig, rhh


def robust_ath_high(highs, closes):
    """(highest daily high, its date), ignoring bad prints: a high more than ATH_SPIKE×
    the median close of the surrounding ~21 trading days (e.g. Yahoo's 2005 IOC/CANBK spikes)."""
    if highs is None or closes is None or not len(highs):
        return None, None
    med = closes.rolling(21, center=True, min_periods=5).median().reindex(highs.index)
    ok = highs[(highs <= ATH_SPIKE * med) | med.isna()]
    if ok.empty:
        return None, None
    return float(ok.max()), ok.idxmax()


def metrics_from(closes, highs, lows, ath_high, completed_fri):
    """All sheet columns F:O from one price source, as a dict."""
    r1y, rvol, rwk, _, rmacd, rsig, rhh = compute_metrics(closes, highs, lows, closes, completed_fri)
    price, chg = price_and_change(closes)
    rath = round((float(closes.iloc[-1]) / ath_high - 1) * 100, 2) if ath_high else ''
    return {'price': price, 'chg': chg, 'r1y': r1y, 'rvol': rvol, 'rwk': rwk, 'rath': rath,
            'rmacd': rmacd, 'rsig': rsig, 'rhh': rhh, 'act': action_status(rsig, rhh)}


def compare_sources(a, b, skip=()):
    """Differences between NSE (a) and Yahoo (b) beyond CHECK_TOL, as short strings."""
    diffs = []
    price = to_number(a.get('price')) or 0
    for k, (kind, tol) in CHECK_TOL.items():
        if k in skip:
            continue
        va, vb = a.get(k, ''), b.get(k, '')
        if va == '' and vb == '':
            continue
        if kind == 'eq':
            if str(va) != str(vb):
                diffs.append(f"{CHECK_NAMES[k]} {va or '–'} vs {vb or '–'}")
            continue
        na, nb = to_number(va), to_number(vb)
        if na is None or nb is None:
            diffs.append(f"{CHECK_NAMES[k]} {va or '–'} vs {vb or '–'}")
            continue
        if kind == 'abs':
            bad = abs(na - nb) > tol
        elif kind == 'rel':
            bad = abs(na - nb) > tol * max(abs(na), 1e-9)
        else:   # MACD: 1% of the value, or 0.05% of the share price when MACD is near zero
            bad = abs(na - nb) > max(tol * abs(na), 0.0005 * price)
        if bad:
            diffs.append(f"{CHECK_NAMES[k]} {va} vs {vb}")
    return diffs


def same_cell(written, intended):
    """True when a value read back from the sheet equals what we meant to write."""
    if intended in ('', None):
        return str(written).strip() == ''
    a, b = to_number(written), to_number(intended)
    if a is not None and b is not None:
        return abs(a - b) <= 1e-6 * max(1.0, abs(b))
    return str(written).strip() == str(intended).strip()


# ── Google Sheets Setup ────────────────────────────────────────────────────────
scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
creds = Credentials.from_service_account_file(CREDS_PATH, scopes=scope)
client = gspread.authorize(creds)
sheet = client.open_by_key(SPREADSHEET_KEY).worksheet(WORKSHEET_NAME)

header_row_vals = sheet.row_values(HEADER_ROW)

def ensure_header(col_idx, label):
    if len(header_row_vals) < col_idx or not header_row_vals[col_idx - 1].strip():
        cell = gspread.utils.rowcol_to_a1(HEADER_ROW, col_idx)
        sheet.update(range_name=cell, values=[[label]])
        print(f"  Header written: {label} → {cell}")

ensure_header(COL_RANK, 'Rank')
ensure_header(COL_MCAP, 'Market Cap (₹ Cr)')
ensure_header(COL_PRICE, 'Price (₹)')
ensure_header(COL_DAY_CHG, '1-Day Change %')
ensure_header(COL_1Y_RETURN, '1 year returns')
ensure_header(COL_VOLATILITY, 'Daily volatility')
ensure_header(COL_WEEKLY_RET, 'Weekly Returns')
ensure_header(COL_ATH, '% from ATH')
ensure_header(COL_MACD_DIFF, 'Weekly MACD')
ensure_header(COL_SIGNAL, 'MACD Signal')
ensure_header(COL_HH, 'Higher Highs')
ensure_header(COL_ACTION, 'Action')
ensure_header(COL_CHECK, 'Data check')

# ── Read stock rows ────────────────────────────────────────────────────────────
all_rows = sheet.get_all_values()
stocks = []
for i, row in enumerate(all_rows[START_ROW - 1:], start=START_ROW):
    symbol = row[COL_SYMBOL - 1].strip() if len(row) >= COL_SYMBOL else ''
    if not symbol:
        continue
    stocks.append({'row': i, 'symbol': symbol, 'ticker': get_yf_ticker(symbol)})

existing_mcap = {}
for i, row in enumerate(all_rows[START_ROW - 1:], start=START_ROW):
    v = to_number(row[COL_MCAP - 1]) if len(row) >= COL_MCAP else None
    if v:
        existing_mcap[i] = round(v)

def status_cell(key):
    return gspread.utils.rowcol_to_a1(STATUS_ROWS[key], STATUS_VALUE_COL)

def status_value(key):
    r, c = STATUS_ROWS[key], STATUS_VALUE_COL
    return all_rows[r - 1][c - 1].strip() if len(all_rows) >= r and len(all_rows[r - 1]) >= c else ''

# 1) Has NSE changed the index? (checked every run, reported in terminal + sheet)
index_changed, index_msg = check_nse_list([s['symbol'] for s in stocks])
print(index_msg)

# 2) Market cap: refresh automatically once per calendar month (or with --mcap)
last_mcap = status_value('mcap')[:7]           # 'YYYY-MM' of the last refresh
this_month = date.today().strftime('%Y-%m')
refresh_mcap = FORCE_MCAP or (not TEST_LIMIT and last_mcap != this_month)
print(f"Market cap: {'REFRESHING this run' if refresh_mcap else 'up to date for ' + this_month + ' — skipped'}"
      f"  (last refresh: {status_value('mcap') or 'never'})")

if TEST_LIMIT:
    stocks = stocks[:TEST_LIMIT]
    print(f"🧪 TEST MODE — first {TEST_LIMIT} stocks only")

completed_fri = last_completed_friday()
total_batches = (len(stocks) - 1) // BATCH_SIZE + 1
print(f"Found {len(stocks)} stocks across {total_batches} batches  |  Completed weeks up to: {completed_fri}")
print("─" * 65)

def write_batch(updates, b_num):
    """Write one batch's rows in a single API call, retrying on rate limits."""
    for attempt in range(WRITE_MAX_RETRIES):
        try:
            sheet.batch_update(updates, value_input_option='USER_ENTERED')
            print(f"   📤 Batch {b_num}: wrote {len(updates)} rows to sheet")
            return True
        except APIError as e:
            code = getattr(e.response, 'status_code', None)
            if code in (429, 500, 502, 503) and attempt < WRITE_MAX_RETRIES - 1:
                wait = 15 * (attempt + 1)   # 15s, 30s, 45s, 60s
                print(f"   ⏳ Sheets API {code} on batch {b_num} — retrying in {wait}s")
                time.sleep(wait)
            else:
                print(f"   ❌ Batch {b_num} write failed: {e}")
                return False
    return False


# ── NSE official data (main source) ────────────────────────────────────────────
print("\n🏛️  NSE official data")
nse_cache = nse_data.update_cache([s['symbol'] for s in stocks])
nse_latest = nse_cache['nse_latest'] if nse_cache else None
if nse_latest and nse_latest < completed_fri - timedelta(days=3):
    print(f"   ⚠️  NSE data only runs to {nse_latest} — the completed week may not be in it yet")
counts = {'✅': 0, 'ℹ️': 0, '⚠️': 0, 'NO DATA': 0}
sources = {'NSE': 0, 'Yahoo': 0}
intended = {}                  # row_num → the 12 values meant for E:P (for the read-back check)

# ── Main loop: Yahoo batch → NSE + Yahoo metrics → compare → write batch ───────
failed_writes = []
mcaps = dict(existing_mcap)   # row_num → market cap; refreshed values replace these
mcap_lookups = 0
mcap_failed = []

for b_start in range(0, len(stocks), BATCH_SIZE):
    batch = stocks[b_start:b_start + BATCH_SIZE]
    b_num = b_start // BATCH_SIZE + 1
    batch_tickers = [item['ticker'] for item in batch]
    batch_updates = []

    print(f"\n⬇️  Batch {b_num}/{total_batches} — downloading {len(batch_tickers)} tickers...")
    try:
        batch_df = yf.download(
            batch_tickers if len(batch_tickers) > 1 else batch_tickers[0],
            period="max", interval="1d", progress=False, auto_adjust=False, threads=True,
        )
        print(f"   Batch {b_num} downloaded — {len(batch_df)} daily rows")
    except Exception as e:
        print(f"   ⚠️  Batch {b_num} failed ({e}) — will fall back to individual downloads")
        batch_df = pd.DataFrame()

    for item in batch:
        symbol, ticker, row_num = item['symbol'], item['ticker'], item['row']
        rmcap = existing_mcap.get(row_num, '')   # kept unless refreshed below
        out = {k: '' for k in CHECK_TOL}
        out['act'], check, src = 'NO DATA', 'NO DATA', ''
        try:
            y_close, y_high, y_low, _ = get_price_data(batch_df, ticker, batch_tickers, symbol)
            if y_close is not None and y_close.empty:
                y_close = None
            n_df, n_info = (nse_data.adjusted_frame(nse_cache, symbol) if nse_cache
                            else (None, {'ok': False, 'reason': 'NSE unavailable',
                                         'upcoming': [], 'demerger': None}))
            if n_df is not None and len(n_df) < 2:
                n_df = None
            if y_close is not None and n_df is not None:     # same last day on both sides
                cut = n_df.index.max()
                y_close, y_high, y_low = (x[x.index <= cut] if x is not None else None
                                          for x in (y_close, y_high, y_low))
            if y_close is not None and (y_high is None or y_low is None):
                y_close = None                               # incomplete Yahoo data → NSE only

            y_ath, y_ath_day = robust_ath_high(y_high, y_close) if y_close is not None else (None, None)
            n_ath = float(n_df['high'].max()) if n_df is not None else None
            ath = max([v for v in (y_ath, n_ath) if v] or [0]) or None

            def nse_metrics():
                d, inf = nse_data.adjusted_frame(nse_cache, symbol)
                return metrics_from(d['close'], d['high'], d['low'], n_ath, completed_fri), inf

            y = metrics_from(y_close, y_high, y_low, y_ath, completed_fri) if y_close is not None else None
            n = metrics_from(n_df['close'], n_df['high'], n_df['low'], n_ath, completed_fri) if n_df is not None else None

            if n and y:
                # ATH can only be cross-checked when Yahoo's ATH falls inside NSE's 3-year window
                skip = () if (y_ath_day is not None and y_ath_day >= n_df.index.min()) else ('rath',)
                diffs = compare_sources(n, y, skip)
                if diffs:                                  # maybe a new split/bonus → refresh once
                    nse_data.refresh_corporate_actions(nse_cache, [symbol])
                    n, n_info = nse_metrics()
                    diffs = compare_sources(n, y, skip)
                explained = ''
                if diffs and all(d.startswith('ATH ') for d in diffs):   # only the ATH differs
                    if y_ath_day is not None and y_ath_day not in n_df.index:
                        explained = (f"✅ NSE ✓ Yahoo · ATH from Yahoo's {y_ath_day.date()} session "
                                     f"(not in NSE data)")
                    elif n_info['rights']:
                        explained = (f"✅ NSE ✓ Yahoo · ATH differs only by rights-issue adjustment "
                                     f"(ex {n_info['rights'][-1]})")
                if diffs and not explained and n_info['upcoming']:           # Yahoo adjusted before the ex-date?
                    f = 1.0
                    for _, _, fac, _ in n_info['upcoming']:
                        f *= fac
                    ratio = to_number(y['price']) / to_number(n['price'])
                    if abs(ratio - f) < 0.01:
                        kind, ex, _, purpose = n_info['upcoming'][0]
                        explained = f"✅ NSE · Yahoo pre-adjusted for {purpose or kind} (ex {ex})"
                if n_info['demerger']:
                    out, src = y, 'Yahoo'
                    check = f"ℹ️ Demerger ex {n_info['demerger']} – NSE unadjusted, Yahoo used"
                elif not n_info['ok']:
                    out, src = y, 'Yahoo'
                    check = f"ℹ️ Yahoo used – {n_info['reason']}"
                else:
                    out, src = n, 'NSE'
                    check = explained or ('✅ NSE ✓ Yahoo' if not diffs else '⚠️ ' + '; '.join(diffs))
            elif n:
                out, src, check = n, 'NSE', 'ℹ️ NSE only – no Yahoo data'
            elif y:
                out, src, check = y, 'Yahoo', f"ℹ️ Yahoo only – {n_info['reason'] or 'not on NSE'}"

            if src:                                        # % from ATH uses the blended high
                close_now = to_number(out['price'])
                out = dict(out, rath=round((close_now / ath - 1) * 100, 2) if ath and close_now else '')
                sources[src] += 1

            if refresh_mcap:
                mc = fetch_mcap(ticker)
                mcap_lookups += 1
                if mcap_lookups % 50 == 0:
                    time.sleep(2)                      # be gentle with Yahoo
                if mc:
                    rmcap = mcaps[row_num] = mc
                else:
                    mcap_failed.append(symbol)         # old value kept
            if src:
                print(f"   {check[:2]} {symbol:10} [{src:5}] 1Y={str(out['r1y'])+'%':>8} ATH={str(out['rath'])+'%':>8} "
                      f"MACD={str(out['rmacd']):>9} → {out['rsig']} | {out['rhh']} | {out['act']}"
                      + ('' if check.startswith('✅ NSE ✓') else f"\n        ↳ {check}"))
            else:
                print(f"   ⚠️  {symbol:10}: no usable price data from NSE or Yahoo")
        except Exception as e:
            print(f"   ❌ {symbol:10}: {e}")
            check = f"⚠️ Error: {e}"[:200]

        counts[next((k for k in ('✅', 'ℹ️', '⚠️') if check.startswith(k)), 'NO DATA')] += 1
        values = [rmcap, out['price'], out['chg'], out['r1y'], out['rvol'], out['rwk'], out['rath'],
                  out['rmacd'], out['rsig'], out['rhh'], out['act'], check]
        intended[row_num] = values
        start_cell = gspread.utils.rowcol_to_a1(row_num, COL_MCAP)
        end_cell = gspread.utils.rowcol_to_a1(row_num, COL_CHECK)
        batch_updates.append({'range': f"{start_cell}:{end_cell}", 'values': [values]})

    # Write this batch now, before downloading the next one
    if not write_batch(batch_updates, b_num):
        failed_writes.extend(batch_updates)

    if b_start + BATCH_SIZE < len(stocks):
        print(f"   ⏳ Waiting {SLEEP_BETWEEN_BATCHES}s before next batch...")
        time.sleep(SLEEP_BETWEEN_BATCHES)

# ── Final retry for any batch whose write failed ───────────────────────────────
if failed_writes:
    print(f"\n🔁 Retrying {len(failed_writes)} rows that failed to write...")
    time.sleep(60)
    write_batch(failed_writes, 'retry')

if nse_cache:
    nse_data.save_cache(nse_cache)     # keeps any corporate actions refreshed during the run

# ── Read-back: is what's in the sheet exactly what we computed? ────────────────
readback_msg = ''
if intended:
    first_row, last_row = min(intended), max(intended)
    rng = f"{gspread.utils.rowcol_to_a1(first_row, COL_MCAP)}:{gspread.utils.rowcol_to_a1(last_row, COL_CHECK)}"
    try:
        got = sheet.get(rng, value_render_option='UNFORMATTED_VALUE')
        bad_rows = []
        for r, vals in intended.items():
            row = got[r - first_row] if r - first_row < len(got) else []
            row = list(row) + [''] * (len(vals) - len(row))
            if not all(same_cell(w, v) for w, v in zip(row, vals)):
                bad_rows.append(r)
        if bad_rows:
            print(f"\n🔁 Read-back: {len(bad_rows)} rows differ from what was computed — rewriting them")
            write_batch([{'range': f"{gspread.utils.rowcol_to_a1(r, COL_MCAP)}:"
                                   f"{gspread.utils.rowcol_to_a1(r, COL_CHECK)}", 'values': [intended[r]]}
                         for r in bad_rows], 'rewrite')
            readback_msg = f" · read-back: {len(bad_rows)} rows rewritten"
        else:
            readback_msg = f" · read-back: all {len(intended)} rows ✓"
        print(f"\n🔍 Sheet read-back{readback_msg.split(':', 1)[1]}")
    except Exception as e:
        readback_msg = f" · read-back failed ({e})"
        print(f"\n⚠️  Sheet read-back failed: {e}")

# ── Refresh Rank (column A) by market cap — only on market-cap refresh runs ─────
if refresh_mcap and mcaps and not TEST_LIMIT:   # Rank needs the full list
    ranked = sorted(mcaps, key=lambda r: -mcaps[r])
    unranked = [s['row'] for s in stocks if s['row'] not in mcaps]   # no market cap → ranked last
    rank_of = {r: i + 1 for i, r in enumerate(ranked + unranked)}
    first, last = START_ROW, max(rank_of)
    col_vals = [[rank_of.get(r, '')] for r in range(first, last + 1)]
    rng = f"{gspread.utils.rowcol_to_a1(first, COL_RANK)}:{gspread.utils.rowcol_to_a1(last, COL_RANK)}"
    write_batch([{'range': rng, 'values': col_vals}], 'rank')

# ── Status box (Q1:R4) ─────────────────────────────────────────────────────────
status = [
    {'range': gspread.utils.rowcol_to_a1(1, STATUS_LABEL_COL), 'values': [['Script status']]},
    {'range': gspread.utils.rowcol_to_a1(STATUS_ROWS['mcap'], STATUS_LABEL_COL), 'values': [['Market cap & Rank last refreshed']]},
    {'range': gspread.utils.rowcol_to_a1(STATUS_ROWS['index'], STATUS_LABEL_COL), 'values': [['Nifty 500 list check']]},
    {'range': gspread.utils.rowcol_to_a1(STATUS_ROWS['run'], STATUS_LABEL_COL), 'values': [['Last run']]},
    {'range': gspread.utils.rowcol_to_a1(STATUS_ROWS['check'], STATUS_LABEL_COL), 'values': [['Data check (NSE vs Yahoo)']]},
    {'range': gspread.utils.rowcol_to_a1(STATUS_ROWS['nse'], STATUS_LABEL_COL), 'values': [['NSE official data']]},
    {'range': status_cell('index'), 'values': [[index_msg]]},
]
check_msg = (f"{date.today().isoformat()} — ✅ {counts['✅']} match · ℹ️ {counts['ℹ️']} one source · "
             f"⚠️ {counts['⚠️']} differ · NO DATA {counts['NO DATA']} | written from NSE {sources['NSE']}, "
             f"Yahoo {sources['Yahoo']}{readback_msg}")
nse_msg = (f"Up to {nse_latest} · {len(nse_cache['stocks'])} stocks in local copy" if nse_cache
           else f"⚠️ NSE unreachable on {date.today().isoformat()} — Yahoo used for every stock")
if not TEST_LIMIT:
    status += [{'range': status_cell('check'), 'values': [[check_msg]]},
               {'range': status_cell('nse'), 'values': [[nse_msg]]}]
if not TEST_LIMIT:
    status.append({'range': status_cell('run'),
                   'values': [[f"{date.today().isoformat()} — weeks up to {completed_fri}, {len(stocks)} stocks"]]})
if refresh_mcap and not TEST_LIMIT:
    note = f" ({len(mcap_failed)} failed, old value kept: {', '.join(mcap_failed)})" if mcap_failed else ''
    status.append({'range': status_cell('mcap'), 'values': [[date.today().isoformat() + note]]})
write_batch(status, 'status')

print(f"\n✅ Done! {len(stocks)} stocks processed in '{WORKSHEET_NAME}'.")
print(f"   Data check: {check_msg.split(' — ', 1)[1]}")
print(f"   NSE: {nse_msg}")
if refresh_mcap:
    print(f"   Market cap refreshed for {mcap_lookups - len(mcap_failed)}/{mcap_lookups} stocks"
          f"{'' if TEST_LIMIT else '; Rank updated'}.")
if index_changed:
    print("\n" + "!" * 65 + f"\n{index_msg}\n" + "!" * 65)