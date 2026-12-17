# 離線測試：通道要「拿到網址＋真的連上」才算好（2026-12-18 拿到網址卻沒連上，電腦端查不到）
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import retunnel  # noqa: E402

URL_LINE = 'INF |  https://this-tunnel-does-not-exist-xyz.trycloudflare.com  |\n'
REG_LINE = 'INF Registered tunnel connection connIndex=0\n'


class FakeTunnel:
    """假的 cloudflared：照順序每秒多寫一段 log。"""

    def __init__(self, path, chunks):
        self.path, self.chunks = path, list(chunks)

    def popen(self, *a, **kw):
        kw['stdout'].close()
        open(self.path, 'w').close()
        return types.SimpleNamespace()

    def sleep(self, _):
        if self.chunks:
            with open(self.path, 'a') as f:
                f.write(self.chunks.pop(0))


class TestStartTunnel(unittest.TestCase):
    def run_with(self, chunks, **kw):
        fd, path = tempfile.mkstemp()
        os.close(fd)
        fake = FakeTunnel(path, chunks)
        try:
            with mock.patch.object(retunnel, 'CF_LOG', path), \
                    mock.patch.object(retunnel.subprocess, 'run'), \
                    mock.patch.object(retunnel.subprocess, 'Popen', fake.popen), \
                    mock.patch.object(retunnel.time, 'sleep', fake.sleep):
                return retunnel.start_tunnel(**kw)
        finally:
            os.remove(path)

    def test_url_and_registered(self):
        self.assertEqual(self.run_with([URL_LINE, '', REG_LINE]),
                         ('https://this-tunnel-does-not-exist-xyz.trycloudflare.com', 'ok'))

    def test_url_but_never_registered(self):  # 12/18 的情況
        url, why = self.run_with([URL_LINE] + [''] * 10, wait_url=3, wait_registered=3)
        self.assertIsNone(url)
        self.assertIn('沒連上', why)

    def test_no_url(self):
        self.assertEqual(self.run_with([''] * 10, wait_url=2, wait_registered=2), (None, '沒拿到網址'))

    def test_provisioning_failed(self):
        self.assertEqual(self.run_with(['ERR provisioning failed 429\n']), (None, '申請網址失敗'))


class TestSetupWaitsForRegistration(unittest.TestCase):
    def test_setup_checks_registered(self):
        src = open(os.path.join(HERE, 'colab_tunnel_setup.py'), encoding='utf-8').read()
        self.assertIn("'Registered tunnel connection' in log", src)


if __name__ == '__main__':
    unittest.main(verbosity=2)
