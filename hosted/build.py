"""Assemble the hosted pilot: the same static front end, the Python service as a bundle, and the bridge."""
import json, shutil, sys
from pathlib import Path
SRC = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1] if len(sys.argv) > 1 else '/home/claude/hosted-dist')
if OUT.exists():
    shutil.rmtree(OUT)
shutil.copytree(SRC / 'static', OUT)
bundle = {'app.py': (SRC / 'app.py').read_text(encoding='utf-8')}
for f in sorted((SRC / 'integration').rglob('*')):
    if f.is_file() and f.suffix in ('.py', '.json', '.csv') and '__pycache__' not in f.parts:
        bundle[str(f.relative_to(SRC))] = f.read_text(encoding='utf-8')
(OUT / 'pybundle.json').write_text(json.dumps(bundle), encoding='utf-8')
shutil.copy(SRC / 'hosted' / 'bridge.js', OUT / 'bridge.js')
h = (OUT / 'index.html').read_text(encoding='utf-8')
h = h.replace('<title>Service Twin · TMHNA</title>', '<title>Service Twin · TMHNA</title>\n<meta name="claude:search" content="Service Twin is a field service, parts and plant quality application for forklift trucks. Technicians work fault jobs, managers approve parts, customers track their fleet, and plant quality leads follow each unit from weld to ship. It looks like an enterprise operations console with a sign-in page, side navigation and data tables.">', 1)
h = h.replace('<script src="kg.js', '<script src="bridge.js"></script>\n<script src="kg.js', 1)
(OUT / 'index.html').write_text(h, encoding='utf-8')
print(OUT, sum(1 for _ in OUT.rglob('*') if _.is_file()), 'files')
