import time
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import pirates.uberdog.ClientServicesManagerUD as csm_mod


class CSMAsyncHttpTests(unittest.TestCase):
    def test_execute_http_request_passes_explicit_timeout(self):
        fake_resp = MagicMock()
        fake_resp.read.return_value = b'Success'
        with patch.object(csm_mod, 'accountServerEndpoint', 'http://127.0.0.1/'), \
                patch.object(csm_mod.urllib.request, 'urlopen', return_value=fake_resp) as mock_open:
            res = csm_mod.executeHttpRequest('names/append', timeout=3.5, ID='1', Name='Test')
            self.assertEqual(res, 'Success')
            self.assertEqual(mock_open.call_args.kwargs.get('timeout'), 3.5)

    def test_remote_account_db_async_name_request_is_non_blocking_and_bounded(self):
        csm = SimpleNamespace(air=SimpleNamespace())
        with patch.object(csm_mod.AccountDB, '__init__', lambda self, c: None):
            db = csm_mod.RemoteAccountDB(csm)
        try:
            results = []
            def slow_http(avId, name):
                time.sleep(0.05)
                return 'Success'
            db.addNameRequest = slow_http

            t0 = time.perf_counter()
            db.addNameRequestAsync(101, 'Blackbeard', results.append)
            dispatch_ms = (time.perf_counter() - t0) * 1000.0
            # Must return to event loop immediately without waiting for the 50ms sleep.
            self.assertLess(dispatch_ms, 25.0)
            self.assertEqual(len(db.pending), 1)

            # Pump taskMgr until the future finishes.
            deadline = time.perf_counter() + 2.0
            while not results and time.perf_counter() < deadline:
                taskMgr.step()
                time.sleep(0.005)
            self.assertEqual(results, ['Success'])
            self.assertEqual(len(db.pending), 0)

            # Queue saturation returns fallback immediately without submitting.
            for i in range(32):
                db.pending[object()] = f'dummy-{i}'
            overflow = []
            db.addNameRequestAsync(102, 'Overflow', overflow.append)
            self.assertEqual(overflow, [None])
            db.pending.clear()
        finally:
            db.executor.shutdown(wait=False, cancel_futures=True)


if __name__ == '__main__':
    unittest.main()
