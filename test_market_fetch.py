import tempfile
import unittest
from pathlib import Path
import pandas as pd
from market_fetch import fetch_market_data

DAY = pd.Timestamp('2026-12-21')
PREV = DAY - pd.Timedelta(days=3)

def frame(day=DAY, value=100):
    return pd.DataFrame({'Open':[value], 'High':[value], 'Low':[value],
                         'Close':[value]}, index=[day])

class FetchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.cache = Path(self.temp.name)
        self.calls = []
        self.delays = []
    def tearDown(self):
        self.temp.cleanup()
    def run_fetch(self, tickers, mock, **kw):
        def download(batch, **kwargs):
            self.assertFalse(kwargs['threads'])
            self.assertTrue(kwargs['auto_adjust'])
            self.calls.append(tuple(batch))
            return mock(batch)
        return fetch_market_data(tickers, DAY, self.cache, download,
                                 sleep=self.delays.append, **kw)
    def test_retry_failed_ticker_only(self):
        def mock(batch):
            if len(batch)>1:
                return pd.concat({'QQQ':frame(), 'SPY':frame(value=float('nan'))},axis=1)
            return frame(value=101)
        data, errors = self.run_fetch(['SPY','QQQ'],mock)
        self.assertEqual(self.calls,[('SPY','QQQ'),('SPY',)])
        self.assertEqual(errors,[])
        self.assertEqual(data['SPY'].Close.iloc[-1],101)
    def test_stale_is_not_success_and_preserves_cache(self):
        path=self.cache/'SPY.csv'
        frame(PREV,97).to_csv(path)
        before=path.read_bytes()
        data, errors=self.run_fetch(['SPY'],lambda b:frame(PREV,96))
        self.assertEqual(errors,['SPY'])
        self.assertEqual(data['SPY'].Close.iloc[-1],97)
        self.assertEqual(path.read_bytes(),before)
        self.assertEqual(len(self.calls),3)
    def test_second_retry_recovers_after_database_lock(self):
        def mock(batch):
            if len(self.calls)<3: raise RuntimeError('database is locked')
            return pd.concat({'SPY':frame()},axis=1)
        data,errors=self.run_fetch(['SPY'],mock)
        self.assertEqual(errors,[])
        self.assertEqual(len(self.calls),3)
        self.assertEqual(self.delays,[2,5])
    def test_all_missing_bounded_and_no_false_fresh(self):
        data,errors=self.run_fetch(['SPY','QQQ'],lambda b:pd.DataFrame())
        self.assertEqual(data,{})
        self.assertEqual(errors,['SPY','QQQ'])
        self.assertEqual(len(self.calls),5)
    def test_retry_budget_zero(self):
        data,errors=self.run_fetch(['SPY'],lambda b:frame(PREV),retry_budget=0)
        self.assertEqual(errors,['SPY'])
        self.assertEqual(len(self.calls),1)
        self.assertEqual(data['SPY'].index.max(),PREV)
    def test_fresh_ignores_future_and_caches_only_target(self):
        raw=pd.concat([frame(DAY,90),frame(DAY+pd.Timedelta(days=1),110)])
        data,errors=self.run_fetch(['SPY'],lambda b:raw)
        self.assertEqual(errors,[])
        self.assertEqual(data['SPY'].index.max(),DAY)
        self.assertEqual(len(self.calls),1)

    def test_afternoon_only_fetches_missing(self):
        frame().to_csv(self.cache/'QQQ.csv')
        frame(PREV).to_csv(self.cache/'SPY.csv')
        data,errors=self.run_fetch(['SPY','QQQ'],lambda b:frame(value=101),reuse_current_cache=True)
        self.assertEqual(self.calls,[('SPY',)])
        self.assertEqual(errors,[])
        self.assertEqual(data['QQQ'].Close.iloc[-1],100)
        self.assertEqual(data['SPY'].Close.iloc[-1],101)
    def test_afternoon_all_current_no_network(self):
        for t in ['SPY','QQQ']: frame().to_csv(self.cache/(t+'.csv'))
        data,errors=self.run_fetch(['SPY','QQQ'],lambda b:self.fail('unexpected download'),reuse_current_cache=True)
        self.assertEqual(self.calls,[])
        self.assertEqual(errors,[])
        self.assertEqual(set(data),{'SPY','QQQ'})
    def test_afternoon_bad_or_future_cache_retries(self):
        d=frame();d.loc[DAY,'Open']=float('nan');d.to_csv(self.cache/'SPY.csv')
        frame(DAY+pd.Timedelta(days=1)).to_csv(self.cache/'QQQ.csv')
        def mock(batch): return pd.concat({t:frame(value=101) for t in batch},axis=1)
        data,errors=self.run_fetch(['SPY','QQQ'],mock,reuse_current_cache=True)
        self.assertEqual(self.calls,[('SPY','QQQ')])
        self.assertEqual(errors,[])
    def test_afternoon_invalid_ohlc_not_published_as_current(self):
        d=frame();d.loc[DAY,'Open']=float('nan')
        pd.concat([frame(PREV),d]).to_csv(self.cache/'SPY.csv')
        data,errors=self.run_fetch(['SPY'],lambda b:d,reuse_current_cache=True,retry_budget=0)
        self.assertEqual(errors,['SPY'])
        self.assertEqual(data['SPY'].index.max(),PREV)
    def test_morning_refreshes_current_cache(self):
        frame().to_csv(self.cache/'SPY.csv')
        data,errors=self.run_fetch(['SPY'],lambda b:frame(value=101))
        self.assertEqual(self.calls,[('SPY',)])
        self.assertEqual(data['SPY'].Close.iloc[-1],101)

if __name__ == '__main__':
    unittest.main()
