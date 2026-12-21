# 離線測試：主格子最後的「守門」迴圈（2026-12-22 使用者要 Colab 不要閒置斷線）
import ast
import os
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = open(os.path.join(HERE, 'colab_tunnel_setup.py'), encoding='utf-8').read()
ns = {'time': time, 'public_ok': None, 'new_tunnel': None}
for node in ast.parse(SRC).body:
    if isinstance(node, ast.FunctionDef) and node.name in ('watch', 'env_line', 'tw_now'):
        exec(compile(ast.Module([node], []), 'colab_tunnel_setup.py', 'exec'), ns)
watch, env_line = ns['watch'], ns['env_line']
URL1 = 'https://old-dead-one.trycloudflare.com'
URL2 = 'https://this-tunnel-does-not-exist-xyz.trycloudflare.com'


class Clock:
    def __init__(self):
        self.t = 0.0

    def sleep(self, s):
        self.t += s

    def now(self):
        return self.t


def run(results, retunnel_urls=(), rounds=None, **kw):
    clock, logs, calls = Clock(), [], []
    results = list(results)
    urls = list(retunnel_urls)

    def check(u, k):
        calls.append(u)
        return results.pop(0) if results else True

    def retunnel():
        return urls.pop(0) if urls else None

    u = watch(URL1, 'sk-test', check=check, retunnel=retunnel, sleep=clock.sleep, clock=clock.now,
              log=lambda *a, **k: logs.append(' '.join(map(str, a))), max_rounds=rounds or len(results) or 3, **kw)
    return u, logs, calls


class TestWatch(unittest.TestCase):
    def test_healthy_no_retunnel(self):
        u, logs, _ = run([True] * 5)
        self.assertEqual(u, URL1)
        self.assertFalse(any('重建' in x for x in logs))

    def test_two_fails_not_enough(self):
        u, logs, _ = run([False, False, True, False, False])
        self.assertEqual(u, URL1)
        self.assertFalse(any('重建' in x for x in logs))

    def test_three_fails_retunnel_and_print_line_for_relay(self):
        u, logs, calls = run([False, False, False, True, True], retunnel_urls=[URL2])
        self.assertEqual(u, URL2)
        self.assertIn(env_line(URL2, 'sk-test'), logs)
        self.assertIn('COLAB_QWEN_URL=%s/v1' % URL2, env_line(URL2, 'sk-test'))  # 轉接站讀的格式
        self.assertEqual(calls[-1], URL2)  # 之後改檢查新網址

    def test_retunnel_fails_keeps_trying_with_backoff(self):
        u, logs, _ = run([False] * 12, retunnel_urls=[])
        self.assertEqual(u, URL1)
        rebuilds = [x for x in logs if '重建' in x]
        self.assertEqual(len(rebuilds), 3)  # 第 3、6、12 分鐘才重建，間隔越拉越長，不會每分鐘狂換

    def test_heartbeat_every_30_min_only(self):
        _, logs, _ = run([True] * 65)
        beats = [x for x in logs if '還在守門' in x]
        self.assertEqual(len(beats), 2)  # 65 分鐘只印 2 行，輸出不會越來越長

    def test_taiwan_time(self):
        self.assertNotIn("time.strftime('%H:%M') +", SRC)  # 不能印 UTC
        self.assertEqual(ns['tw_now'](), time.strftime('%H:%M', time.gmtime(time.time() + 8 * 3600)))

    def test_runs_forever_by_default(self):
        tree = ast.parse(SRC)
        self.assertIn("COLAB_KEEP_RUNNING', '1'", SRC)
        self.assertIn('except KeyboardInterrupt', SRC)
        # 守門要放在印出網址「之後」，不然轉接站拿不到網址
        self.assertLess(SRC.index("print(\"[IO.File]::WriteAllText"), SRC.index('    watch(url, key)'))
        self.assertTrue(tree)


if __name__ == '__main__':
    unittest.main(verbosity=2)
