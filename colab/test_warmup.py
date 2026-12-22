# 離線測試：開機暖機（2026-12-22 開機後第一題等了 62 秒）
import ast
import io
import json
import os
import tempfile
import time
import unittest
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, 'colab_tunnel_setup.py'), encoding='utf-8').read()
ns = {'time': time, 'json': json, 'urllib': urllib}
for node in ast.parse(SRC).body:
    if isinstance(node, ast.FunctionDef) and node.name in ('warm_up', 'read_into_ram'):
        exec(compile(ast.Module([node], []), 'colab_tunnel_setup.py', 'exec'), ns)


class TestWarmUp(unittest.TestCase):
    def run_with(self, opener):
        logs = []
        ok = ns['warm_up']('m', 'hi', opener=opener, log=lambda *a, **k: logs.append(' '.join(map(str, a))))
        return ok, logs

    def test_really_asks_the_model(self):
        sent = []

        def opener(req, timeout):
            sent.append(json.loads(req.data))
            return io.BytesIO(b'{}')
        ok, logs = self.run_with(opener)
        self.assertTrue(ok)
        self.assertEqual(sent[0]['prompt'], 'hi')  # 沒有 prompt 的話 Ollama 只載入、不會真的讀進來
        self.assertEqual(sent[0]['keep_alive'], -1)
        self.assertIn('暖機完成', logs[0])

    def test_reads_whole_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'blob')
            with open(p, 'wb') as f:
                f.write(b'x' * 1003)
            self.assertEqual(ns['read_into_ram']([p], chunk=100), 1003)  # 最後不滿一格也要讀到
        self.assertEqual(ns['read_into_ram']([]), 0)

    def test_failure_does_not_stop_startup(self):
        def opener(req, timeout):
            raise OSError('timed out')
        ok, logs = self.run_with(opener)
        self.assertFalse(ok)
        self.assertIn('不影響使用', logs[0])

    def test_runs_in_background_before_tunnel(self):
        self.assertLess(SRC.index('Thread(target=warm_up'), SRC.index('# 3. Cloudflare'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
