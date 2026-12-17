# 只重建 Cloudflare 通道（模型、密碼門都不動），在主格跑完之後用：
#   import urllib.request; exec(urllib.request.urlopen('https://raw.githubusercontent.com/baka2496/colab-qwen-continue/main/colab/retunnel.py').read().decode('utf-8'))
# 會沿用主格產生的密碼（變數 key），印出新網址；電腦上的轉接站約 1 分鐘內自己讀到。
import re
import subprocess
import time

CF_LOG = '/content/cf.log'
REGISTERED = 'Registered tunnel connection'


def start_tunnel(wait_url=40, wait_registered=40):
    """開一條通道，回傳 (網址, 原因)。拿到網址「而且」真的連上 Cloudflare 才算成功。"""
    subprocess.run('pkill -f "cloudflared tunnel"', shell=True)
    subprocess.Popen(['/content/cloudflared', 'tunnel', '--url', 'http://127.0.0.1:8096', '--no-autoupdate'],
                     stdout=open(CF_LOG, 'w'), stderr=subprocess.STDOUT)
    url, log = None, ''
    for _ in range(wait_url + wait_registered):
        time.sleep(1)
        with open(CF_LOG) as f:
            log = f.read()
        if 'provisioning failed' in log:
            return None, '申請網址失敗'
        m = re.search(r'https://[a-z0-9-]+\.trycloudflare\.com', log)
        if m:
            url = m.group(0)
        if url and REGISTERED in log:
            return url, 'ok'
    return None, ('拿到網址但一直沒連上' if url else '沒拿到網址')


if __name__ == '__main__' or 'key' in globals():
    url = None
    for attempt in range(1, 5):
        url, why = start_tunnel()
        if url:
            break
        print(f'通道第 {attempt} 次失敗（{why}），{10 * attempt} 秒後重試')
        time.sleep(10 * attempt)
    print('URL', url)
    if url and 'key' in globals():
        print('\n電腦上的自動轉接站會自己讀到下面這行（筆記本自動存檔後約 1 分鐘內）：')
        print("[IO.File]::WriteAllText(\"$HOME\\.continue\\.env\", \"COLAB_QWEN_URL=%s/v1`nCOLAB_QWEN_KEY=%s`n\")"
              % (url, globals()['key']))
    elif url:
        print('找不到密碼（變數 key）：請先跑主格')
    else:
        print('通道還是沒建好，等 1 分鐘再跑一次這格')
