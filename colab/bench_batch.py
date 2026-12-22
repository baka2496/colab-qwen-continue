# 測「一次讀多少」（num_batch）對讀長提示速度的影響。在 Colab 終端機跑（會重新載入模型，測的時候別用 Qwen）：
#   curl -s https://raw.githubusercontent.com/baka2496/colab-qwen-continue/main/colab/bench_batch.py | python3 - 512 1024 2048
import json
import subprocess
import sys
import time
import urllib.request
import uuid

API = 'http://127.0.0.1:8095'
SRC = 'https://raw.githubusercontent.com/baka2496/colab-qwen-continue/main/colab/colab_tunnel_setup.py'


def call(path, data=None):
    req = urllib.request.Request(API + path, data=json.dumps(data).encode() if data else None,
                                 headers={'Content-Type': 'application/json'})
    return json.load(urllib.request.urlopen(req, timeout=600))


def ask(model, batch, text, n):
    # 開頭放亂數，避免吃到上一次的快取
    return call('/api/generate', {'model': model, 'prompt': uuid.uuid4().hex + '\n' + text, 'stream': False,
                                  'keep_alive': -1, 'options': {'num_batch': batch, 'num_predict': n}})


def posts():
    return sum('POST' in x and 'GIN' in x for x in open('/content/ollama.log', errors='replace'))


def main(batches):
    model = call('/api/ps')['models'][0]['name']
    text = urllib.request.urlopen(SRC).read().decode('utf-8')
    seen = posts()
    for b in batches:
        t = time.time()
        ask(model, b, text[:3000], 8)
        warm = time.time() - t
        seen += 1
        for _ in range(2):
            r = ask(model, b, text, 64)
            seen += 1
            if posts() > seen:  # 2026-12-22 測到一半使用者在用，互搶又一直重新載入，兩邊都變慢
                sys.exit('有人正在用 Qwen，停止測速（這次數字不準）')
            vram = subprocess.run('nvidia-smi --query-gpu=memory.used --format=csv,noheader', shell=True,
                                  capture_output=True, text=True).stdout.strip()
            print(f"batch {b}: read {r['prompt_eval_count']} tok {r['prompt_eval_count'] / r['prompt_eval_duration'] * 1e9:.0f}/s"
                  f" | write {r['eval_count'] / r['eval_duration'] * 1e9:.1f}/s | load+warm {warm:.0f}s | {vram}", flush=True)


if __name__ == '__main__':
    main([int(x) for x in sys.argv[1:]] or [512, 1024, 2048])
