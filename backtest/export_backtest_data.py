"""
Export data for the block-deal backtest page (backtest/index.html → backtest/data.json).

  python3 backtest/export_backtest_data.py

Reads every deal from the "Block Deals" tab (raw columns + client type + deal type), downloads
split/bonus-adjusted daily OHLC from NSE for every stock involved plus the Nifty 50 / Nifty 500,
and writes one JSON file the page loads. Prices are on one shared trading-day calendar.

data.json layout
  asOf        latest trading day in the prices
  days        ['2026-01-01', ...] trading days (index calendar)
  idx         {'n50': [close per day], 'n500': [...]}
  stocks      {SYMBOL: {'o': [...], 'h': [...], 'l': [...], 'c': [...], 'f': raw/adjusted factor per day
                        or omitted when always 1}}  — null where the stock did not trade
  clients     [[raw name, client type, grouped investor name], ...]
  deals       [[day index, symbol, client index, 'B'|'S', value ₹ Cr, deal type], ...]  (sorted by day)
"""
import json
import os
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import pandas as pd  # noqa: E402

import block_deals as B  # noqa: E402
import nse_data  # noqa: E402


def main():
    gc = B.google_client()
    ws = gc.open_by_key(B.DEALS_SPREADSHEET).worksheet(B.DEALS_TAB)
    rows = B.read_sheet_deals(ws)
    info = B.deal_types(rows)
    print(f"{len(rows)} deals {min(r[0] for r in rows)} → {max(r[0] for r in rows)}")

    oldest = date.fromisoformat(min(r[0] for r in rows)) - timedelta(days=10)
    symbols = sorted({r[1] for r in rows})
    renames = nse_data.load_renames() or {}
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(nse_data.WORKERS) as ex:
        ents = dict(zip(symbols, ex.map(lambda s: nse_data._full_fetch(s, renames, oldest), symbols)))

    n50 = B.index_history('Nifty 50', oldest)
    n500 = B.index_history('Nifty 500', oldest)
    cal = n500.index[n500.index >= pd.Timestamp(oldest)]
    days = [d.date().isoformat() for d in cal]

    def arr(s, nd=2):
        s = s.reindex(cal)
        return [None if pd.isna(v) else round(float(v), nd) for v in s]

    stocks, missing = {}, []
    for sym, e in ents.items():
        df, _ = nse_data.adjusted_frame({'stocks': {sym: e}}, sym)
        if df is None or len(df) < 2:
            missing.append(sym)
            continue
        df = df[~df.index.duplicated(keep='last')]
        raw = e['df']
        raw = raw[raw['series'].isin(nse_data.PRICE_SERIES)]
        raw = raw[~raw.index.duplicated(keep='last')]['close']
        rec = {k: arr(df[c]) for k, c in (('o', 'open'), ('h', 'high'), ('l', 'low'), ('c', 'close'))}
        f = (raw.reindex(df.index) / df['close']).round(4)
        if (f.dropna() - 1).abs().max() > 1e-3:
            rec['f'] = arr(f, 4)
        stocks[sym] = rec

    day_ix = {d: i for i, d in enumerate(days)}
    clients, cix, deals = [], {}, []
    for d, sym, name, client, side, qty, px in sorted(rows):
        if d not in day_ix:
            continue
        if client not in cix:
            t = B.client_type(client)
            cix[client] = len(clients)
            clients.append([client, t, B.inst_key(client, t)])
        val = round(qty * px / 1e7, 2) if qty and px else 0
        deals.append([day_ix[d], sym, cix[client], 'B' if side == 'BUY' else 'S', val, info[(d, sym)][0]])

    out = {'asOf': days[-1], 'days': days, 'idx': {'n50': arr(n50), 'n500': arr(n500)},
           'stocks': stocks, 'clients': clients, 'deals': deals}
    path = os.path.join(HERE, 'data.json')
    with open(path, 'w') as fh:
        json.dump(out, fh, separators=(',', ':'))
    print(f"wrote {path}: {len(deals)} deals, {len(clients)} clients, {len(stocks)} stocks, "
          f"{len(days)} days, {os.path.getsize(path) / 1e6:.2f} MB; no prices for {missing}")


if __name__ == '__main__':
    main()
