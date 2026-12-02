# Demo services

Two standalone, in-memory HTTP services used to demonstrate the panel's
dynamic notifications and timers. They are intentionally independent of
the `habi_panel` integration and of Home Assistant: any process that can
speak the small JSON API below can replace them.

| Service | Default URL | Run |
| --- | --- | --- |
| `notification-service` | `http://127.0.0.1:8099` | `python3 demo_services/notification-service/server.py` |
| `time-service` | `http://127.0.0.1:8100` | `python3 demo_services/time-service/server.py` |

Both use only the Python standard library.

## Home Assistant setup

The integration polls these services and forwards the results to paired
panels over their existing WebSocket session. Set the URLs in the
integration entry's **Configure** dialog (options) if they are not on
the Home Assistant host. If Home Assistant runs in a container,
`127.0.0.1` refers to the container, not the host.

## notification-service

```bash
curl -X POST http://127.0.0.1:8099/notifications \
  -H 'Content-Type: application/json' \
  -d '{"title":"Front door","message":"Motion detected"}'

curl http://127.0.0.1:8099/notifications
curl -X DELETE http://127.0.0.1:8099/notifications
```

- `GET /notifications` returns `{"notifications": [{id, title, message, created_at}]}`.
- `POST /notifications` accepts `{"title": "...", "message": "..."}` and
  returns `{"notification": {...}}`.
- `DELETE /notifications` clears all; `DELETE /notifications/<id>`
  dismisses one.

## time-service

```bash
curl -X POST http://127.0.0.1:8100/timers \
  -H 'Content-Type: application/json' \
  -d '{"name":"Tea","duration":"5m"}'

curl http://127.0.0.1:8100/timers
curl -X DELETE http://127.0.0.1:8100/timers
```

- `GET /timers` returns `{"timers": [{id, name, duration_seconds, remaining_seconds}]}`,
  nearest first, with expired timers removed.
- `POST /timers` accepts `{"name": "...", "duration": ...}`. `duration`
  is seconds or a compact string such as `90s`, `5m`, or `1h30m`.
- `DELETE /timers` cancels all; `DELETE /timers/<id>` cancels one.

State is in memory and is lost on restart.

## Sending from Home Assistant

A `rest_command` is enough to drive the demos from automations:

```yaml
rest_command:
  habi_demo_notify:
    url: http://127.0.0.1:8099/notifications
    method: POST
    content_type: application/json
    payload: '{"title": "{{ title }}", "message": "{{ message }}"}'
  habi_demo_timer:
    url: http://127.0.0.1:8100/timers
    method: POST
    content_type: application/json
    payload: '{"name": "{{ name }}", "duration": {{ seconds }}}'
```

Then call `rest_command.habi_demo_notify` / `rest_command.habi_demo_timer`
from an automation. The panel picks the changes up on its next poll.
