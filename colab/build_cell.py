"""把 colab_tunnel_setup.py 包成一行，方便整格貼進 Colab：python build_cell.py → colab_cell.txt"""
import ast, base64, os

HERE = os.path.dirname(os.path.abspath(__file__))
s = open(os.path.join(HERE, 'colab_tunnel_setup.py'), encoding='utf-8').read()
ast.parse(s)  # 語法錯誤就在這裡停下
c = "import base64;exec(base64.b64decode('" + base64.b64encode(s.encode()).decode() + "').decode())"
open(os.path.join(HERE, 'colab_cell.txt'), 'w', encoding='utf-8').write(c)
print('語法OK，已寫入 colab_cell.txt，長度', len(c))
