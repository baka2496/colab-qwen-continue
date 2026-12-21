"""下載模型「卡住自動重開 Ollama」的離線測試：python colab/test_pull.py（不需要 Colab、不會真的下載）"""
import ast, os, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, 'colab_tunnel_setup.py'), encoding='utf-8').read()
# 只取出要測的函式（整個檔案在 Colab 才能跑）
funcs = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name in ('pull_with_restart', 'models_size')]
g = {'os': os, 'time': time}
exec(compile(ast.Module(body=funcs, type_ignores=[]), 'colab_tunnel_setup.py', 'exec'), g)
pull_with_restart, models_size = g['pull_with_restart'], g['models_size']
results = []


def check(name, ok, detail=''):
    results.append(ok)
    print(('通過 ' if ok else '失敗 ') + name + (f'（{detail}）' if detail else ''))


class FakeServer:
    """假的 Ollama：speeds[i] 是第 i 次啟動後每次檢查增加的 MB；跑滿 total_mb 就下載完成。"""

    def __init__(self, total_mb, speeds, fail=False):
        self.total, self.speeds, self.fail = total_mb * 1024 ** 2, speeds, fail
        self.done, self.round, self.pulls, self.restarts, self.killed = 0, 0, 0, 0, 0

    def start_pull(self, model):
        self.pulls += 1
        server = self

        class P:
            killed = False

            def poll(self):
                if self.killed:
                    return -9
                if server.done >= server.total:
                    return 1 if server.fail else 0
                return None

            def kill(self):
                self.killed = True
                server.killed += 1
        return P()

    def tick(self, _seconds):
        self.done = min(self.total, self.done + self.speeds[min(self.round, len(self.speeds) - 1)] * 1024 ** 2)

    def size(self):
        return self.done

    def restart(self):
        self.restarts += 1
        self.round += 1


logs = []
log = lambda *a, **k: logs.append(' '.join(map(str, a)))

# 1. 正常下載（每分鐘 1 GB）：不重開
s = FakeServer(5000, [1000])
ok, n = pull_with_restart('m', s.start_pull, s.size, s.restart, sleep=s.tick, log=log)
check('正常下載不會重開', ok and n == 0 and s.restarts == 0 and s.pulls == 1, f'ok={ok} 重開={n}')

# 2. 2026-12-14 的情況：下載到一半剩每分鐘 40 MB，重開後恢復正常
s = FakeServer(37000, [1000])
STALL_AT = 30000 * 1024 ** 2


def tick_stall(_):
    if s.round > 0:  # 重開後恢復：每分鐘 5 GB
        s.done = min(s.total, s.done + 5000 * 1024 ** 2)
    elif s.done < STALL_AT:  # 前 30 GB 每分鐘 1 GB
        s.done += 1000 * 1024 ** 2
    else:  # 之後每分鐘只剩 40 MB
        s.done += 40 * 1024 ** 2


ok, n = pull_with_restart('m', s.start_pull, s.size, s.restart, sleep=tick_stall, log=log)
check('下載卡住會自動重開 Ollama 並下載完成', ok and n == 1 and s.restarts == 1 and s.pulls == 2 and s.killed == 1,
      f'ok={ok} 重開={n} 下載次數={s.pulls}')
check('卡住時有印出中文說明', any('自動重開 Ollama' in x for x in logs), logs[-1] if logs else '沒有訊息')

# 3. 一直卡住：重開到上限就放棄，不會無限迴圈
s = FakeServer(37000, [0])
ok, n = pull_with_restart('m', s.start_pull, s.size, s.restart, sleep=s.tick, log=log, max_restarts=3)
check('一直卡住會在重開 3 次後放棄', (not ok) and n == 3 and s.pulls == 4, f'ok={ok} 重開={n}')

# 4. 已經下載過（馬上完成）：不等待、不重開
s = FakeServer(0, [0])
waits = []
ok, n = pull_with_restart('m', s.start_pull, s.size, s.restart, sleep=waits.append, log=log)
check('已下載過的模型馬上完成', ok and n == 0 and not waits)

# 5. 下載失敗（例如模型名稱打錯）：回報失敗、不重開
s = FakeServer(10, [100], fail=True)
ok, n = pull_with_restart('m', s.start_pull, s.size, s.restart, sleep=s.tick, log=log)
check('下載失敗會回報失敗、不亂重開', (not ok) and n == 0)

# 5b. 網路下載太慢（第一分鐘每分鐘 1 GB < 每秒 40 MB）：停掉、回傳 None，讓外面改從雲端硬碟複製
s = FakeServer(37000, [1000])
ok, n = pull_with_restart('m', s.start_pull, s.size, s.restart, sleep=s.tick, log=log, min_rate=40 * 1024 ** 2)
check('網路太慢會停掉、交給雲端硬碟', ok is None and n == 0 and s.killed == 1 and s.restarts == 0,
      f'ok={ok} 停掉={s.killed}')
check('太慢時有印出中文說明', any('網路下載太慢' in x for x in logs), logs[-1] if logs else '沒有訊息')

# 5c. 網路夠快（2026-12-21 實測每秒 358 MB ≈ 每分鐘 21 GB）：不會被當成太慢
s = FakeServer(37000, [21000])
ok, n = pull_with_restart('m', s.start_pull, s.size, s.restart, sleep=s.tick, log=log, min_rate=40 * 1024 ** 2)
check('網路夠快就直接下載完', ok is True and n == 0 and s.killed == 0, f'ok={ok}')

# 5d. 太慢的判斷只看第一分鐘：之後卡住還是用「重開 Ollama」處理，不會中途改雲端硬碟
s = FakeServer(37000, [21000])
STALL_AT = 20000 * 1024 ** 2


def tick_late_stall(_):
    if s.round > 0 or s.done < STALL_AT:
        s.done = min(s.total, s.done + 21000 * 1024 ** 2)
    else:
        s.done += 1024 ** 2


ok, n = pull_with_restart('m', s.start_pull, s.size, s.restart, sleep=tick_late_stall, log=log,
                          min_rate=40 * 1024 ** 2)
check('後面卡住照樣重開 Ollama，不改雲端硬碟', ok is True and n == 1, f'ok={ok} 重開={n}')

# 6. models_size 不把「預留但還沒寫」的空間算進去
if hasattr(os.stat(__file__), 'st_blocks'):
    d = tempfile.mkdtemp()
    with open(os.path.join(d, 'sparse'), 'wb') as f:
        f.truncate(200 * 1024 ** 2)  # 標示 200 MB，實際沒寫
    with open(os.path.join(d, 'real'), 'wb') as f:
        f.write(b'x' * 1024 ** 2)
    size = models_size(d)
    check('只算真正寫進硬碟的量', 1024 ** 2 <= size < 10 * 1024 ** 2, f'{size / 1024 ** 2:.1f} MB')
else:
    print('略過 models_size 測試（這台電腦沒有 st_blocks，CI 的 Linux 上會測）')

print(f'\n{sum(results)}/{len(results)} 通過')
sys.exit(0 if all(results) else 1)
