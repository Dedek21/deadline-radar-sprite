#!/usr/bin/env python3
"""Deadline Radar — a personal agent that lives on a Fly.io Sprite.

What it does
------------
- Keeps your deadlines/reminders in a JSON file on the Sprite's persistent
  disk, so they survive sleeps and restarts.
- Every time you open it (or hit /api/briefing) it works out what is urgent,
  what is next, and writes you a short daily briefing with countdowns.
- It checks your GitHub activity through a Sprites connector: the GitHub
  token lives in your Fly.io organization, never inside the Sprite. The
  agent discovers the connector with `sprite-env connectors find github`
  (Sprites 2) or uses $GITHUB_CONNECTOR_BASE if you set it, then calls the
  gateway with no Authorization header — the gateway attaches the credential.

Run it
------
    python3 agent.py serve          # web UI + API on $PORT (default 8080)
    python3 agent.py briefing       # print today's briefing and exit

No third-party dependencies: Python 3 standard library only.
"""

import json
import os
import subprocess
import sys
import urllib.request
import urllib.error
from datetime import datetime, timezone, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_FILE = Path(os.environ.get("DEADLINE_RADAR_DATA", ROOT / "data" / "reminders.json"))
WIB = timezone(timedelta(hours=7))  # Asia/Jakarta, the owner's timezone

SEED = [
    {"title": "Submit Fly.io Hack-mas entry", "due": "2027-01-02T15:00:00+07:00",
     "note": "Code link + demo link + X post tagging @flydotio"},
    {"title": "TokenPocket creator challenge deadline", "due": "2027-01-04T22:59:00+07:00",
     "note": "Post + submit on Superteam Earn"},
    {"title": "Ovelo creator contest deadline", "due": "2027-01-06T06:59:00+07:00",
     "note": "Content post + drop link in Discord/Telegram"},
]


# ---------------------------------------------------------------- store
def load_reminders():
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text())
        except (json.JSONDecodeError, OSError):
            pass
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(SEED, indent=2))
    return list(SEED)


def save_reminders(items):
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(json.dumps(items, indent=2))


def add_reminder(title, due_iso, note=""):
    items = load_reminders()
    items.append({"title": title, "due": due_iso, "note": note})
    save_reminders(items)
    return items


# ---------------------------------------------------------------- github connector
def discover_github_gateway():
    """Return the GitHub connector gateway base URL, or None.

    Order: explicit env override, then Sprites 2 discovery inside the Sprite.
    """
    base = os.environ.get("GITHUB_CONNECTOR_BASE", "").strip().rstrip("/")
    if base:
        return base
    try:
        out = subprocess.run(
            ["sprite-env", "connectors", "find", "github", "--json"],
            capture_output=True, text=True, timeout=10,
        )
        if out.returncode == 0 and out.stdout.strip():
            data = json.loads(out.stdout)
            conn = data.get("connector") or {}
            if data.get("match") == "connected" and conn.get("gateway_base_url"):
                return conn["gateway_base_url"].rstrip("/")
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        pass
    return None


def github_activity():
    """Summarize recent GitHub activity via the Sprites connector gateway.

    No Authorization header on purpose: the gateway identifies this Sprite
    and attaches the stored credential. The token never enters the Sprite.
    """
    base = discover_github_gateway()
    if not base:
        return {"connected": False,
                "detail": "GitHub connector not connected yet. In the Fly.io "
                          "dashboard open your organization -> Connectors -> "
                          "Add connection -> GitHub, then grant this Sprite access."}
    headers = {"Accept": "application/vnd.github+json",
               "User-Agent": "deadline-radar-sprite-agent"}
    try:
        req = urllib.request.Request(base + "/user", headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            user = json.loads(resp.read().decode())
        req = urllib.request.Request(
            base + "/user/repos?sort=updated&per_page=5", headers=headers)
        with urllib.request.urlopen(req, timeout=15) as resp:
            repos = json.loads(resp.read().decode())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        return {"connected": False, "detail": f"Connector call failed: {exc}"}
    return {
        "connected": True,
        "login": user.get("login"),
        "recent_repos": [
            {"name": r.get("full_name"), "updated_at": r.get("updated_at"),
             "url": r.get("html_url")}
            for r in repos[:5]
        ],
    }


# ---------------------------------------------------------------- briefing
def parse_due(value):
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=WIB)
    return dt


def humanize(delta):
    seconds = int(delta.total_seconds())
    if seconds < 0:
        seconds = -seconds
        suffix = "ago"
    else:
        suffix = "left"
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes = rem // 60
    if days:
        return f"{days}d {hours}h {suffix}"
    if hours:
        return f"{hours}h {minutes}m {suffix}"
    return f"{minutes}m {suffix}"


def build_briefing(now=None, include_github=True):
    now = now or datetime.now(WIB)
    items = []
    for r in load_reminders():
        due = parse_due(r.get("due", ""))
        if due is None:
            continue
        delta = due - now
        urgency = "overdue" if delta.total_seconds() < 0 else \
                  "urgent" if delta <= timedelta(hours=48) else "upcoming"
        items.append({**r, "due_wib": due.astimezone(WIB).strftime("%a %d %b %Y %H:%M WIB"),
                      "countdown": humanize(delta), "urgency": urgency,
                      "_sort": due})
    items.sort(key=lambda x: x["_sort"])
    for it in items:
        it.pop("_sort", None)

    lines = [f"Deadline Radar briefing — {now.strftime('%A, %d %B %Y %H:%M WIB')}"]
    if not items:
        lines.append("No deadlines on the radar. Add one and I will watch it.")
    for it in items:
        flag = {"overdue": "OVERDUE", "urgent": "URGENT", "upcoming": "next"}[it["urgency"]]
        lines.append(f"[{flag}] {it['title']} — {it['due_wib']} ({it['countdown']})"
                     + (f". {it['note']}" if it.get("note") else ""))

    gh = github_activity() if include_github else {"connected": False, "detail": "skipped"}
    if gh.get("connected"):
        lines.append(f"GitHub (via Sprites connector) as @{gh.get('login')}:")
        for repo in gh.get("recent_repos", []):
            lines.append(f"  - {repo['name']} (updated {repo['updated_at']})")
    else:
        lines.append(f"GitHub connector: {gh.get('detail')}")

    return {"generated_at": now.isoformat(), "reminders": items,
            "github": gh, "text": "\n".join(lines)}


# ---------------------------------------------------------------- web UI
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Deadline Radar — my Sprite agent</title>
<style>
  body{font-family:ui-rounded,system-ui,sans-serif;margin:0;padding:24px;color:#fff;
       background:repeating-linear-gradient(45deg,#7a0c0c 0 40px,#0d5c2e 40px 80px,#7a0c0c 80px 120px)}
  .card{max-width:720px;margin:0 auto;background:#fff8e7;color:#222;border:6px dashed #c00;
        border-radius:24px;padding:24px;box-shadow:0 10px 0 #0d5c2e}
  h1{margin:0 0 4px;font-size:32px} .sub{color:#555;margin-bottom:16px}
  .item{border:3px solid #0d5c2e;border-radius:14px;padding:12px;margin:10px 0;background:#fff}
  .urgent{border-color:#c00;background:#ffe9e9}.overdue{border-color:#000;background:#ddd}
  .flag{font-weight:800;text-transform:uppercase;font-size:12px;letter-spacing:1px}
  pre{white-space:pre-wrap;background:#122;color:#b6ffb6;padding:14px;border-radius:14px}
  input,button{font:inherit;padding:10px;border-radius:10px;border:2px solid #0d5c2e}
  button{background:#c00;color:#fff;border-color:#c00;font-weight:700;cursor:pointer}
  form{display:flex;gap:8px;flex-wrap:wrap;margin-top:14px} input{flex:1;min-width:160px}
</style></head><body><div class="card">
<h1>🎄 Deadline Radar 🎅</h1>
<div class="sub">A personal agent living on a Fly.io Sprite. It remembers my deadlines
on its persistent disk and checks my GitHub through a Sprites connector — the token
never enters the Sprite.</div>
<div id="items">Loading…</div>
<h3>Today's briefing</h3><pre id="briefing">…</pre>
<form id="add">
  <input name="title" placeholder="New deadline title" required>
  <input name="due" type="datetime-local" required>
  <button>Add deadline</button>
</form>
</div>
<script>
async function load(){
  const b = await (await fetch('/api/briefing')).json();
  document.getElementById('briefing').textContent = b.text;
  document.getElementById('items').innerHTML = b.reminders.map(r =>
    `<div class="item ${r.urgency}"><span class="flag">${r.urgency}</span>
     <div><strong>${r.title}</strong></div>
     <div>${r.due_wib} · ${r.countdown}</div><div>${r.note||''}</div></div>`).join('')
    || '<div class="item">No deadlines yet.</div>';
}
document.getElementById('add').addEventListener('submit', async e => {
  e.preventDefault();
  const f = new FormData(e.target);
  await fetch('/api/reminders', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify({title:f.get('title'), due:f.get('due')+':00+07:00'})});
  e.target.reset(); load();
});
load();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, content_type="application/json"):
        payload = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, PAGE, "text/html; charset=utf-8")
        elif self.path == "/api/briefing":
            self._send(200, json.dumps(build_briefing(), indent=2))
        elif self.path == "/api/reminders":
            self._send(200, json.dumps(load_reminders(), indent=2))
        elif self.path == "/health":
            self._send(200, json.dumps({"ok": True, "agent": "deadline-radar"}))
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        if self.path != "/api/reminders":
            self._send(404, json.dumps({"error": "not found"}))
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            title, due = str(data["title"]).strip(), str(data["due"]).strip()
            if not title or parse_due(due) is None:
                raise ValueError("title and a valid ISO due date are required")
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            self._send(400, json.dumps({"error": str(exc)}))
            return
        items = add_reminder(title, due, str(data.get("note", "")))
        self._send(201, json.dumps(items, indent=2))

    def log_message(self, fmt, *args):  # keep Sprite logs readable
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "serve"
    if cmd == "briefing":
        print(build_briefing()["text"])
        return 0
    if cmd == "serve":
        port = int(os.environ.get("PORT", "8080"))
        server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
        print(f"Deadline Radar listening on 0.0.0.0:{port}", flush=True)
        server.serve_forever()
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
