# 在 Colab 執行：重開 Ollama（加大上下文）→ 密碼門 proxy（port 8096）→ Cloudflare 免費通道
# 外面只能連到 8096，而且要帶正確密碼（Authorization: Bearer <KEY>）才會轉給 Ollama（8095）。
import json, os, re, secrets, subprocess, time, urllib.error, urllib.request

PROXY = r'''
import asyncio, json, os, aiohttp
from aiohttp import web
KEY = os.environ['PROXY_KEY']
MODEL = os.environ.get('PROXY_MODEL', '')
UP = 'http://127.0.0.1:8095'
CT = 'application/json'


async def stream_with_keepalive(req, body):
    # Cloudflare 免費通道 100 秒沒資料就斷（524）。先回 200，模型還沒吐字前每 15 秒送 SSE 註解行保活。
    resp = web.StreamResponse(status=200, headers={'Content-Type': 'text/event-stream', 'Cache-Control': 'no-cache'})
    await resp.prepare(req)
    q = asyncio.Queue()

    async def pump():
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None)) as s:
                async with s.post(UP + req.rel_url.path_qs, data=body, headers={'Content-Type': CT}) as r:
                    if r.status != 200:
                        await q.put(('err', (await r.read()).decode('utf-8', 'replace')))
                        return
                    async for chunk in r.content.iter_any():
                        await q.put(('data', chunk))
            await q.put(('end', None))
        except Exception as e:
            await q.put(('err', repr(e)))

    task = asyncio.ensure_future(pump())
    tail = b'\n\n'
    try:
        while True:
            try:
                kind, val = await asyncio.wait_for(q.get(), 15)
            except asyncio.TimeoutError:
                if tail.endswith(b'\n\n'):  # 只在完整事件之間插入，不切斷半個事件
                    await resp.write(b': keepalive\n\n')
                continue
            if kind == 'end':
                break
            if kind == 'err':
                await resp.write(b'data: ' + json.dumps({'error': {'message': val}}).encode() + b'\n\n')
                break
            await resp.write(val)
            tail = (tail + val)[-2:]
    finally:
        task.cancel()
    await resp.write_eof()
    return resp


async def handle(req):
    if req.headers.get('Authorization', '') != 'Bearer ' + KEY:
        return web.Response(status=401, text='unauthorized')
    body = await req.read()
    if req.method == 'POST':
        try:
            data = json.loads(body or b'{}')
        except ValueError:
            data = None
        if isinstance(data, dict):
            # 不管 VS Code 那邊填哪個模型名稱，一律用 Colab 這次載入的模型；換模型不用改 Continue 設定
            if MODEL and 'model' in data and data['model'] != MODEL:
                data['model'] = MODEL
                body = json.dumps(data, ensure_ascii=False).encode('utf-8')
            if data.get('stream'):
                return await stream_with_keepalive(req, body)
    timeout = aiohttp.ClientTimeout(total=None)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        async with s.request(req.method, UP + req.rel_url.path_qs, data=body,
                             headers={'Content-Type': req.headers.get('Content-Type', 'application/json')}) as r:
            resp = web.StreamResponse(status=r.status,
                                      headers={'Content-Type': r.headers.get('Content-Type', 'application/json')})
            await resp.prepare(req)
            async for chunk in r.content.iter_any():
                await resp.write(chunk)
            await resp.write_eof()
            return resp

app = web.Application(client_max_size=50 * 1024 ** 2)
app.router.add_route('*', '/{p:.*}', handle)
web.run_app(app, host='127.0.0.1', port=8096)
'''

CTX = '131072'  # 一次能記多少 token（128K；256K 在 L4 實測慢到每秒 2.7 token，別調）。瀏覽器工具讀網頁很吃記憶量（T4 實測 128K 時每秒約 19 token）
# 預設 Qwen4-35B-A3B 無審查版（37 GB，每次只動用約 30 億參數，T4 上每秒約 22 token）。
# 要換模型：在 Colab 那格 exec(...) 之前加一行 COLAB_MODEL = '模型名稱'
# （舊的 Qwen3.8：COLAB_MODEL = 'huihui_ai/Qwen3.8-abliterated'，T4 上每秒只有 1～2 token）
DEFAULT_MODEL = 'eriktonon/qwen4-uncensored:35b-a3b'
MODEL = globals().get('COLAB_MODEL') or os.environ.get('COLAB_MODEL') or DEFAULT_MODEL
t0 = time.time()

# 先確認有分到 GPU；沒有的話模型會慢到不能用，直接停下來
if subprocess.run('nvidia-smi -L', shell=True, capture_output=True).returncode != 0:
    print('這次 Colab 沒有分到 GPU（只有 CPU，會慢到不能用）。\n'
          '已經自動幫你刪掉這台 CPU 執行階段；等 1～2 分鐘，直接再按一次「全部執行」就好。', flush=True)
    try:  # 自動「中斷連線並刪除執行階段」，省掉你自己點選單
        from google.colab import runtime
        runtime.unassign()
    except Exception:
        pass
    raise SystemExit('（如果沒有自動斷線：上方「執行階段」→「中斷連線並刪除執行階段」，再按「全部執行」）')

# 預設的 Qwen4 有 37 GB，要「大量 RAM」（約 50 GB）才放得下；Colab 有時只給 12 GB，硬跑會慢到不能用
ram_gb = int(open('/proc/meminfo').read().split()[1]) / 1024 ** 2
if MODEL == DEFAULT_MODEL and ram_gb < 30:
    print(f'這次 Colab 只給了 {ram_gb:.0f} GB 記憶體（沒拿到「大量 RAM」），放不下 37 GB 的 Qwen4。\n'
          '已經自動幫你刪掉這台；等 1～2 分鐘，再按一次「全部執行」就好。', flush=True)
    try:
        from google.colab import runtime
        runtime.unassign()
    except Exception:
        pass
    raise SystemExit('（如果沒有自動斷線：上方「執行階段」→「中斷連線並刪除執行階段」，再按「全部執行」）')

# Cloudflare 通道程式先在背景下載，跟裝 Ollama、下載模型同時進行（省一點等待時間）
import threading
CF_DL = threading.Thread(target=lambda: os.path.exists('/content/cloudflared') or subprocess.run(
    'wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/'
    'cloudflared-linux-amd64 -O /content/cloudflared.part && chmod +x /content/cloudflared.part '
    '&& mv /content/cloudflared.part /content/cloudflared', shell=True), daemon=True)
CF_DL.start()
steps = []  # 每一步花幾秒，最後一起印出來，之後要加速才知道慢在哪


def step(name, since):
    steps.append(f'{name} {round(time.time() - since)} 秒')
    return time.time()


ts = time.time()
# 0. 沒裝 Ollama 就先裝（Colab 重開後會不見）。在背景裝：同時等你按雲端硬碟的「允許」、同時從雲端硬碟複製模型
INSTALL = threading.Thread(target=lambda: subprocess.run('command -v ollama >/dev/null || ('
    'apt-get -qq install -y zstd >/dev/null 2>&1; '
    'curl -fsSL https://ollama.com/install.sh | sh >/content/install.log 2>&1)', shell=True), daemon=True)
INSTALL.start()

# 1. 重開 Ollama，讓上下文長度生效
os.environ['OLLAMA_HOST'] = '127.0.0.1:8095'


def restart_ollama():
    subprocess.run('pkill -f "ollama serve"', shell=True)
    time.sleep(3)
    # OLLAMA_NOPRUNE：Ollama 開機時會刪掉「沒被模型清單用到」的檔案，從雲端硬碟複製到一半的檔案也會被刪
    subprocess.Popen(['ollama', 'serve'], env=dict(os.environ, OLLAMA_CONTEXT_LENGTH=CTX, OLLAMA_KEEP_ALIVE='-1',
                                                   OLLAMA_NOPRUNE='1'),
                     stdout=open('/content/ollama.log', 'a'), stderr=subprocess.STDOUT)
    time.sleep(5)


def models_size(path=os.path.expanduser('~/.ollama/models')):
    # 實際寫進硬碟的量（看 st_blocks，不看檔案標示大小：Ollama 會先把整個檔案大小預留好）
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.stat(os.path.join(root, f)).st_blocks * 512
            except (OSError, AttributeError):
                pass
    return total


def pull_with_restart(model, start_pull, size_fn, restart_fn, check_every=60, stall_checks=3,
                      min_bytes=50 * 1024 ** 2, max_restarts=5, sleep=time.sleep, log=print, min_rate=None):
    """下載模型；連續 stall_checks 次（每次 check_every 秒）增加不到 min_bytes 就當作卡住，
    停掉下載、重開 Ollama 再接著下載（已下載的部分不會重抓）。
    2026-12-14 實測：新機器下載 37 GB 到約 30 GB 就只剩每秒不到 1 MB，卡 30 多分鐘；
    只重抓沒用，重開 ollama serve 後幾秒就下載完。回傳 (成功與否, 重開次數)。
    min_rate（bytes/秒）：第一次檢查時平均速度低於它就停掉，回傳 (None, 0)，讓外面改從雲端硬碟複製。"""
    restarts = 0
    while True:
        p = start_pull(model)
        last, idle, first = size_fn(), 0, True
        while p.poll() is None and idle < stall_checks:
            sleep(check_every)
            now = size_fn()
            if first and min_rate and restarts == 0 and p.poll() is None and (now - last) / check_every < min_rate:
                p.kill()
                log(f'網路下載太慢（每秒 {(now - last) / check_every / 1024 ** 2:.0f} MB）', flush=True)
                return None, 0
            first = False
            idle = idle + 1 if now - last < min_bytes else 0
            last = now
        if p.poll() is not None:
            return p.poll() == 0, restarts
        p.kill()
        if restarts >= max_restarts:
            log(f'下載模型一直卡住，已經重開 {restarts} 次還是不行', flush=True)
            return False, restarts
        restarts += 1
        log(f'下載模型卡住了（{stall_checks * check_every} 秒幾乎沒進度，已下載 {last / 1024 ** 3:.1f} GB），'
            f'自動重開 Ollama 接著下載（第 {restarts} 次）', flush=True)
        restart_fn()


# ---- 雲端硬碟快取：下載一次，之後新機器直接從雲端硬碟複製（不用每次從網路抓 37 GB）----
def manifest_relpath(model):
    """Ollama 把模型清單放在 manifests/<主機>/<帳號>/<名稱>/<版本>"""
    name, _, tag = model.partition(':')
    parts = name.split('/')
    if '.' not in parts[0]:  # 沒寫主機就是官方庫
        parts = ['registry.ollama.ai'] + (parts if len(parts) > 1 else ['library'] + parts)
    return os.path.join('manifests', *parts, tag or 'latest')


def model_files(root, model):
    """回傳 [(相對路徑, 應有大小)]；模型清單不存在或壞掉就回傳 None"""
    try:
        m = json.load(open(os.path.join(root, manifest_relpath(model)), encoding='utf-8'))
        layers = [m['config']] + list(m['layers'])
        return [(os.path.join('blobs', x['digest'].replace(':', '-')), int(x['size'])) for x in layers]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def model_complete(root, model):
    files = model_files(root, model)
    return bool(files) and all(os.path.isfile(os.path.join(root, p)) and os.path.getsize(os.path.join(root, p)) == n
                               for p, n in files)


def copy_file_parallel(s, d, workers=8, chunk=64 * 1024 ** 2):
    """大檔案切成一段一段，多條連線同時讀（雲端硬碟單條連線約每秒 53 MB，2026-12-20 實測）。
    每段各自開檔、seek 到自己的位置，任何系統都能用。"""
    from concurrent.futures import ThreadPoolExecutor
    size = os.path.getsize(s)
    with open(d, 'wb') as f:
        f.truncate(size)

    def one(off):
        with open(s, 'rb') as fi, open(d, 'r+b') as fo:
            fi.seek(off)
            fo.seek(off)
            left = min(chunk, size - off)
            while left > 0:
                buf = fi.read(min(left, 8 * 1024 ** 2))
                if not buf:
                    raise OSError(f'{s} 讀到一半就沒了（位置 {off}）')
                fo.write(buf)
                left -= len(buf)

    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(one, range(0, size, chunk)))  # list() 讓任何一段的錯誤都丟出來


def copy_model(src, dst, model, log=print, workers=8):
    """把一個模型從 src 複製到 dst（兩邊都是 Ollama 的 models 資料夾）。
    先寫成 .part 再改名，最後才放模型清單：中途斷掉，下次會當作「沒有快取」，不會拿到壞掉的檔案。
    大小已經對的檔案跳過。回傳複製了多少 bytes。"""
    import shutil
    files = model_files(src, model)
    if not files:
        raise FileNotFoundError('來源沒有完整的模型：' + model)
    copied = 0
    for rel, size in files:
        s, d = os.path.join(src, rel), os.path.join(dst, rel)
        if os.path.isfile(d) and os.path.getsize(d) == size:
            continue
        os.makedirs(os.path.dirname(d), exist_ok=True)
        if size >= 256 * 1024 ** 2 and workers > 1:
            copy_file_parallel(s, d + '.part', workers)
        else:
            shutil.copyfile(s, d + '.part')
        if os.path.getsize(d + '.part') != size:
            raise OSError(f'{rel} 複製後大小不對')
        os.replace(d + '.part', d)
        copied += size
    m = manifest_relpath(model)
    os.makedirs(os.path.dirname(os.path.join(dst, m)), exist_ok=True)
    shutil.copyfile(os.path.join(src, m), os.path.join(dst, m) + '.part')
    os.replace(os.path.join(dst, m) + '.part', os.path.join(dst, m))
    log(f'複製模型完成：{copied / 1024 ** 3:.1f} GB')
    return copied


LOCAL_MODELS = os.path.expanduser('~/.ollama/models')
CACHE = '/content/drive/MyDrive/colab-qwen-cache/ollama-models'
# 模型從哪裡來（COLAB_DRIVE_CACHE）：
#   'auto'（預設）：直接從 Ollama 網路下載；第一分鐘每秒不到 DRIVE_FALLBACK_MB 才改從雲端硬碟複製。
#       2026-12-21 新 L4 實測：Ollama 網路下載每秒 358 MB（37 GB 約 2 分鐘），雲端硬碟複製每秒只有 59 MB（600 秒）。
#       而且不用連雲端硬碟，就不會跳出「允許」視窗，不用等你按。
#   '1'：先從雲端硬碟複製（舊做法）  '0'：完全不用雲端硬碟
DRIVE_MODE = str(globals().get('COLAB_DRIVE_CACHE', os.environ.get('COLAB_DRIVE_CACHE', 'auto')))
DRIVE_FALLBACK_MB = 40
drive_ok = os.path.isdir('/content/drive/MyDrive')


def mount_drive():
    global drive_ok
    if drive_ok or DRIVE_MODE == '0':
        return drive_ok
    t1 = time.time()
    try:  # 會跳出「允許存取 Google 雲端硬碟」，按允許就好（每次新機器一次）
        print('連接 Google 雲端硬碟（模型快取用）：請在跳出的視窗按「允許」', flush=True)
        from google.colab import drive
        drive.mount('/content/drive')
        drive_ok = True
    except Exception as e:
        print('沒有連上雲端硬碟：', e, flush=True)
    steps.append(f'連雲端硬碟（等你按允許） {round(time.time() - t1)} 秒')
    return drive_ok


restore = {}


def _restore():
    t1 = time.time()
    try:
        n = copy_model(CACHE, LOCAL_MODELS, MODEL, log=lambda *a, **k: None)
        restore['msg'] = (f'從雲端硬碟複製: OK，{n / 1024 ** 3:.1f} GB，花了 {round(time.time() - t1)} 秒'
                          f'（每秒 {n / 1024 ** 2 / max(time.time() - t1, 1):.0f} MB，8 條連線）')
    except Exception as e:
        restore['msg'] = f'從雲端硬碟複製失敗，改從網路下載：{e}'
    restore['sec'] = round(time.time() - t1)


RESTORE = None
if DRIVE_MODE == '1' and mount_drive() and model_complete(CACHE, MODEL) and not model_complete(LOCAL_MODELS, MODEL):
    # 從雲端硬碟複製跟裝 Ollama 同時進行
    print('從雲端硬碟複製模型（不用從網路下載），同時安裝 Ollama…', flush=True)
    RESTORE = threading.Thread(target=_restore, daemon=True)
    RESTORE.start()
ts = time.time()
INSTALL.join()
restart_ollama()
free = subprocess.run('df -h /root | tail -1', shell=True, capture_output=True).stdout.decode().split()
ram = subprocess.run('free -g | grep Mem', shell=True, capture_output=True).stdout.decode().split()
print('模型:', MODEL, '| 硬碟剩:', free[3] if len(free) > 3 else '?', '| 記憶體:', (ram[1] + 'G') if len(ram) > 1 else '?', flush=True)
ts = step('裝 Ollama', ts)
if RESTORE:
    RESTORE.join()
    print(restore.get('msg'), flush=True)
    steps.append(f"從雲端硬碟複製 {restore.get('sec')} 秒（和裝 Ollama 同時）")
    restart_ollama()  # Ollama 是在複製途中開的，重開一次確保它認得剛放好的模型清單（約 8 秒）
    ts = time.time()


def pull(min_rate=None):
    # 下載進度寫到檔案（不用 PIPE：進度訊息很多，PIPE 塞滿會讓下載卡住）
    t1, b1 = time.time(), models_size()
    ok, restarts = pull_with_restart(MODEL, lambda m: subprocess.Popen(
        ['ollama', 'pull', m], stdout=open('/content/pull.log', 'w'), stderr=subprocess.STDOUT),
        models_size, restart_ollama, min_rate=min_rate)
    if ok is not None:
        sec = time.time() - t1
        steps.append(f'從網路下載模型 {round(sec)} 秒（每秒 {(models_size() - b1) / 1024 ** 2 / max(sec, 1):.0f} MB'
                     + (f'，卡住自動重開 {restarts} 次' if restarts else '') + '）')
        print('下載模型:', 'OK' if ok else
              open('/content/pull.log', encoding='utf-8', errors='replace').read().replace('\r', '\n').strip()[-300:],
              flush=True)
    return ok


if model_complete(LOCAL_MODELS, MODEL):
    # 模型檔案已經齊全、大小都對（剛從雲端硬碟複製，或這台機器之前下載過）：不用再 pull（pull 會重新檢查 34 GB，要 1 分鐘）
    pull_ok = True
    print('下載模型: 已經有完整的模型，跳過', flush=True)
else:
    print('從網路下載模型（約 37 GB）…', flush=True)
    pull_ok = pull(DRIVE_FALLBACK_MB * 1024 ** 2 if DRIVE_MODE == 'auto' else None)
    if pull_ok is None:  # 網路太慢：改從雲端硬碟複製；雲端硬碟也不行就繼續網路下載
        if mount_drive() and model_complete(CACHE, MODEL):
            print('改從雲端硬碟複製模型…', flush=True)
            _restore()
            print(restore.get('msg'), flush=True)
            steps.append(f"從雲端硬碟複製 {restore.get('sec')} 秒")
            restart_ollama()
        pull_ok = True if model_complete(LOCAL_MODELS, MODEL) else pull()
    ts = time.time()
use_cache = drive_ok and DRIVE_MODE != '0'
if use_cache and pull_ok and not model_complete(CACHE, MODEL):
    # 背景備份到雲端硬碟（不擋住後面的步驟；進度看 /content/cache.log）。備份完下次新機器就不用重新下載
    def _backup():
        with open('/content/cache.log', 'a', encoding='utf-8') as f:
            t1 = time.time()
            try:
                n = copy_model(LOCAL_MODELS, CACHE, MODEL, log=lambda *a, **k: None, workers=1)  # 寫雲端硬碟用單條
                f.write(f'備份到雲端硬碟完成：{n / 1024 ** 3:.1f} GB，{round(time.time() - t1)} 秒\n')
            except Exception as e:
                f.write(f'備份到雲端硬碟失敗：{e}\n')
    threading.Thread(target=_backup, daemon=True).start()
    print('正在背景把模型備份到雲端硬碟（colab-qwen-cache，約 37 GB），下次新機器就不用重新下載', flush=True)
# 有些模型（例如預設的 Qwen4）自己內建 num_ctx，會蓋過上面的 OLLAMA_CONTEXT_LENGTH，
# 所以另外建一份「同一個模型、只改上下文」的設定（不會多佔硬碟），實際服務用這份
SERVE = MODEL.split('/')[-1].replace(':', '-') + '-ctx' + CTX
open('/content/Modelfile.ctx', 'w').write(f'FROM {MODEL}\nPARAMETER num_ctx {CTX}\n')
mk = subprocess.run(['ollama', 'create', SERVE, '-f', '/content/Modelfile.ctx'], capture_output=True)
if mk.returncode != 0:
    print('指定上下文失敗，改用模型原本的設定:', mk.stderr.decode('utf-8', 'replace')[-200:])
    SERVE = MODEL
# 先把模型載進記憶體（第一次要 1～2 分鐘），之後一直留著，VS Code 第一次問就不用等載入
t1 = time.time()
try:
    urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:8095/api/generate', data=(
        '{"model":"%s","keep_alive":-1}' % SERVE).encode(), headers={'Content-Type': 'application/json'}), timeout=900)
    print('模型載入: OK，花了', round(time.time() - t1), '秒')
    steps.append(f'載入模型 {round(time.time() - t1)} 秒')
except Exception as e:
    print('模型載入失敗:', e)


# 暖機：上面的「載入」只載一半，放在一般記憶體的部分要等第一次用到才從硬碟讀
# （2026-12-22 實測開機後第一題 174 token 就等 62 秒，之後不到 1 秒）。開機時先在背景問一題，使用者就不用等
# 只問一題短的不夠：短暖機後第一次讀 8000 token 每秒只有 266，第二次就 583，所以先把模型檔整個讀進記憶體
def read_into_ram(paths, chunk=16 * 1024 ** 2):
    total = 0
    for p in paths:
        with open(p, 'rb', buffering=0) as f:
            while True:
                n = len(f.read(chunk))
                if not n:
                    break
                total += n
    return total


def warm_up(model, text, paths=(), opener=urllib.request.urlopen, log=print):
    t = time.time()
    try:
        read_into_ram(paths)
        body = json.dumps({'model': model, 'prompt': text, 'stream': False, 'keep_alive': -1,
                           'options': {'num_predict': 1}}).encode()
        opener(urllib.request.Request('http://127.0.0.1:8095/api/generate', data=body,
                                      headers={'Content-Type': 'application/json'}), timeout=600).read()
        log(f'暖機完成，花了 {time.time() - t:.0f} 秒，現在第一題不用等了', flush=True)
        return True
    except Exception as e:  # 暖機失敗不影響使用，只是第一題會慢
        log('暖機失敗（不影響使用，第一題會多等約 1 分鐘）:', e, flush=True)
        return False


WARM_FILES = [(os.path.join(LOCAL_MODELS, f), n) for f, n in model_files(LOCAL_MODELS, MODEL) or []]
if sum(n for _, n in WARM_FILES) > (ram_gb - 8) * 1024 ** 3:  # 記憶體放不下就別讀，讀了也會被擠掉
    WARM_FILES = []
threading.Thread(target=warm_up, args=(SERVE, '用一句話說明這段程式在做什麼：\n' + PROXY, [f for f, _ in WARM_FILES]),
                 daemon=True).start()
# 讀 Ollama 實際用的上下文（不要只印設定值，之前就是設了沒生效還印出設定值）
try:
    ps = json.load(urllib.request.urlopen('http://127.0.0.1:8095/api/ps', timeout=30))
    real_ctx = (ps.get('models') or [{}])[0].get('context_length') or '?'
except Exception as e:
    real_ctx = '讀不到（%s）' % e
if str(real_ctx) != CTX:
    print(f'注意：設定上下文 {CTX}，但 Ollama 實際用 {real_ctx}', flush=True)

# 2. 密碼門
open('/content/proxy.py', 'w').write(PROXY)
key = 'sk-' + secrets.token_urlsafe(24)
subprocess.run('pkill -f /content/proxy.py', shell=True)
subprocess.Popen(['python', '/content/proxy.py'], env=dict(os.environ, PROXY_KEY=key, PROXY_MODEL=SERVE),
                 stdout=open('/content/proxy.log', 'w'), stderr=subprocess.STDOUT)

# 3. Cloudflare 免費通道（官方 GitHub 下載；上面已經在背景下載，這裡等它好）
ts = time.time()
CF_DL.join()
if not os.path.exists('/content/cloudflared'):
    subprocess.run('wget -q https://github.com/cloudflare/cloudflared/releases/latest/download/'
                   'cloudflared-linux-amd64 -O /content/cloudflared && chmod +x /content/cloudflared',
                   shell=True, check=True)
url = None
for attempt in range(1, 7):  # Cloudflare 有時會回 429（太多人在申請），等一下再試
    subprocess.run('pkill -f "cloudflared tunnel"', shell=True)
    subprocess.Popen(['/content/cloudflared', 'tunnel', '--url', 'http://127.0.0.1:8096', '--no-autoupdate'],
                     stdout=open('/content/cf.log', 'w'), stderr=subprocess.STDOUT)
    m = None
    for _ in range(80):  # 拿到網址還不夠，要等到「真的連上 Cloudflare」才算好（12/18 拿到網址卻沒連上，電腦端查不到網址）
        time.sleep(1)
        log = open('/content/cf.log').read()
        m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', log)
        if (m and 'Registered tunnel connection' in log) or 'provisioning failed' in log:
            break
    if m and 'Registered tunnel connection' in log:
        url = m.group(0)
        break
    if m:
        log = '拿到網址但一直沒連上 Cloudflare'
    print(f'通道第 {attempt} 次申請失敗（{log.strip().splitlines()[-1][:80] if log.strip() else "沒回應"}），{20 * attempt} 秒後重試')
    time.sleep(20 * attempt)
ts = step('建通道', ts)


# 4. 自我檢查：對的密碼要 200、錯的密碼要 401
def status(k):
    try:
        req = urllib.request.Request('http://127.0.0.1:8096/v1/models', headers={'Authorization': 'Bearer ' + k})
        return urllib.request.urlopen(req, timeout=10).status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception as e:
        return repr(e)


time.sleep(3)
gpu = subprocess.run('nvidia-smi --query-gpu=name,memory.total --format=csv,noheader', shell=True,
                     capture_output=True).stdout.decode('utf-8', 'replace').strip()
print('模型:', MODEL, '| 對的密碼:', status(key), '| 錯的密碼:', status('wrong'), '| 實際上下文:', real_ctx, '| GPU:', gpu,
      '| 花了', round(time.time() - t0), '秒')
print('各步驟:', '、'.join(steps))
print('URL', url)
print('KEY', key)
print('\n電腦上的自動轉接站會自己讀到下面這行（筆記本自動存檔後約 1 分鐘內），不用手動貼：' if url else
      '\n通道沒建好，請再按一次這格的執行鍵：')
print("[IO.File]::WriteAllText(\"$HOME\\.continue\\.env\", \"COLAB_QWEN_URL=%s/v1`nCOLAB_QWEN_KEY=%s`n\")" % (url, key))


# 5. 守門：主格子不結束，一直保持「執行中」（2026-12-22 使用者要 Colab 不要閒置斷線）
#    據說 Colab 只在「沒有程式在跑」時才算閒置（Google 沒公開寫，未確認）。
#    順便每分鐘檢查通道，連 3 次不通就自己重建，印出新網址（轉接站讀筆記本裡「最後一個」網址）。
#    要跑別的格子：先按這格的停止鍵，Qwen 不會停（Ollama、密碼門、通道都在背景）。
def new_tunnel():
    subprocess.run('pkill -f "cloudflared tunnel"', shell=True)
    subprocess.Popen(['/content/cloudflared', 'tunnel', '--url', 'http://127.0.0.1:8096', '--no-autoupdate'],
                     stdout=open('/content/cf.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(80):
        time.sleep(1)
        log = open('/content/cf.log').read()
        m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', log)
        if m and 'Registered tunnel connection' in log:
            return m.group(0)
        if 'provisioning failed' in log:
            return None
    return None


def public_ok(u, k):
    try:
        req = urllib.request.Request(u + '/v1/models', headers={'Authorization': 'Bearer ' + k,
                                                                'User-Agent': 'colab-qwen-watchdog'})
        return urllib.request.urlopen(req, timeout=20).status == 200
    except Exception:
        return False


def env_line(u, k):
    return "[IO.File]::WriteAllText(\"$HOME\\.continue\\.env\", \"COLAB_QWEN_URL=%s/v1`nCOLAB_QWEN_KEY=%s`n\")" % (u, k)


def tw_now():  # Colab 機器用 UTC，印台灣時間才不會看不懂（12/22 印出 18:13 其實是 02:13）
    return time.strftime('%H:%M', time.gmtime(time.time() + 8 * 3600))


def watch(u, k, check=public_ok, retunnel=new_tunnel, sleep=time.sleep, clock=time.time, log=print,
          every=60, fails_needed=3, beat_every=1800, max_rounds=None):
    """一直跑；回傳最後的網址（只有測試會設 max_rounds 讓它停）。"""
    fails, need, last_beat, start, n = 0, fails_needed, clock(), clock(), 0
    log(f'守門中：這格會一直顯示執行中（防閒置），每 {every} 秒檢查通道。要跑別格請先按停止，Qwen 不會停。', flush=True)
    while max_rounds is None or n < max_rounds:
        n += 1
        sleep(every)
        if u and check(u, k):
            fails, need = 0, fails_needed
        else:
            fails += 1
            if fails >= need:
                need = min(need * 2, 30)  # 重建後還是不通（可能是檢查本身被擋）就拉長間隔，避免網址一直換
                log(tw_now() + f' 通道連 {fails} 次不通，重建中…', flush=True)
                nu = retunnel()
                if nu:
                    u, fails = nu, 0
                    log('新網址 URL', u, flush=True)
                    log(env_line(u, k), flush=True)
        if clock() - last_beat >= beat_every:
            last_beat = clock()
            log(tw_now() + f' 還在守門，已 {round((last_beat - start) / 60)} 分鐘，通道{"正常" if fails == 0 else "不通"}',
                flush=True)
    return u


KEEP_RUNNING = str(globals().get('COLAB_KEEP_RUNNING', os.environ.get('COLAB_KEEP_RUNNING', '1'))) != '0'
if KEEP_RUNNING and url and not globals().get('COLAB_NO_WATCH'):
    try:
        watch(url, key)
    except KeyboardInterrupt:
        print('已停止守門（Qwen 還在跑）。注意：沒在執行的話 Colab 可能會因閒置斷線。')
