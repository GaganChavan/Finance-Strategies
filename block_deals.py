"""
BLOCK DEALS TRACKER + DASHBOARD — what this script does
=======================================================
Runs daily (GitHub Actions, see .github/workflows/block_deals.yml) and keeps two tabs of
the "ETF Portfolio - Gagan" Google Sheet up to date:

  1. "Block Deals"            every NSE block deal since 1 Jan 2026, one row per client,
                              with client type, deal type, discount, and the return a
                              follower would have earned (entry = next-day close) vs Nifty 500
  2. "Block Deals Dashboard"  scoreboards + charts: which buyer types / institutions are
                              worth following, monthly institutional buying, most-bought
                              stocks of the last 90 days with the scanner's current Action

DAILY FLOW
  1. Read the deals already in the "Block Deals" tab (columns A:G are the raw NSE data)
  2. Download NSE's official daily file (archives.nseindia.com/content/equities/block.csv)
     and add its deals if that date is not in the sheet yet (a date is added whole, once —
     re-running never duplicates). The file holds the latest trading day only, so the
     workflow runs 3× (19:00, 22:00, 08:30 IST) — any one success captures the day.
  3. Download daily prices for every stock involved from NSE (split/bonus adjusted via
     nse_data.py) and the Nifty 500 index, recompute every derived column
  4. Rewrite both tabs (data + dashboard tables + charts)

HOW TO RUN BY HAND
  python3 block_deals.py               normal run
  python3 block_deals.py --no-fetch    rebuild from the sheet only (skip NSE's daily file)

CREDENTIALS
  GitHub Actions: secret GOOGLE_SERVICE_ACCOUNT_JSON (the full JSON key text)
  Local Mac:      falls back to the key file at LOCAL_CREDS_PATH
"""

import collections
import csv
import io
import json
import os
import re
import ssl
import statistics as st
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import gspread
import pandas as pd
from google.oauth2.service_account import Credentials

import nse_data

# ── Config ─────────────────────────────────────────────────────────────────────
LOCAL_CREDS_PATH = r'/Users/gagankumarchavan/Documents/API Cred/noble-aquifer-437514-k4-a50658fe7247.json'
DEALS_SPREADSHEET = "14p2OWAaXVM2lc6D9IDN9oU9AbKhn61zSvksIFiqm5LQ"   # ETF Portfolio - Gagan
DEALS_TAB = "Block Deals"
DASH_TAB = "Block Deals Dashboard"
SCANNER_SPREADSHEET = "1eK9hzfu6LvIhWCg1D1tVN5YOnYtTwJGJ5B451TjNqek"  # NSE 500 scanner
SCANNER_TAB = "NSE 500"
NSE_BLOCK_URL = "https://archives.nseindia.com/content/equities/block.csv"

MIN_DEALS_FOR_PROFILE = 5       # an investor needs this many block buys to get a profile row
FOLLOW_TOP_N = 10               # follow list = latest buys of the top-N institutions
FOLLOW_DAYS = 60                # … made in the last N days
MIN_DEALS_FOR_LEADERBOARD = 8     # an institution needs this many separate deals to be ranked
IST = timezone(timedelta(hours=5, minutes=30))   # runs on GitHub (UTC) — always show India time
RECENT_DAYS = 90                  # "most bought lately" window
WINDOWS = (('1W', 5), ('1M', 21), ('3M', 63), ('TD', None))   # trading days after entry

HEADER = ['Date', 'Symbol', 'Security Name', 'Client Name', 'Buy / Sell', 'Quantity', 'Deal Price (₹)',
          'Value (₹ Cr)', 'Client type', 'Deal type', 'Institutional buyers in deal', '% of company (approx)',
          'Deal vs prev close %', 'Entry: next-day close (₹)', 'Return 1W %', 'Return 1M %', 'Return 3M %',
          'Return to date %', '1M vs Nifty 500 (pp)', '3M vs Nifty 500 (pp)', 'To date vs Nifty 500 (pp)',
          'In Nifty 500', 'Scanner Action (NSE 500 tab)']

# chart colours — reference categorical palette, fixed order (dataviz skill)
SERIES = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17', '#6a4ce2', '#ec4647']

# ── Client classification ──────────────────────────────────────────────────────
MF, INS, PEN, FII, AIF = ('Mutual fund (DII)', 'Insurance', 'Pension / sovereign / endowment',
                          'Foreign long-only fund (FII)', 'AIF / PMS / other fund')
BRK, PEV = 'Foreign bank / broker (client & arbitrage)', 'PE / VC / strategic investor'
CO, IND = 'Company / promoter entity', 'Individual / promoter family'
INST = (MF, INS, PEN, FII, AIF)          # long-only institutions — the buyers worth studying

BROKER = ('GOLDMAN SACHS BANK', 'SOCIETE GENERALE', 'BNP PARIBAS FINANCIAL', 'BNP PARIBAS ARBITRAGE',
          'BOFA SECURITIES', 'BANK OF AMERICA', 'MORGAN STANLEY ASIA', 'CITIGROUP GLOBAL', 'GHISALLO',
          'INTEGRATED CORE', 'SUSQUEHANNA', 'VIRIDIAN', 'COPTHALL', 'NORTH ROCK', 'NRSGVCC',
          'MY ASIAN OPPORTUNITIES', 'GOLDMAN SACHS INVESTMENTS MAURITIUS', 'KOTAK SECURITIES', ' ODI', '-ODI',
          'DEZERV SECURITIES', 'NUVAMA WEALTH FINANCE', 'MONET SECURITIES', 'TRUST FINANCIAL CONSULTANCY',
          'SANKHYA FINANCIAL', 'IIFL MANAGEMENT', 'SETU SECURITIES', 'ARVESTA', 'OXBOW', 'VITTORIA', 'ALPHAMINE')
PE = ('VENTURE', 'PEAK XV', 'SVF ', 'TENCENT', 'ACCEL', 'ELEVATION', 'LIGHTSPEED', 'Y COMBINATOR', 'YCS16',
      'YCVC', 'ALPHA WAVE', 'TR CAPITAL', 'BIRDSEYE', 'KARIBA', 'ABG CAPITAL', 'SAIF ', 'GENERAL ATLANTIC',
      'BPC GENESIS', 'BC INVESTMENTS', 'TRUE NORTH', 'MADISON INDIA', 'BCP ASIA', 'DUNEARN', 'STEADVIEW',
      'LTR FOCUS', 'NORWEST', 'RIBBIT', 'AP ASIA OPPORTUNISTIC', 'CHISWICK', 'SEPIA', 'A91 ', 'XPONENTIA',
      'MACE PRIVATE', 'AMICUS', 'LEAPFROG', 'EIGHT ROADS', 'ACCION', 'DF INTERNATIONAL', 'VY EM2', 'VYC11',
      'CA HARBOR', 'CA HULL', 'RESILIENT ASSET', 'CENTELLA', 'AVP I', 'TRUDY', 'EMERALD SAGE',
      'BUSINESS EXCELLENCE', 'NATIONAL INVESTMENT AND INFRASTRUCTURE', 'PLATINUM JASMINE', 'THINK INDIA',
      'BLUEPEARL', 'NUVAMA CROSSOVER', 'ACTIS', 'CUBE MOBILITY', 'CUBE HIGHWAYS', 'INVESTCORP', 'BREP ASIA',
      'OMAN INDIA JOINT', 'GSS OPPORTUNITIES', 'MYLAN', 'NEXUS OPPORTUNITY', 'INDIA OPPORTUNITIES GROWTH',
      'BELGRAVE', 'DSDG', 'SAGILITY B.V.', 'CREDITACCESS INDIA B.V.', 'FIH MAURITIUS', 'ANCHOR PARTNERS',
      'UNION (MAURITIUS)', 'ARANDA', 'PABRAI')
PENSION = ('PENSION', 'NPS TRUST', 'NORGES', 'ABU DHABI INVESTMENT', 'KUWAIT INVESTMENT AUTHORITY',
           'GOVERNMENT OF SINGAPORE', 'MONETARY AUTHORITY', 'RETIREMENT SYSTEM', 'SUPERANNUATION',
           'SOCIAL PROTECTION FUND', 'SOCIAL INSURANCE', 'INTERNATIONAL MONETARY FUND', 'WELLCOME TRUST',
           'KAUFFMAN', 'UNIVERSITY', 'CASEY FAMILY', 'AON COLLECTIVE', 'HP INC MASTER', 'FLORIDA RETIREMENT',
           'TEXAS MUNICIPAL', 'GENERAL PENSION')
FIIS = ('FIDELITY', 'BLACKROCK', 'WASATCH', 'SANDS CAPITAL', 'MATTHEWS', 'TEMPLETON', 'CAPITAL GROUP',
        'AMERICAN FUNDS', 'AMERICAN FDS', 'SMALLCAP WORLD', 'NEW WORLD FUND', 'EURO PACIFIC', 'ABERDEEN',
        'T ROWE', 'NORDEA', 'ASHOKA', 'INDIA ACORN', 'GQG', 'SCHRODER', 'NOMURA', 'AMUNDI', 'EASTSPRING',
        'ROBECO CAPITAL', 'REDWHEEL', 'RWC ', 'VANGUARD', 'VFTC', 'VIS PLC', 'MANULIFE', 'WILLIAM BLAIR',
        'JPMORGAN', 'OLD WESTBURY', 'MEDIOLANUM', 'METZLER', 'MALABAR', 'KADENSA', 'HBM ', 'MOBIUS',
        'MCP EMERGING', 'ST JAMES', 'ST. JAMES', 'WELLINGTON', 'PACE INTERNATIONAL', 'OP-INDIA', 'JSS ',
        'NEW INDIA INVESTMENT', 'THE INDIA FUND', 'FIAM', 'FGTFEBP', 'FMRC', 'FRST II', 'SUNAMERICA',
        'VIP INTL', 'CG TPT', 'OMNIS', 'OPTIMIX', 'EMERGING MARKETS', 'GOLDMAN SACHS FUNDS', 'GOLDMAN SACHS ETF',
        'GS INDIA', 'MERRILL LYNCH', 'RBC ', 'LYPTUS', 'DSP INDIA FUND', 'KOTAK FUNDS',
        'FRANKLIN TEMPLETON INVESTMENT', 'FRANKLIN TEMPLETON FUNDS', 'FTIF', 'FTVIPT', 'IPROFILE',
        'MARSHALL WACE', 'COHESION', 'DT FUND', 'GP EMERGING', 'PRUDENTIAL HONG KONG', 'PCA INDIA',
        'ABS DIRECT', 'APT UNIVERSAL', 'APT-UNIVERSAL', 'AMX CCF', 'BNP PARIBAS FUNDS', 'JNL ', 'LVIP',
        'DENDANA', 'EPIQ', 'KEDAARA', 'CLARUS', 'PANVIRA', 'BLEND FUND', 'LONG TERM EQUITY', 'UNICO',
        'ACM GLOBAL', 'PACIFIC ASSETS', 'HELIOS')
# entities of the same family/group — a deal between them is an internal transfer, not a signal
GROUPS = [('PI OPPORTUNITIES', 'PIONEER INVESTMENT', 'PRAZIM', 'AZIM PREMJI'), ('SERUM INSTITUTE', 'POONAWALLA'),
          ('ADANI ', 'ARDOUR', 'INFINITE TRADE'), ('JASTI', 'JASUB'), ('MTBJ', 'MUTB'),
          ('GALLANTT', 'SURYALAXMI', 'DINESH R AGARWAL', 'SANTOSH KUMAR AGRAWAL', 'SHREE SURABHI'), ('MINDA',),
          ('JSW ',), ('JAMNALAL', 'KAMALNAYAN', 'MADHUR SECURITIES', 'NIRAJ HOLDINGS', 'RAHUL SECURITIES',
                      'RUPA EQUITIES', 'SHEKHAR HOLDINGS', 'BACHHRAJ', 'ARYAMAN FAMILY'), ('BAYER',),
          ('TCI TRADING', 'XPS CARGO'), ('ZUARI',), ('DALMIA', 'KESHAV POWER', 'RAMA INVESTMENT'),
          ('SANOFI', 'HOECHST'), ('TRIDENT', 'MADHURAJ'), ('N.D.R', 'NDR '), ('ELECTROSTEEL', 'KEJRIWAL', 'WILCOX'),
          ('L & T', 'LARSEN', 'LTM LIMITED', 'L AND T'), ('KOTAK ',), ('CITIGROUP GLOBAL MARKETS',), ('SCHRODER',),
          ('PABRAI',), ('GOLDENDUNES',), ('NEXG', 'ARIZONA GLOBAL'), ('RASHESH', 'VENKATCHALAM'),
          ('AARABHI', 'RAJESH BHASKARAN'), ('ADITYA BIRLA REAL', 'AVA TRADING', 'RAMBARA'), ('WELSPUN',),
          ('MOTILAL OSWAL FOUNDATION', 'MOTILAL OSWAL HEALTHCARE'), ('MORGAN TERRASSEN', 'MORGANITE')]


def _has(n, keys):
    return any(k in n for k in keys)


def client_type(name):
    n = name.upper()
    if _has(n, ('MUTUAL', 'MUTUL FUND', 'FRANKLIN INDIA', 'NIPPON INDIA INVESTMENT UNIT', 'MOTILAL OSWAL LARGE',
                'MOTILAL OSWAL MULTI', 'EDELWEISS SMALL CAP FUND')):
        return MF
    if _has(n, ('INSURANCE', 'INSURNACE')):
        return INS
    if _has(n, PENSION):
        return PEN
    if _has(n, BROKER):
        return BRK
    if _has(n, PE):
        return PEV
    if _has(n, FIIS):
        return FII
    if _has(n, (' AIF', 'AIF ', 'PMS', 'ALTERNATIVES', 'ABAKKUS', 'BUOYANT', '3P INDIA', 'CARNELIAN', '360 ONE',
                'SVADHA', 'SINGULARITY', 'AMPERSAND', 'OLD BRIDGE', 'NEO REAL', 'NEO TREASURY', 'SANSHI',
                'INFRASTRUCTURE AND REAL ASSETS', 'KOTAK ALTERNATE', 'KOTAK INDIA COMMERCIAL',
                'KOTAK REAL ESTATE', 'KOTAK PERFORMING', 'FUND')):
        return AIF
    if _has(n, ('LIMITED', 'LTD', 'PRIVATE', 'LLP', 'PVT', 'TRUST', 'CORPORATION', 'COMPANY', 'ENTERPRISE',
                'HOLDING', 'INVESTMENT', 'CAPITAL', 'SECURITIES', 'FINANCE', ' AG', ' B.V.', ' BV', 'GMBH',
                'INC', 'LLC', 'PTE', 'FOUNDATION', 'TRADING', 'INDUSTRIES', '& CO')):
        return CO
    return IND


def _group(name):
    n = name.upper()
    for i, g in enumerate(GROUPS):
        if any(k in n for k in g):
            return i
    return None


def deal_types(rows):
    """(date, symbol) → (deal type, number of distinct institutional buyers)."""
    deals = collections.defaultdict(list)
    for r in rows:
        deals[(r[0], r[1])].append(r)
    out = {}
    for k, rs in deals.items():
        buys = [x for x in rs if x[4] == 'BUY']
        sells = [x for x in rs if x[4] == 'SELL']
        bt = [client_type(x[3]) for x in buys]
        stt = [client_type(x[3]) for x in sells]
        bg, sg = {_group(x[3]) for x in buys}, {_group(x[3]) for x in sells}
        if buys and sells and None not in bg | sg and bg == sg:
            dt = 'Internal / group transfer'
        elif PEV in stt:
            dt = 'PE / VC / strategic exit'
        elif stt and all(t == BRK for t in stt + bt):
            dt = 'Broker-to-broker swap'
        elif IND in stt or CO in stt:
            dt = 'Promoter / founder / corporate sale'
        elif any(t in INST for t in stt):
            dt = 'Fund selling to others'
        else:
            dt = 'Other'
        out[k] = (dt, len({x[3] for x, t in zip(buys, bt) if t in INST}))
    return out


# ── Data I/O ───────────────────────────────────────────────────────────────────
def google_client():
    scopes = ['https://www.googleapis.com/auth/spreadsheets']
    info = os.environ.get('GOOGLE_SERVICE_ACCOUNT_JSON')
    creds = (Credentials.from_service_account_info(json.loads(info), scopes=scopes) if info
             else Credentials.from_service_account_file(LOCAL_CREDS_PATH, scopes=scopes))
    return gspread.authorize(creds)


def _num(v):
    try:
        return float(str(v).replace(',', '').strip())
    except ValueError:
        return None


def _iso(d):
    """'2026-11-27', '27-NOV-2026' or a Sheets date serial → '2026-11-27' (None if not a date)."""
    if isinstance(d, (int, float)):
        return (date(1899, 12, 30) + timedelta(days=int(d))).isoformat()
    d = str(d).strip()
    for fmt in ('%Y-%m-%d', '%d-%b-%Y', '%d-%B-%Y'):     # %b/%B match any letter case
        try:
            return datetime.strptime(d, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def read_sheet_deals(ws):
    """Raw deals (A:G) already in the tab → [iso date, symbol, name, client, BUY/SELL, qty, price]."""
    vals = ws.get('A2:G', value_render_option='UNFORMATTED_VALUE')
    out = []
    for r in vals:
        if len(r) < 7 or not r[0]:
            continue
        d = _iso(r[0])
        if d:
            out.append([d, str(r[1]).strip(), str(r[2]).strip(), str(r[3]).strip(), str(r[4]).strip().upper(),
                        _num(r[5]), _num(r[6])])
    return out


def fetch_nse_block_file(retries=4):
    """NSE's official latest-day block deal file → raw deal rows (may be empty on a no-deal day)."""
    ctx = nse_data._CTX
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(NSE_BLOCK_URL, headers={
                'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
                              '(KHTML, like Gecko) Chrome/130.0 Safari/537.36',
                'Accept': 'text/csv,*/*', 'Accept-Language': 'en-US,en;q=0.9'})
            text = urllib.request.urlopen(req, timeout=30, context=ctx).read().decode('utf-8-sig', 'replace')
            rows = list(csv.reader(io.StringIO(text)))
            if not rows or 'symbol' not in ','.join(rows[0]).lower():
                raise ValueError(f"unexpected file content: {text[:120]!r}")
            out = []
            for r in rows[1:]:
                r = [c.strip() for c in r]
                if len(r) >= 7 and _iso(r[0]):
                    out.append([_iso(r[0]), r[1], r[2], r[3], r[4].upper(), _num(r[5]), _num(r[6])])
            return out
        except Exception as e:     # network / NSE hiccup → wait and retry
            last = e
            time.sleep(15 * (attempt + 1))
    raise RuntimeError(f"Could not download NSE block deals file: {last}")


def price_history(symbols, oldest):
    """Adjusted daily closes from NSE for every symbol + raw closes (for the deal-day discount)."""
    renames = nse_data.load_renames() or {}
    with ThreadPoolExecutor(nse_data.WORKERS) as ex:
        ents = dict(zip(symbols, ex.map(lambda s: nse_data._full_fetch(s, renames, oldest), symbols)))
    adj, raw = {}, {}
    for s, e in ents.items():
        df, _ = nse_data.adjusted_frame({'stocks': {s: e}}, s)
        if df is not None and len(df) >= 5:
            adj[s] = df['close']
            r = e['df']
            raw[s] = r[r['series'].isin(nse_data.PRICE_SERIES)]['close']
    m = nse_data._client()
    idx, end = [], None
    for _ in range(4):
        a = {'indexName': 'Nifty 500', 'months': 12}
        if end:
            a['endDate'] = end
        r = m.call('get_index_history', a)
        idx += r.get('data', [])
        end = r.get('next_end_date')
        if not end or r.get('from_date', '9999') <= oldest.isoformat():
            break
    index = pd.Series({pd.Timestamp(d['date']): d['close'] for d in idx}).sort_index()
    return adj, raw, index


# ── Calculations ───────────────────────────────────────────────────────────────
def _window(series, deal_day, n):
    """(entry close = first close AFTER the deal day, close n trading days later or latest)."""
    i = series.index.searchsorted(pd.Timestamp(deal_day), side='right')
    if i >= len(series):
        return None, None
    j = len(series) - 1 if n is None else i + n
    return float(series.iloc[i]), (float(series.iloc[j]) if j < len(series) else None)


def enrich(rows, adj, raw, index, action, mcap):
    info = deal_types(rows)
    out = []
    for d, sym, name, client, side, qty, px in rows:
        t = client_type(client)
        dt, ninst = info[(d, sym)]
        val = round(qty * px / 1e7, 2) if qty and px else ''
        disc = ''
        rs = raw.get(sym)
        if rs is not None and px:
            prev = rs[rs.index < pd.Timestamp(d)]
            if len(prev):
                disc = round((px / float(prev.iloc[-1]) - 1) * 100, 2)
        cols, entry = {}, ''
        s = adj.get(sym)
        for name_w, n in WINDOWS:
            e, x = _window(s, d, n) if s is not None else (None, None)
            ie, ix = _window(index, d, n)
            r = round((x / e - 1) * 100, 2) if e and x else ''
            ex = round((x / e - ix / ie) * 100, 2) if e and x and ie and ix else ''
            cols[name_w] = (r, ex)
            if name_w == '1W' and e:
                entry = round(e, 2)
        pct = round(val / mcap[sym] * 100, 3) if val and mcap.get(sym) else ''
        out.append([d, sym, name, client, side, qty, px, val, t, dt, ninst, pct, disc, entry,
                    cols['1W'][0], cols['1M'][0], cols['3M'][0], cols['TD'][0],
                    cols['1M'][1], cols['3M'][1], cols['TD'][1],
                    'Yes' if sym in action else '', action.get(sym, '')])
    out.sort(key=lambda x: (x[0], x[1], x[4], x[3]), reverse=True)
    return out


def _med(v):
    v = [x for x in v if x != '']
    return round(st.median(v), 1) if v else ''


def _beat(v):
    v = [x for x in v if x != '']
    return round(100 * sum(x > 0 for x in v) / len(v)) if v else ''


def _norm_inst(name):
    n = re.sub(r'[^A-Z ]', '', name.upper())
    w = [x for x in n.split() if x not in ('THE', 'LIMITED', 'LTD', 'PVT', 'PRIVATE', 'CO', 'COMPANY', 'FUND',
                                          'MUTUAL', 'INDIA', 'OF', 'ASSET', 'MANAGEMENT')]
    name = ' '.join(w[:2])
    name = {'HDFC STANDARD': 'HDFC LIFE', 'BAJAJ LIFE': 'BAJAJ LIFE'}.get(name, name)
    keep = {'HDFC', 'SBI', 'ICICI', 'HSBC', 'BNP', 'DSP', 'UTI', 'IIFL', 'LIC', 'NPS', 'LIFE'}
    return ' '.join(x if x in keep and x != 'LIFE' else x.title() for x in name.split())


def inst_key(client, ctype):
    """Investor name for rankings: same house but different investor → kept apart
    (Kotak Mahindra MF ≠ Kotak Mahindra Life ≠ Kotak Mahindra Bank)."""
    base = _norm_inst(client)
    if ctype == MF and not base.endswith('MF'):
        return base + ' MF'
    if ctype == INS and 'Life' not in base and 'Insurance' not in base:
        return base + ' Life/Ins'
    return base


def dashboard_tables(data):
    """Everything the dashboard shows, from the enriched rows."""
    skip = ('Internal / group transfer', 'Broker-to-broker swap')
    buys = [r for r in data if r[4] == 'BUY' and r[9] not in skip]

    def per_deal(group_key):          # one observation per (group, date, symbol)
        g = collections.defaultdict(dict)
        for r in buys:
            k = group_key(r)
            if k:
                g[k][(r[0], r[1])] = (r[18], r[19], r[20])
        return g

    def score(g, minn):
        rows = []
        for k, v in g.items():
            v = list(v.values())
            if len(v) < minn:
                continue
            rows.append([k, len(v), _med([x[0] for x in v]), _beat([x[0] for x in v]),
                         _med([x[1] for x in v]), _beat([x[1] for x in v]), _med([x[2] for x in v])])
        return sorted(rows, key=lambda x: -(x[4] if x[4] != '' else -999))

    by_type = score(per_deal(lambda r: r[8]), 3)
    by_inst = score(per_deal(lambda r: inst_key(r[3], r[8]) if r[8] in INST + (BRK,) else None),
                    MIN_DEALS_FOR_LEADERBOARD)
    by_deal = score(per_deal(lambda r: r[9]), 3)

    # monthly institutional buying (₹ Cr) by buyer type
    months = sorted({r[0][:7] for r in data})
    flow = {m: {t: 0.0 for t in INST} for m in months}
    for r in buys:
        if r[8] in INST and r[7] != '':
            flow[r[0][:7]][r[8]] += r[7]
    monthly = [[datetime.strptime(m, '%Y-%m').strftime('%b %Y')] + [round(flow[m][t]) for t in INST]
               for m in months]

    # most bought by institutions in the last RECENT_DAYS days
    cutoff = (datetime.now(IST).date() - timedelta(days=RECENT_DAYS)).isoformat()
    agg = collections.defaultdict(lambda: {'v': 0.0, 'n': set(), 'last': '', 'r': None})
    for r in buys:
        if r[0] >= cutoff and r[8] in INST and r[7] != '':
            a = agg[r[1]]
            a['v'] += r[7]
            a['n'].add(r[3])
            if r[0] >= a['last']:
                a['last'], a['r'] = r[0], r
    recent = sorted(([s, round(a['v']), len(a['n']), a['last'], a['r'][17], a['r'][20], a['r'][22]]
                     for s, a in agg.items()), key=lambda x: -x[1])
    inst_value = round(sum(r[7] for r in buys if r[8] in INST and r[7] != ''))

    # ── investor profiles: every named buyer with enough block buys ──────────────
    # P&L is a PAPER figure: ₹ bought × return from entry (next-day close) to today,
    # as if they still hold — exits below the disclosure limits are invisible.
    prof = collections.defaultdict(lambda: {'deals': {}, 'types': collections.Counter()})
    for r in buys:
        name = inst_key(r[3], r[8])
        p = prof[name]
        p['types'][r[8]] += 1
        d = p['deals'].setdefault((r[0], r[1]), {'v': 0.0, 'td': r[17], 'ex': r[20], 'sym': r[1], 'date': r[0]})
        d['v'] += r[7] or 0
    profiles = []
    for name, p in prof.items():
        ds = list(p['deals'].values())
        if len(ds) < MIN_DEALS_FOR_PROFILE:
            continue
        val = sum(d['v'] for d in ds)
        priced = [d for d in ds if d['td'] != '']
        pv = sum(d['v'] for d in priced)
        pnl = sum(d['v'] * d['td'] / 100 for d in priced)
        vwr = round(pnl / pv * 100, 1) if pv else ''
        best = max(priced, key=lambda d: d['td']) if priced else None
        worst = min(priced, key=lambda d: d['td']) if priced else None
        last = max(ds, key=lambda d: d['date'])
        profiles.append([name, p['types'].most_common(1)[0][0], len(ds), len({d['sym'] for d in ds}),
                         round(val), round(val / len(ds), 1), round(pnl), vwr,
                         _beat([d['td'] for d in ds]), _beat([d['ex'] for d in ds]),
                         f"{best['sym']} ({best['td']:+.0f}%)" if best else '',
                         f"{worst['sym']} ({worst['td']:+.0f}%)" if worst else '',
                         f"{last['date']} {last['sym']}"])
    profiles.sort(key=lambda x: -x[6])
    profitable = [[p[0], p[6], p[7], p[2]] for p in profiles][:15]            # by paper P&L ₹ Cr
    active = sorted(([p[0], p[2], p[4], p[3]] for p in profiles), key=lambda x: -x[1])[:15]

    # ── follow list: latest buys of the best institutions (by 3M vs market) ──────
    top_names = [r[0] for r in by_inst[:FOLLOW_TOP_N]]
    fcut = (datetime.now(IST).date() - timedelta(days=FOLLOW_DAYS)).isoformat()
    seen, follow = set(), []
    for r in buys:                                            # buys are newest first
        nm = inst_key(r[3], r[8])
        if nm in top_names and r[0] >= fcut and (nm, r[0], r[1]) not in seen:
            seen.add((nm, r[0], r[1]))
            follow.append([r[0], nm, f"#{top_names.index(nm) + 1}", r[1], r[7], r[17], r[20], r[22]])
    return by_type, by_inst, by_deal, monthly, recent, inst_value, profiles, profitable, active, follow


# ── Sheets writing ─────────────────────────────────────────────────────────────
def write_deals_tab(ws, data):
    ws.clear()
    ws.resize(rows=len(data) + 1, cols=len(HEADER))
    ws.update(range_name=f"A1:W{len(data) + 1}", values=[HEADER] + data, value_input_option='RAW')
    ws.freeze(rows=1, cols=2)
    ws.format('A1:W1', {'textFormat': {'bold': True}, 'wrapStrategy': 'WRAP'})
    ws.set_basic_filter(f"A1:W{len(data) + 1}")


def _rgb(hexc):
    h = hexc.lstrip('#')
    return {'red': int(h[0:2], 16) / 255, 'green': int(h[2:4], 16) / 255, 'blue': int(h[4:6], 16) / 255}


def _rng(sid, r0, r1, c0, c1):
    return {'sources': [{'sheetId': sid, 'startRowIndex': r0, 'endRowIndex': r1,
                         'startColumnIndex': c0, 'endColumnIndex': c1}]}


def _bar_chart(sid, title, r0, n, label_col, val_col, anchor_row, x_title, horizontal=True):
    return {'addChart': {'chart': {
        'spec': {'title': title, 'titleTextFormat': {'bold': True},
                 'basicChart': {
                     'chartType': 'BAR' if horizontal else 'COLUMN', 'legendPosition': 'NO_LEGEND',
                     'headerCount': 0,
                     'axis': [{'position': 'BOTTOM_AXIS', 'title': x_title if horizontal else ''},
                              {'position': 'LEFT_AXIS', 'title': '' if horizontal else x_title}],
                     'domains': [{'domain': {'sourceRange': _rng(sid, r0, r0 + n, label_col, label_col + 1)}}],
                     'series': [{'series': {'sourceRange': _rng(sid, r0, r0 + n, val_col, val_col + 1)},
                                 'targetAxis': 'BOTTOM_AXIS' if horizontal else 'LEFT_AXIS',
                                 'colorStyle': {'rgbColor': _rgb(SERIES[0])},
                                 'dataLabel': {'type': 'DATA', 'placement': 'OUTSIDE_END'}}]}},
        'position': {'overlayPosition': {'anchorCell': {'sheetId': sid, 'rowIndex': anchor_row, 'columnIndex': 9},
                                         'widthPixels': 620, 'heightPixels': max(260, 26 * n + 90)}}}}}


def write_dashboard(sp, data, added, last_deal):
    by_type, by_inst, by_deal, monthly, recent, inst_value, profiles, profitable, active, follow = dashboard_tables(data)
    try:
        ws = sp.worksheet(DASH_TAB)
    except gspread.WorksheetNotFound:
        ws = sp.add_worksheet(DASH_TAB, rows=600, cols=20)
    needed = 150 + len(by_type) + len(by_inst) + len(monthly) + len(recent) + len(follow) + len(profiles) + 200
    if ws.row_count < needed:                        # the dashboard grows as data accumulates
        ws.resize(rows=needed)
    sid = ws.id
    meta = sp.fetch_sheet_metadata()
    old_charts = [c['chartId'] for s in meta['sheets'] if s['properties']['sheetId'] == sid
                  for c in s.get('charts', [])]
    reqs = [{'deleteEmbeddedObject': {'objectId': c}} for c in old_charts]
    reqs.append({'unmergeCells': {'range': {'sheetId': sid}}})
    sp.batch_update({'requests': reqs})
    ws.clear()

    blocks, fmt_rows, charts = [], [], []
    row = 0

    def put(r, values):
        blocks.append({'range': gspread.utils.rowcol_to_a1(r + 1, 1), 'values': values})

    put(0, [['Block Deals Dashboard — who is worth following'],
            [f"Updated {datetime.now(IST).strftime('%d %b %Y %H:%M')} IST · {len(data)} deals since "
             f"{min(r[0] for r in data)} · latest deal day {last_deal} · {added} new deals this run"],
            ['Returns are what a FOLLOWER could earn: entry at the close of the day AFTER the deal '
             '(deals are published after market close). "vs Nifty 500" = stock return minus index return, '
             'in percentage points. Internal/group transfers and broker swaps are excluded.'],
            [],
            ['Deals tracked', len(data)],
            ['Institutional block buying since Jan (₹ Cr)', inst_value],
            [f'Stocks bought by institutions, last {RECENT_DAYS} days', len(recent)]])
    fmt_rows += [(0, 'title'), (4, 'kpi'), (5, 'kpi'), (6, 'kpi')]
    row = 8

    def section(title, header, rows, chart=None):
        nonlocal row
        put(row, [[title], header] + rows)
        fmt_rows.append((row, 'h2'))
        fmt_rows.append((row + 1, 'header'))
        chart_rows = 0
        if chart:
            c = chart(row + 2, len(rows), row)
            charts.append(c)
            chart_rows = c['addChart']['chart']['position']['overlayPosition']['heightPixels'] // 21 + 2
        row += max(len(rows) + 3, chart_rows)

    hdr = ['Name', 'Deals', '1M vs Nifty 500 (pp)', 'Beat market 1M %', '3M vs Nifty 500 (pp)',
           'Beat market 3M %', 'To date vs Nifty 500 (pp)']
    section('1 · Which TYPE of buyer is worth following (median, per deal)', hdr, by_type,
            lambda r0, n, a: _bar_chart(sid, '3-month return vs Nifty 500 after the deal, by buyer type (pp)',
                                        r0, n, 0, 4, a, 'percentage points vs Nifty 500'))
    section(f'2 · Institution leaderboard (≥{MIN_DEALS_FOR_LEADERBOARD} separate deals) — note: big deals '
            f'have many of these buyers together, so rankings overlap', hdr, by_inst,
            lambda r0, n, a: _bar_chart(sid, '3-month return vs Nifty 500 after their block buys (pp)',
                                        r0, n, 0, 4, a, 'percentage points vs Nifty 500'))
    section('3 · Most PROFITABLE investors — paper P&L if they still hold (₹ Cr = ₹ bought × return to date)',
            ['Investor', 'Paper P&L (₹ Cr)', 'Value-weighted return to date %', 'Block buys'], profitable,
            lambda r0, n, a: _bar_chart(sid, 'Paper profit on block buys so far (₹ Cr)', r0, n, 0, 1, a, '₹ Cr'))
    section('4 · Most ACTIVE investors — number of block buys', ['Investor', 'Block buys', '₹ Cr bought',
            'Different stocks'], active,
            lambda r0, n, a: _bar_chart(sid, 'Number of block buys since Jan', r0, n, 0, 1, a, 'block buys'))
    section(f'5 · FOLLOW LIST — latest buys (last {FOLLOW_DAYS} days) by the top {FOLLOW_TOP_N} institutions '
            f'of the leaderboard', ['Date', 'Institution', 'Rank', 'Symbol', '₹ Cr', 'Return since %',
                                    'vs Nifty 500 (pp)', 'Scanner Action'],
            follow or [['No buys by the top institutions in this window']])
    mh = ['Month'] + list(INST)
    put(row, [['6 · Institutional block BUYING per month (₹ Cr) — where the big money is going'], mh] + monthly)
    fmt_rows += [(row, 'h2'), (row + 1, 'header')]
    r0 = row + 2
    charts.append({'addChart': {'chart': {
        'spec': {'title': 'Institutional block buying per month (₹ Cr)', 'titleTextFormat': {'bold': True},
                 'basicChart': {
                     'chartType': 'COLUMN', 'stackedType': 'STACKED', 'legendPosition': 'BOTTOM_LEGEND',
                     'headerCount': 1,
                     'axis': [{'position': 'BOTTOM_AXIS', 'title': ''}, {'position': 'LEFT_AXIS', 'title': '₹ Cr'}],
                     'domains': [{'domain': {'sourceRange': _rng(sid, r0 - 1, r0 + len(monthly), 0, 1)}}],
                     'series': [{'series': {'sourceRange': _rng(sid, r0 - 1, r0 + len(monthly), i + 1, i + 2)},
                                 'targetAxis': 'LEFT_AXIS', 'colorStyle': {'rgbColor': _rgb(SERIES[i])}}
                                for i in range(len(INST))]}},
        'position': {'overlayPosition': {'anchorCell': {'sheetId': sid, 'rowIndex': row, 'columnIndex': 9},
                                         'widthPixels': 620, 'heightPixels': 380}}}}})
    row += max(len(monthly) + 3, 20)
    top = recent[:15]
    section(f'7 · Most bought by institutions — last {RECENT_DAYS} days (with your scanner\'s Action)',
            ['Symbol', 'Institutional buying (₹ Cr)', 'Institutions', 'Last deal', 'Return since last deal %',
             'vs Nifty 500 (pp)', 'Scanner Action'], recent,
            lambda r0, n, a: _bar_chart(sid, f'Top {len(top)}: institutional block buying, last {RECENT_DAYS} '
                                             f'days (₹ Cr)', r0, len(top), 0, 1, a, '₹ Cr'))
    section('8 · Does the TYPE of deal matter?', hdr, by_deal)
    section(f'9 · INVESTOR PROFILES — everyone with ≥{MIN_DEALS_FOR_PROFILE} block buys (sorted by paper P&L)',
            ['Investor', 'Main type', 'Block buys', 'Stocks', '₹ Cr bought', 'Avg deal (₹ Cr)',
             'Paper P&L (₹ Cr)', 'Value-weighted return %', 'Win rate % (up since)', 'Beat Nifty 500 %',
             'Best pick', 'Worst pick', 'Last buy'], profiles)

    ws.batch_update(blocks, value_input_option='RAW')
    f = [{'repeatCell': {'range': {'sheetId': sid, 'startRowIndex': 0, 'endRowIndex': 600,
                                   'startColumnIndex': 0, 'endColumnIndex': 14},
                         'cell': {'userEnteredFormat': {'textFormat': {'fontSize': 10}}},
                         'fields': 'userEnteredFormat.textFormat'}},
         {'updateDimensionProperties': {'range': {'sheetId': sid, 'dimension': 'COLUMNS', 'startIndex': 0,
                                                  'endIndex': 1}, 'properties': {'pixelSize': 300},
                                        'fields': 'pixelSize'}},
         {'updateDimensionProperties': {'range': {'sheetId': sid, 'dimension': 'COLUMNS', 'startIndex': 1,
                                                  'endIndex': 14}, 'properties': {'pixelSize': 115},
                                        'fields': 'pixelSize'}}]
    styles = {'title': {'textFormat': {'bold': True, 'fontSize': 16}},
              'h2': {'textFormat': {'bold': True, 'fontSize': 12}},
              'header': {'textFormat': {'bold': True}, 'wrapStrategy': 'WRAP',
                         'backgroundColor': {'red': .94, 'green': .94, 'blue': .94}},
              'kpi': {'textFormat': {'bold': True, 'fontSize': 11}}}
    for r, kind in fmt_rows:
        f.append({'repeatCell': {'range': {'sheetId': sid, 'startRowIndex': r, 'endRowIndex': r + 1,
                                           'startColumnIndex': 0, 'endColumnIndex': 14},
                                 'cell': {'userEnteredFormat': styles[kind]},
                                 'fields': 'userEnteredFormat(textFormat,wrapStrategy,backgroundColor)'}})
    sp.batch_update({'requests': f + charts})


# ── Main ───────────────────────────────────────────────────────────────────────
def main():
    t0 = time.time()
    gc = google_client()
    sp = gc.open_by_key(DEALS_SPREADSHEET)
    ws = sp.worksheet(DEALS_TAB)
    rows = read_sheet_deals(ws)
    have_dates = {r[0] for r in rows}
    print(f"Sheet has {len(rows)} deals over {len(have_dates)} days")

    added = 0
    if '--no-fetch' not in sys.argv:
        new = fetch_nse_block_file()
        new_dates = sorted({r[0] for r in new} - have_dates)
        fresh = [r for r in new if r[0] in new_dates]
        rows += fresh
        added = len(fresh)
        print(f"NSE file: {len(new)} deals, dates {sorted({r[0] for r in new})} → added {added} "
              f"({'new day ' + ', '.join(new_dates) if new_dates else 'already in sheet / no deals'})")
    if not rows:
        print("No deals at all — nothing to do")
        return

    oldest = date.fromisoformat(min(r[0] for r in rows)) - timedelta(days=20)
    symbols = sorted({r[1] for r in rows})
    adj, raw, index = price_history(symbols, oldest)
    print(f"Prices for {len(adj)}/{len(symbols)} stocks, Nifty 500 index {len(index)} days")

    scan = gc.open_by_key(SCANNER_SPREADSHEET).worksheet(SCANNER_TAB).get(
        'B2:O502', value_render_option='UNFORMATTED_VALUE')
    action = {r[0]: (r[13] if len(r) > 13 else '') for r in scan if r}
    mcap = {r[0]: (_num(r[3]) if len(r) > 3 else None) for r in scan if r}

    data = enrich(rows, adj, raw, index, action, mcap)
    write_deals_tab(ws, data)
    write_dashboard(sp, data, added, max(r[0] for r in rows))
    print(f"Done: {len(data)} deals written, dashboard rebuilt in {time.time() - t0:.0f}s")


if __name__ == '__main__':
    main()
