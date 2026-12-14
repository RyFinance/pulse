import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import desk


class DeskTests(unittest.TestCase):
    def test_empty_start(self):
        with tempfile.TemporaryDirectory() as d, patch.object(desk,'OUT',Path(d)):
            self.assertIn('const data={"posts": []',desk.page('/crypto'))
            self.assertIn('"scan": null',desk.page('/swing'))

    def test_markets_remain_distinct_and_data_is_escaped(self):
        with tempfile.TemporaryDirectory() as d, patch.object(desk,'OUT',Path(d)):
            root=Path(d)
            (root/'news.json').write_text(json.dumps({'leads':[{'coin':'ABC','score':70}],'posts':['</script><script>bad()']}))
            (root/'rankings.json').write_text(json.dumps({'results':[{'ticker':'ABC','score':90}]}))
            with patch.object(desk,'ROOT',root):
                self.assertEqual([(r['market'],r['score']) for r in desk.highlights()],[('equities',90),('crypto',70)])
            self.assertNotIn('</script><script>bad()',desk.page('/crypto'))

    def test_reject_unknown_worker(self):
        with self.assertRaises(ValueError):
            desk.lookup({'ticker':'BTC','mode':'other'})

    def test_http_bridge(self):
        import server
        import threading
        from http.client import HTTPConnection
        with server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler) as http:
            threading.Thread(target=http.serve_forever,daemon=True).start()
            try:
                def post(path, headers):
                    conn=HTTPConnection(*http.server_address,timeout=3)
                    conn.request('POST','/api/desk/'+path,'{"mode":"market","ticker":"BTC"}',headers)
                    response=conn.getresponse()
                    result=response.status,json.loads(response.read())
                    conn.close()
                    return result
                with patch.object(desk,'lookup',return_value={'price':123}),patch.object(desk,'refresh') as refresh:
                    self.assertEqual(post('lookup',{})[0],403)
                    self.assertEqual(post('lookup',{'X-Pulse':'desk'}),(200,{'price':123}))
                    self.assertEqual(post('crypto',{'X-Pulse':'desk'})[0],202)
                    refresh.assert_called_once_with('crypto')
            finally:
                http.shutdown()
