"""Plant MES adapter: unit genealogy (route steps, readings, andon stops) for Columbus Plant 5. Read-only.

One contract, two targets, chosen by the MES_MODE environment variable:
  SANDBOX (default)  reads the MES export in sources/mes/units.json, the same shape the LIVE API returns.
  LIVE               GET {MES_BASE_URL}/units?plant=C100 with "Authorization: Bearer {MES_API_KEY}".
Callers never know which target answered. Nothing in this module writes to the MES or to machine controls.
"""
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

SRC = Path(__file__).parent / 'sources' / 'mes'
REQUIRED_UNIT = ('serial', 'brand', 'model', 'order', 'plant', 'steps')
REQUIRED_STEP = ('code', 'name', 'area', 'station', 'status')


class MesError(Exception):
    pass


def mode():
    return os.environ.get('MES_MODE', 'SANDBOX').upper()


def _validate(export):
    """Schema check on every record. Records that fail are set aside, not loaded (same rule as the graph loader)."""
    good, rejected = [], []
    for u in export.get('units', []):
        missing = [k for k in REQUIRED_UNIT if k not in u]
        bad_steps = [s for s in u.get('steps', []) if any(k not in s for k in REQUIRED_STEP)]
        if missing or bad_steps:
            rejected.append(dict(record=u.get('serial', '?'), rule=f"missing {', '.join(missing) or 'step fields'}"))
        else:
            good.append(u)
    return dict(export, units=good), rejected


def fetch(plant='C100'):
    """Returns (export, rejected, source_label)."""
    if mode() == 'LIVE':
        base, key = os.environ.get('MES_BASE_URL', '').rstrip('/'), os.environ.get('MES_API_KEY', '')
        if not base or not key:
            raise MesError('MES_MODE=LIVE needs MES_BASE_URL and MES_API_KEY.')
        req = urllib.request.Request(f'{base}/units?plant={plant}', headers={'Authorization': f'Bearer {key}',
                                                                             'Accept': 'application/json'})
        last = None
        for _ in range(2):   # one retry on a network error
            try:
                with urllib.request.urlopen(req, timeout=8) as r:
                    export = json.loads(r.read())
                break
            except urllib.error.HTTPError as e:
                raise MesError(f'MES answered HTTP {e.code}') from e
            except (urllib.error.URLError, TimeoutError) as e:
                last = e
        else:
            raise MesError(f'MES not reachable: {last}')
        export, rejected = _validate(export)
        return export, rejected, f'MES API ({base})'
    export = json.loads((SRC / 'units.json').read_text(encoding='utf-8'))
    export, rejected = _validate(export)
    return export, rejected, 'MES export (sandbox)'


def seed(name):
    return json.loads((SRC / name).read_text(encoding='utf-8'))
