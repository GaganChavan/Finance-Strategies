"""
NSE official data layer for nifty500.py — what this file does
==============================================================
Gives nifty500.py clean, ready-to-use daily prices from NSE's official end-of-day
(Bhavcopy) data. You never run this file yourself; nifty500.py uses it.

In short:
  1. Downloads 3 years of daily prices per stock from NSE's public MCP server
     (4 requests at a time, automatic retries) — first run only, ~5 min
  2. Saves them in data/nse_cache.pkl, so later weeks only fetch the new days (~15 s)
  3. Adjusts the raw NSE prices so they can be used for MACD / swings / returns
  4. Tells nifty500.py when a stock's NSE data can't be trusted, so Yahoo is used

Used by nifty500.py:
  update_cache(symbols)                → bring the local copy up to date (None if NSE is down)
  adjusted_frame(cache, symbol)        → one stock's adjusted prices + notes (demerger, bonds…)
  refresh_corporate_actions(cache, s)  → re-check bonuses/splits when Yahoo disagrees

What it handles, because NSE serves RAW traded prices:
  • Splits / bonuses   NSE gives an adjustment factor per corporate action but does not
                       apply it. We multiply every price before the ex-date by the factor.
  • Symbol renames     NSE keeps history per symbol (ZOMATO → ETERNAL breaks the series).
                       NSE's official symbolchange.csv is used to stitch the old history on.
  • Demergers          NSE gives no factor (1.0). Flagged so the caller can prefer Yahoo.

Cache: data/nse_cache.pkl (raw, UNadjusted rows + corporate actions per symbol).
Adjustment is applied when loading, so a new bonus never requires re-downloading.
"""

import csv
from fractions import Fraction
import io
import json
import os
import pickle
import re
import ssl
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

import pandas as pd

BHAV_URL = "https://mcp.nseindia.in/bhavcopy/cm/mcp"
SYMCHANGE_URL = "https://archives.nseindia.com/content/equities/symbolchange.csv"
CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'nse_cache.pkl')

HISTORY_MONTHS = 40        # keep 3 years + a buffer (MACD uses exactly 3 years)
WORKERS = 4                # parallel requests — 16 got HTTP 403 from NSE, 4–8 were fine
JUMP_RECHECK = 0.07        # a raw day move bigger than 7% → re-check corporate actions
CA_FULL_REFRESH_DAYS = 28  # re-fetch every stock's corporate actions about once a month
PRICE_SERIES = ('EQ', 'BE', 'BZ', 'RR', 'IV', 'SM', 'ST')   # equity series, preferred in this order
MIN_EQUITY_COVERAGE = 0.97  # below this share of days with an equity row → NSE history unusable
CACHE_VERSION = 2           # bump when the cache format changes → automatic rebuild

try:
    import certifi
    _CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    _CTX = ssl.create_default_context()


# ── Minimal MCP (streamable HTTP) client ───────────────────────────────────────
class _MCP:
    def __init__(self, url):
        self.url, self.sid, self.i = url, None, 0
        self._init()

    def _init(self):
        self.sid = None
        self._rpc('initialize', {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "nifty500-scanner", "version": "1.0"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _post(self, body):
        h = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}
        if self.sid:
            h['Mcp-Session-Id'] = self.sid
        req = urllib.request.Request(self.url, json.dumps(body).encode(), h)
        r = urllib.request.urlopen(req, timeout=60, context=_CTX)
        self.sid = r.headers.get('Mcp-Session-Id') or self.sid
        t = r.read().decode()
        if not t.strip():
            return None
        m = re.findall(r'^data: (.*)$', t, re.M)
        return json.loads(m[-1] if m else t)

    def _rpc(self, method, params):
        self.i += 1
        return self._post({"jsonrpc": "2.0", "id": self.i, "method": method, "params": params})

    def call(self, name, args):
        """Call a tool; back off on 403/429/5xx, re-open the session on other HTTP errors."""
        for attempt in range(5):
            try:
                r = self._rpc('tools/call', {"name": name, "arguments": args})
                if r is None or 'error' in r:
                    return {'error': (r or {}).get('error', 'empty response')}
                res = r['result']
                if res.get('structuredContent') is not None:
                    return res['structuredContent']
                txt = ''.join(x.get('text', '') for x in res.get('content', []))
                try:
                    return json.loads(txt)
                except ValueError:
                    return {'error': txt[:200]}
            except urllib.error.HTTPError as e:
                if e.code in (403, 429, 500, 502, 503, 504):
                    time.sleep(10 * (attempt + 1))          # 10, 20, 30, 40s
                else:
                    time.sleep(2)
                    self._init()
            except Exception:
                time.sleep(3 * (attempt + 1))
                try:
                    self._init()
                except Exception:
                    pass
        return {'error': 'NSE request failed after retries'}


_local = threading.local()


def _client():
    if not hasattr(_local, 'mcp'):
        _local.mcp = _MCP(BHAV_URL)
    return _local.mcp


# ── Symbol renames (official NSE file) ─────────────────────────────────────────
def load_renames():
    """{new_symbol: [(old_symbol, effective_date), ...]} newest rename first."""
    try:
        req = urllib.request.Request(SYMCHANGE_URL, headers={'User-Agent': 'Mozilla/5.0'})
        text = urllib.request.urlopen(req, timeout=30, context=_CTX).read().decode('latin-1')
    except Exception:
        return None
    direct = {}
    for row in list(csv.reader(io.StringIO(text)))[1:]:
        if len(row) < 4:
            continue
        old, new = row[1].strip().upper(), row[2].strip().upper()
        try:
            d = datetime.strptime(row[3].strip(), '%d-%b-%Y').date()
        except ValueError:
            continue
        direct.setdefault(new, []).append((old, d))
    chains = {}
    for new in direct:                       # follow A → B → C back in time
        chain, cur, seen = [], new, set()
        while cur in direct and cur not in seen:
            seen.add(cur)
            old, d = max(direct[cur], key=lambda x: x[1])
            chain.append((old, d))
            cur = old
        chains[new] = chain
    return chains


# ── Downloads ──────────────────────────────────────────────────────────────────
def _history(symbol, oldest, end=None):
    """Raw daily rows for one symbol from `end` (default latest) back to `oldest`."""
    rows, m, ok = [], _client(), True
    for _ in range(20):
        args = {'symbol': symbol, 'months': 3}
        if end:
            args['endDate'] = end.isoformat() if isinstance(end, date) else end
        r = m.call('get_stock_history', args)
        if 'data' not in r:
            ok = 'not found' in str(r.get('error', '')).lower()   # before listing = normal stop
            break
        rows += r['data']
        nxt = r.get('next_end_date')
        if not nxt or not r['data'] or date.fromisoformat(r['from_date']) <= oldest:
            break
        end = nxt
    return rows, ok


def _to_frame(rows, oldest=None):
    """
    One row per date. Keeps the 'series' column: for companies that also have bonds listed
    under the same symbol (PFC, IRFC, REC…), NSE's server often returns a bond row (series
    N5/N8…) for a date instead of the share — those rows are filtered out later.
    """
    if not rows:
        return pd.DataFrame(columns=['open', 'high', 'low', 'close', 'volume', 'series'])
    df = pd.DataFrame(rows)
    df['date'] = pd.to_datetime(df['date'])
    if 'series' not in df:
        df['series'] = 'EQ'
    rank = {s: i for i, s in enumerate(PRICE_SERIES)}
    df['_r'] = df['series'].map(lambda s: rank.get(s, 99))
    df = df.sort_values(['date', '_r']).drop_duplicates('date').set_index('date').sort_index()
    df = df[['open', 'high', 'low', 'close', 'volume', 'series']]
    df[['open', 'high', 'low', 'close', 'volume']] = df[['open', 'high', 'low', 'close', 'volume']].astype(float)
    df = df[df['close'] > 0]
    if oldest is not None:
        df = df[df.index >= pd.Timestamp(oldest)]
    return df


def _corporate_actions(symbol, since):
    r = _client().call('get_corporate_actions', {
        'symbol': symbol, 'fromDate': since.isoformat(),
        'toDate': (date.today() + timedelta(days=120)).isoformat()})   # include upcoming ex-dates
    if 'actions' not in r:
        return None, False
    return r['actions'], not r.get('warning')


def _full_fetch(sym, renames, oldest):
    raw, ok = _history(sym, oldest)
    df = _to_frame(raw, oldest)
    for old, eff in (renames or {}).get(sym, []):        # stitch pre-rename history
        if len(df) and df.index.min() <= pd.Timestamp(oldest) + pd.Timedelta(days=10):
            break
        cut = (df.index.min().date() if len(df) else eff) - timedelta(days=1)
        old_raw, _ = _history(old, oldest, end=cut)
        df = pd.concat([_to_frame(old_raw, oldest), df]).sort_index()
        df = df[~df.index.duplicated(keep='last')]
    ca, ca_ok = _corporate_actions(sym, oldest)
    return {'df': df, 'ca': ca or [], 'ca_ok': ca_ok and ca is not None, 'hist_ok': ok,
            'ca_date': date.today()}


def _incremental(sym, entry, oldest):
    df = entry['df']
    last = df.index.max().date() if len(df) else oldest
    new_rows, m, end = [], _client(), None
    for _ in range(14):                       # 3-month chunks until we reach the cached days
        args = {'symbol': sym, 'months': 3}
        if end:
            args['endDate'] = end
        r = m.call('get_stock_history', args)
        if 'data' not in r:
            break
        new_rows += r['data']
        if not r['data'] or date.fromisoformat(r['from_date']) <= last or not r.get('next_end_date'):
            break
        end = r['next_end_date']
    new = _to_frame(new_rows)
    new = new[new.index > pd.Timestamp(last)]
    merged = pd.concat([df, new]).sort_index()
    merged = merged[~merged.index.duplicated(keep='last')]
    merged = merged[merged.index >= pd.Timestamp(oldest)]
    # a big raw move in the new days (or around the join) may be a split/bonus → refresh CAs
    tail = merged['close'].iloc[-(len(new) + 1):]
    jump = len(new) and (tail.pct_change().abs() > JUMP_RECHECK).any()
    stale = (date.today() - entry.get('ca_date', date(2000, 1, 1))).days >= CA_FULL_REFRESH_DAYS
    entry['df'] = merged
    if jump or stale or not entry.get('ca_ok'):
        ca, ok = _corporate_actions(sym, oldest)
        if ca is not None:
            entry['ca'], entry['ca_ok'], entry['ca_date'] = ca, ok, date.today()
    return entry


def refresh_corporate_actions(cache, symbols):
    """Force a corporate-action refresh for a few symbols (e.g. ones Yahoo disagrees with)."""
    oldest = date.today() - timedelta(days=HISTORY_MONTHS * 31)
    for s in symbols:
        if s in cache['stocks']:
            ca, ok = _corporate_actions(s, oldest)
            if ca is not None:
                e = cache['stocks'][s]
                e['ca'], e['ca_ok'], e['ca_date'] = ca, ok, date.today()


# ── Public API ─────────────────────────────────────────────────────────────────
def update_cache(symbols, log=print):
    """Bring the local NSE copy up to date for `symbols`. Returns the cache dict, or None
    if NSE is unreachable (caller then falls back to Yahoo)."""
    try:
        status = _client().call('get_cache_status', {})
        nse_latest = date.fromisoformat(status['cache_to'])
    except Exception as e:
        log(f"   ⚠️  NSE not reachable ({e}) — Yahoo will be used for every stock")
        return None

    cache = {'stocks': {}, 'version': CACHE_VERSION}
    if os.path.exists(CACHE_PATH):
        try:
            with open(CACHE_PATH, 'rb') as f:
                loaded = pickle.load(f)
            if loaded.get('version') == CACHE_VERSION:
                cache = loaded
            else:
                log("   ℹ️  Local NSE copy is from an older version — rebuilding it once")
        except Exception:
            log("   ⚠️  Local NSE copy unreadable — rebuilding it")
    oldest = date.today() - timedelta(days=HISTORY_MONTHS * 31)
    renames = load_renames()
    if renames is None:
        log("   ⚠️  Could not download NSE's symbol-change list — renamed stocks may have short history")
    cache['renames'] = renames or cache.get('renames', {})

    todo_full = [s for s in symbols if s not in cache['stocks']]
    todo_inc = [s for s in symbols if s in cache['stocks']
                and (not len(cache['stocks'][s]['df'])
                     or cache['stocks'][s]['df'].index.max().date() < nse_latest)]
    t0 = time.time()
    if todo_full:
        log(f"   ⬇️  NSE: first-time download of 3 years for {len(todo_full)} stocks "
            f"({WORKERS} at a time, ~{max(1, len(todo_full) * 0.35 / 60 * 4 / WORKERS):.0f}–"
            f"{max(2, len(todo_full) * 0.8 / 60):.0f} min)...")
        with ThreadPoolExecutor(WORKERS) as ex:
            for s, e in zip(todo_full, ex.map(lambda s: _full_fetch(s, cache['renames'], oldest), todo_full)):
                cache['stocks'][s] = e
    if todo_inc:
        log(f"   ⬇️  NSE: adding new days for {len(todo_inc)} stocks...")
        with ThreadPoolExecutor(WORKERS) as ex:
            for s, e in zip(todo_inc, ex.map(lambda s: _incremental(s, cache['stocks'][s], oldest), todo_inc)):
                cache['stocks'][s] = e
    cache['nse_latest'] = nse_latest
    save_cache(cache)
    log(f"   ✅ NSE data up to {nse_latest} ready in {time.time() - t0:.0f}s "
        f"({len(todo_full)} full, {len(todo_inc)} updated, "
        f"{len(symbols) - len(todo_full) - len(todo_inc)} already current)")
    return cache


def save_cache(cache):
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    tmp = CACHE_PATH + '.tmp'
    with open(tmp, 'wb') as f:
        pickle.dump(cache, f)
    os.replace(tmp, CACHE_PATH)


def adjusted_frame(cache, symbol):
    """
    (daily OHLC adjusted for splits/bonuses, info dict) or (None, info).
    info: {'ok': bool, 'reason': str, 'upcoming': [(type, exDate, factor)], 'demerger': exDate|None}
    """
    info = {'ok': False, 'reason': '', 'upcoming': [], 'demerger': None, 'rights': []}
    e = cache['stocks'].get(symbol) if cache else None
    if not e or not len(e['df']):
        info['reason'] = 'no NSE data'
        return None, info
    df = e['df'].copy()
    last = df.index.max()
    # only the window the calculations use (MACD = last 3 years); older events can't matter
    df = df[df.index >= last - pd.DateOffset(years=3) - pd.Timedelta(days=7)]
    is_equity = df['series'].isin(PRICE_SERIES)
    if is_equity.mean() < MIN_EQUITY_COVERAGE:
        info['reason'] = (f"NSE history mixes in bond rows ({(~is_equity).sum()} of {len(df)} days "
                          f"are not the share)")
        return None, info
    df = df[is_equity].drop(columns='series')
    last = df.index.max()
    factor = pd.Series(1.0, index=df.index)
    for a in e['ca']:
        try:
            ex = pd.Timestamp(a['exDate'])
        except (KeyError, ValueError):
            continue
        f = a.get('adjustmentFactor') or 1.0
        if f != 1.0:   # NSE rounds (1:2 bonus → 0.3333); use the exact ratio (1/3)
            f = float(Fraction(f).limit_denominator(100))
        kind = str(a.get('actionType', '')).upper()
        purpose = str(a.get('purpose', '')).lower()
        if ex > last:
            if f != 1.0:
                info['upcoming'].append((kind.title(), a['exDate'], f, a.get('purpose', '')))
            continue
        if f != 1.0:
            factor[factor.index < ex] *= f
        elif 'demerger' in purpose and ex >= df.index.min():
            info['demerger'] = a['exDate']
        elif 'right' in purpose and ex >= df.index.min():
            info['rights'].append(a['exDate'])   # NSE gives no factor; Yahoo adjusts slightly
    for c in ('open', 'high', 'low', 'close'):
        df[c] = df[c] * factor
    info['ok'] = e.get('ca_ok', False)
    if not info['ok']:
        info['reason'] = 'NSE corporate-action data incomplete'
    return df, info
