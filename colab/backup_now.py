# 只把這台 Colab 上已經下載好的模型備份到 Google 雲端硬碟（不重開 Ollama，正在用的連線不會斷）。
# 用法：在 Colab 新增一格貼下面兩行執行（會跳出「允許存取 Google 雲端硬碟」，按允許）
#   import urllib.request
#   exec(urllib.request.urlopen('https://raw.githubusercontent.com/baka2496/colab-qwen-continue/main/colab/backup_now.py').read().decode('utf-8'))
import ast, json, os, time, urllib.request

_src = urllib.request.urlopen('https://raw.githubusercontent.com/baka2496/colab-qwen-continue/main/colab/colab_tunnel_setup.py'
                              ).read().decode('utf-8')
_g = {'os': os, 'json': json}
_names = ('manifest_relpath', 'model_files', 'model_complete', 'copy_file_parallel', 'copy_model')
exec(compile(ast.Module(body=[n for n in ast.parse(_src).body if isinstance(n, ast.FunctionDef) and n.name in _names],
                        type_ignores=[]), 'colab_tunnel_setup.py', 'exec'), _g)
_model = globals().get('COLAB_MODEL') or os.environ.get('COLAB_MODEL') or 'eriktonon/qwen4-uncensored:35b-a3b'
_local = os.path.expanduser('~/.ollama/models')
_cache = '/content/drive/MyDrive/colab-qwen-cache/ollama-models'
if not _g['model_complete'](_local, _model):
    print('這台 Colab 上還沒有完整的模型，先按「全部執行」等它下載完再備份')
else:
    if not os.path.isdir('/content/drive/MyDrive'):
        from google.colab import drive
        drive.mount('/content/drive')
    if _g['model_complete'](_cache, _model):
        print('雲端硬碟已經有完整的備份，不用再備份')
    else:
        _t = time.time()
        _n = _g['copy_model'](_local, _cache, _model, log=lambda *a, **k: None, workers=1)  # 寫雲端硬碟用單條（實測每秒 244 MB 已夠快）
        _s = max(time.time() - _t, 1)
        print(f'備份完成：{_n / 1024 ** 3:.1f} GB，花了 {round(_s)} 秒（每秒 {_n / 1024 ** 2 / _s:.0f} MB）')
    print('雲端硬碟備份完整：', _g['model_complete'](_cache, _model))
