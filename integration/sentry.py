"""Minimal Sentry client (standard library only): sends server errors to Sentry through its envelope API.
Set SENTRY_DSN to turn it on. Nothing personal is sent: the event carries the role, never the name or email."""
import json
import os
import threading
import traceback
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone

DSN = os.environ.get('SENTRY_DSN', '')


def parts(dsn=DSN):
    if not dsn:
        return None
    u = urllib.parse.urlsplit(dsn)
    project = u.path.strip('/')
    return dict(key=u.username, origin=f'{u.scheme}://{u.hostname}', url=f'{u.scheme}://{u.hostname}/api/{project}/envelope/'
                + f'?sentry_key={u.username}&sentry_version=7')


def capture(exc, path='', role='', env='pilot', release='service-twin'):
    p = parts()
    if not p:
        return
    eid = uuid.uuid4().hex
    tb = traceback.extract_tb(exc.__traceback__)
    event = dict(event_id=eid, timestamp=datetime.now(timezone.utc).isoformat(), platform='python', level='error',
                 environment=env, release=release, server_name='service-twin', transaction=path,
                 tags=dict(role=role or 'none', path=path),
                 exception=dict(values=[dict(type=type(exc).__name__, value=str(exc)[:500],
                                             stacktrace=dict(frames=[dict(filename=f.filename.rsplit('/', 1)[-1], function=f.name,
                                                                          lineno=f.lineno, in_app=True) for f in tb]))]))
    body = (json.dumps(dict(event_id=eid, sent_at=event['timestamp'])) + '\n' + json.dumps(dict(type='event')) + '\n'
            + json.dumps(event)).encode()

    def send():
        try:
            urllib.request.urlopen(urllib.request.Request(p['url'], data=body, method='POST',
                                                          headers={'Content-Type': 'application/x-sentry-envelope'}), timeout=5)
        except Exception:
            pass   # monitoring must never break the app
    threading.Thread(target=send, daemon=True).start()
