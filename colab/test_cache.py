"""雲端硬碟模型快取的離線測試：python colab/test_cache.py（用暫存資料夾假裝 Ollama 和雲端硬碟）"""
import ast, json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, 'colab_tunnel_setup.py'), encoding='utf-8').read()
names = ('manifest_relpath', 'model_files', 'model_complete', 'copy_file_parallel', 'copy_model')
funcs = [n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name in names]
g = {'os': os, 'json': json}
exec(compile(ast.Module(body=funcs, type_ignores=[]), 'colab_tunnel_setup.py', 'exec'), g)
manifest_relpath, model_complete, copy_model = g['manifest_relpath'], g['model_complete'], g['copy_model']
copy_file_parallel = g['copy_file_parallel']
results = []


def check(name, ok, detail=''):
    results.append(ok)
    print(('通過 ' if ok else '失敗 ') + name + (f'（{detail}）' if detail else ''))


M = 'eriktonon/qwen4-uncensored:35b-a3b'
j = os.path.join

# 1. 模型清單路徑要跟 Ollama 一樣（2026-12-14 在 Colab 上看到的實際路徑格式）
check('有帳號的模型路徑', manifest_relpath(M) == j('manifests', 'registry.ollama.ai', 'eriktonon', 'qwen4-uncensored', '35b-a3b'),
      manifest_relpath(M))
check('官方模型路徑（library）', manifest_relpath('qwen3:8b') == j('manifests', 'registry.ollama.ai', 'library', 'qwen3', '8b'))
check('沒寫版本就是 latest', manifest_relpath('llama3') == j('manifests', 'registry.ollama.ai', 'library', 'llama3', 'latest'))
check('Hugging Face 模型路徑', manifest_relpath('hf.co/a/b:Q4') == j('manifests', 'hf.co', 'a', 'b', 'Q4'))


def fake_ollama(root, blobs):
    """建一個假的 Ollama models 資料夾：blobs = {digest: 內容}"""
    os.makedirs(j(root, 'blobs'), exist_ok=True)
    for d, data in blobs.items():
        open(j(root, 'blobs', 'sha256-' + d), 'wb').write(data)
    items = [{'digest': 'sha256:' + d, 'size': len(data)} for d, data in blobs.items()]
    mp = j(root, manifest_relpath(M))
    os.makedirs(os.path.dirname(mp), exist_ok=True)
    json.dump({'config': items[0], 'layers': items[1:]}, open(mp, 'w', encoding='utf-8'))


blobs = {'aaa': b'{"config":1}', 'bbb': os.urandom(300_000), 'ccc': b'template'}
local, drive = tempfile.mkdtemp(), tempfile.mkdtemp()
fake_ollama(local, blobs)

# 2. 完整性檢查
check('完整的模型判定為完整', model_complete(local, M))
check('空的雲端硬碟判定為沒有快取', not model_complete(drive, M))

# 3. 備份：本機 → 雲端硬碟
n = copy_model(local, drive, M, log=lambda *a: None)
check('備份到雲端硬碟後快取完整', model_complete(drive, M) and n == sum(map(len, blobs.values())), f'{n} bytes')
check('內容一模一樣', all(open(j(drive, 'blobs', 'sha256-' + d), 'rb').read() == v for d, v in blobs.items()))
check('沒有留下 .part 暫存檔', not any(f.endswith('.part') for _, _, fs in os.walk(drive) for f in fs))

# 4. 新機器：雲端硬碟 → 空的本機
new = tempfile.mkdtemp()
copy_model(drive, new, M, log=lambda *a: None)
check('新機器從雲端硬碟還原後完整', model_complete(new, M))

# 5. 再複製一次：大小對的檔案跳過
check('已經有的檔案不重複複製', copy_model(drive, new, M, log=lambda *a: None) == 0)

# 6. 備份到一半斷掉（只有 .part、沒有模型清單）→ 不能當成有快取
half = tempfile.mkdtemp()
os.makedirs(j(half, 'blobs'))
open(j(half, 'blobs', 'sha256-bbb.part'), 'wb').write(blobs['bbb'][:1000])
check('備份到一半斷掉不會被當成有快取', not model_complete(half, M))

# 7. 快取裡某個檔案被截斷（大小不對）→ 判定不完整，複製時會補正
os.truncate(j(drive, 'blobs', 'sha256-bbb'), 10)
check('檔案大小不對判定為不完整', not model_complete(drive, M))
copy_model(local, drive, M, log=lambda *a: None)
check('再備份一次會把壞掉的檔案補好', model_complete(drive, M))

# 8. 模型清單壞掉（不是 JSON）→ 不完整，不會當掉
bad = tempfile.mkdtemp()
mp = j(bad, manifest_relpath(M))
os.makedirs(os.path.dirname(mp))
open(mp, 'w').write('{壞掉')
check('模型清單壞掉判定為沒有快取', not model_complete(bad, M))
try:
    copy_model(bad, tempfile.mkdtemp(), M, log=lambda *a: None)
    check('來源不完整時拒絕複製', False)
except FileNotFoundError:
    check('來源不完整時拒絕複製', True)

# 9. 多條連線同時複製（2026-12-20 加速開機）：內容要一模一樣，最後一段不滿一格也要對
pd = tempfile.mkdtemp()
data = os.urandom(1_000_003)
open(j(pd, 'src'), 'wb').write(data)
copy_file_parallel(j(pd, 'src'), j(pd, 'dst'), workers=8, chunk=65_536)
check('多條連線複製內容一模一樣', open(j(pd, 'dst'), 'rb').read() == data)
copy_file_parallel(j(pd, 'src'), j(pd, 'dst1'), workers=1, chunk=65_536)
check('單條連線也一樣', open(j(pd, 'dst1'), 'rb').read() == data)
open(j(pd, 'empty'), 'wb').close()
copy_file_parallel(j(pd, 'empty'), j(pd, 'empty2'))
check('空檔案也能複製', os.path.getsize(j(pd, 'empty2')) == 0)

# 10. 開機流程的關鍵設定沒被改掉
check('Ollama 開機不會刪掉複製到一半的檔案（OLLAMA_NOPRUNE）', "OLLAMA_NOPRUNE='1'" in src)
check('模型已經完整就跳過 pull', 'if model_complete(LOCAL_MODELS, MODEL):' in src and '跳過' in src)
check('裝 Ollama 在背景跑（和雲端硬碟複製同時）', 'INSTALL = threading.Thread(' in src and 'INSTALL.join()' in src)
check('備份到雲端硬碟用單條連線', 'workers=1' in src)
# 2026-12-21：網路下載每秒 358 MB、雲端硬碟只有 59 MB，所以預設直接下載，不用等你按雲端硬碟的「允許」
check('預設直接從網路下載（不先連雲端硬碟）', "os.environ.get('COLAB_DRIVE_CACHE', 'auto')" in src
      and "if DRIVE_MODE == '1' and mount_drive()" in src)
check('網路太慢才改雲端硬碟', 'if pull_ok is None:' in src and 'DRIVE_FALLBACK_MB' in src)
import re as _re
check('最上層沒有直接連雲端硬碟', not _re.search(r'^drive\.mount\(', src, _re.M))
print(f'\n{sum(results)}/{len(results)} 通過')
sys.exit(0 if all(results) else 1)
