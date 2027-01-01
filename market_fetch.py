"""Bounded, serial market-data recovery; no changes to return calculations."""
import math
import time
from pathlib import Path
import pandas as pd


def _normalize(frame, target):
    d = frame.copy().dropna(subset=['Close'])
    d.index = pd.to_datetime(d.index).tz_localize(None).normalize()
    return d.loc[d.index <= target].sort_index()


def _valid_last_ohlc(d):
    try:
        return not d.empty and not d.index.has_duplicates and all(
            math.isfinite(float(d.iloc[-1][col])) for col in ('Open','High','Low','Close'))
    except (KeyError, ValueError, TypeError):
        return False

def _download(download, tickers):
    # yfinance shares SQLite cookie/timezone caches. Avoid concurrent access
    # within a batch, including the individual recovery requests.
    return download(tickers, period='2y', interval='1d', auto_adjust=True,
                    group_by='ticker', threads=False, progress=False, timeout=10)


def fetch_market_data(tickers, target, cache, download, *, sleep=time.sleep,
                      clock=time.monotonic, retry_budget=180, reuse_current_cache=False):
    cache = Path(cache)
    cache.mkdir(exist_ok=True)
    data, fallback, pending = {}, {}, set(tickers)

    def accept(raw, t, batch_size):
        d = _normalize(raw[t] if isinstance(raw.columns, pd.MultiIndex)
                       else raw if batch_size == 1 else pd.DataFrame(), target)
        if d.empty:
            raise ValueError('no usable data')
        if d.index.max() != target:
            if t not in fallback or d.index.max() > fallback[t].index.max():
                fallback[t] = d
            raise ValueError(f'latest row {d.index.max().date()} != {target.date()}')
        if reuse_current_cache and not _valid_last_ohlc(d):
            raise ValueError('invalid target OHLC')
        # Atomic write: an interrupted download/write cannot truncate valid cache.
        p = cache / (t + '.csv')
        tmp = p.with_suffix('.csv.tmp')
        d.to_csv(tmp)
        tmp.replace(p)
        data[t] = d
        pending.discard(t)

    def request(batch, label):
        print(label, batch, flush=True)
        try:
            raw = _download(download, batch)
        except Exception as e:
            print(f'{label} download failed: {e!r}', flush=True)
            return
        for t in batch:
            try:
                accept(raw, t, len(batch))
            except Exception as e:
                print(f'{label} {t}: {e!r}', flush=True)

    # In the afternoon retry, retain only validated same-session cache rows.
    # Normal morning runs continue to fetch every ticker as before.
    if reuse_current_cache:
        for t in tickers:
            try:
                raw = pd.read_csv(cache/(t+'.csv'), index_col=0, parse_dates=True)
                if pd.to_datetime(raw.index).tz_localize(None).normalize().max() != target:
                    continue
                d = _normalize(raw, target)
                if d.empty or d.index.max() != target or not _valid_last_ohlc(d):
                    continue
                data[t] = d
                pending.discard(t)
                print(f'Confirmed same-session cache {t}: {target.date()}', flush=True)
            except (OSError, ValueError, TypeError, KeyError):
                continue
    reused = len(data)
    initial = [t for t in tickers if t in pending]
    for i in range(0, len(initial), 5):
        request(initial[i:i+5], '取得:')

    deadline = clock() + retry_budget
    for nth, delay in enumerate((2, 5), 1):
        if not pending or clock() + delay >= deadline:
            break
        sleep(delay)
        for t in tickers:
            if t not in pending:
                continue
            if clock() >= deadline:
                break
            request([t], f'再取得 {nth}/2:')
    errors = [t for t in tickers if t in pending]
    for t in errors:
        d = fallback.get(t)
        try:
            old = _normalize(pd.read_csv(cache/(t+'.csv'), index_col=0,
                                         parse_dates=True), target)
            if reuse_current_cache and not old.empty and old.index.max() == target and not _valid_last_ohlc(old):
                old = old.loc[old.index < target]
            if not old.empty and (d is None or old.index.max() >= d.index.max()):
                d = old
        except Exception as e:
            print(f'Cache unavailable {t}: {e!r}', flush=True)
        if d is not None and not d.empty:
            data[t] = d
            print(f'Fallback {t}: {d.index.max().date()}', flush=True)
    print(f'取得結果: fresh={len(tickers)-len(errors)}/{len(tickers)}, '
          f'confirmed_cache={reused}, fallback/failed={errors}', flush=True)
    return data, errors
