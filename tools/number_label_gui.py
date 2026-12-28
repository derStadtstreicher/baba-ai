"""Labelling GUI for jersey numbers: the rows of tools/number_sheet.py as a page in the browser.

The same stretches as the sheets (same selection, same row numbers), served by a small local
web server (the venv has no tkinter). A row shows the SHOW torso crops of the sheet, `m` shows
up to MORE crops of the stretch. Keys: digits + Enter, `?` unreadable, `n` none (referee,
staff), `x` mixed, Backspace, ← / → previous / next row, `u` next row without an answer.

Every answer rewrites ANSWERS.csv (the sheet columns without the images); a restart picks it up
again. `number_sheet.py read` takes it next to .xlsx files, so GUI and shared sheets combine.

Runs without the pipeline environment: needs numpy only (Pillow for number_sheet's import).

Usage: python tools/number_label_gui.py CROPS.npz ANSWERS.csv --game 1080 --half-s 2813
                                        [--roster GT.csv] [--rows 400] [--port 8765]
"""
import argparse
import csv
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import number_sheet as ns     # noqa: E402

MORE = 24               # crops of a stretch shown with `m`
ANSWER_FIELDS = tuple(h for h in ns.HEADER if h != "images")


def sheet_rows(d, half_s, n_rows):
    """The rows of number_sheet make: list of dict(row, track, team, frame_from, ..., show, more)."""
    fps = float(d["fps"])
    frame = d["frame"]
    segs = ns.stretches(frame, d["track_id"], d["team"], d["torso_h"], d["cover"], fps)
    out = []
    for j, s in enumerate(ns.choose(segs, frame, half_s, fps, n_rows)):
        rows = s["rows"]
        more = rows[np.unique(np.linspace(0, len(rows) - 1, min(MORE, len(rows))).round().astype(int))]
        f0, f1 = int(frame[rows[0]]), int(frame[rows[-1]])
        t = f0 / fps
        out.append(dict(row=j + 1, track=s["track"], team=s["team"], frame_from=f0, frame_to=f1,
                        time=f"{int(t // 60)}:{int(t % 60):02d}", half=s["half"] + 1,
                        show=[int(i) for i in ns.show_rows(rows, d["torso_h"])],
                        more=[int(i) for i in more]))
    return out


def load_answers(path, rows):
    """Answers of an earlier run, by row; rows whose stretch differs are dropped with a warning."""
    if not os.path.exists(path):
        return {}
    by_row = {r["row"]: r for r in rows}
    out, bad = {}, 0
    for a in csv.DictReader(open(path)):
        r = by_row.get(int(a["row"]))
        if r is None or (int(a["track"]), int(a["frame_from"])) != (r["track"], r["frame_from"]):
            bad += 1
            continue
        out[r["row"]] = dict(number=a["number"], by=a.get("by", ""), note=a.get("note", ""))
    if bad:
        print(f"warning: {bad} answers in {path} do not match the rows (other crops or --rows?)")
    return out


def save_answers(path, rows, answers):
    tmp = os.path.join(os.path.dirname(os.path.abspath(path)), "." + os.path.basename(path) + ".tmp")
    with open(tmp, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=ANSWER_FIELDS)
        w.writeheader()
        for r in rows:
            if r["row"] in answers:
                w.writerow({**{k: r[k] for k in ANSWER_FIELDS if k in r}, **answers[r["row"]]})
    os.replace(tmp, path)


def clean(v):
    """An answer as number_sheet read takes it: 0–99, ?, none, mixed or "" (no answer); else None."""
    v = str(v).strip().lower()
    if v in ("",) + ns.SPECIAL or (v.isdigit() and int(v) <= 99):
        return str(int(v)) if v.isdigit() else v
    return None


def handler(state):
    d, rows, lock = state["d"], state["rows"], threading.Lock()
    n_crops = len(d["offsets"]) - 1

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, ctype="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/":
                with lock:
                    data = json.dumps(dict(game=state["game"], choices=state["choices"], rows=rows,
                                           answers=state["answers"]))
                self.send(200, PAGE.replace("__DATA__", data.replace("</", "<\\/")).encode(),
                          "text/html; charset=utf-8")
            elif self.path.startswith("/crop/") and self.path[6:].isdigit() and int(self.path[6:]) < n_crops:
                i = int(self.path[6:])
                self.send(200, bytes(d["data"][d["offsets"][i]:d["offsets"][i + 1]]), "image/jpeg")
            else:
                self.send(404, b"{}")

        def do_POST(self):
            try:
                a = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                row, number = int(a["row"]), clean(a.get("number", ""))
            except (ValueError, KeyError, TypeError):
                return self.send(400, b'{"error": "bad request"}')
            if self.path != "/answer" or number is None or not 1 <= row <= len(rows):
                return self.send(400, b'{"error": "number must be 0-99, ?, none or mixed"}')
            with lock:
                if number == "":
                    state["answers"].pop(row, None)
                else:
                    state["answers"][row] = dict(number=number, by=str(a.get("by", ""))[:20],
                                                 note=str(a.get("note", ""))[:200])
                save_answers(state["out"], rows, state["answers"])
            self.send(200, json.dumps(dict(ok=True, n=len(state["answers"]))).encode())

    return H


PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Number labelling</title>
<style>
:root { --bg:#f4f4f2; --fg:#1d1d1b; --mute:#6b6b66; --card:#fff; --line:#d8d8d2; --acc:#c98a00; --ok:#2f7d3a; }
@media (prefers-color-scheme: dark) { :root { --bg:#161615; --fg:#ececea; --mute:#9a9a94; --card:#22221f; --line:#3a3a36; --acc:#f0b429; --ok:#6cc47a; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--fg); font:15px/1.4 system-ui, sans-serif; }
header { display:flex; flex-wrap:wrap; gap:12px; align-items:center; padding:10px 16px; border-bottom:1px solid var(--line); }
header h1 { font-size:16px; margin:0 8px 0 0; }
.bar { flex:1; min-width:120px; height:8px; background:var(--line); border-radius:4px; overflow:hidden; }
.bar div { height:100%; background:var(--ok); width:0; }
main { max-width:1100px; margin:0 auto; padding:16px; }
.info { color:var(--mute); margin-bottom:10px; display:flex; flex-wrap:wrap; gap:14px; }
.info b { color:var(--fg); }
.crops { display:grid; grid-template-columns:repeat(auto-fill, minmax(150px, 1fr)); gap:6px; }
.crops.more { grid-template-columns:repeat(auto-fill, minmax(110px, 1fr)); }
.crops img { width:100%; aspect-ratio:1; object-fit:contain; background:#000; border-radius:4px; }
.entry { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin:16px 0; }
.num { font-size:44px; font-weight:700; min-width:150px; padding:4px 14px; border:2px solid var(--acc); border-radius:8px; background:var(--card); text-align:center; }
.num.saved { border-color:var(--ok); }
button { font:inherit; padding:8px 12px; border:1px solid var(--line); border-radius:6px; background:var(--card); color:var(--fg); cursor:pointer; }
button:hover { border-color:var(--acc); }
.choices { display:flex; flex-wrap:wrap; gap:6px; margin-bottom:12px; }
.choices button { min-width:52px; font-size:18px; font-weight:600; }
.choices button.sp { font-weight:400; font-size:15px; }
input[type=text] { font:inherit; padding:7px 10px; border:1px solid var(--line); border-radius:6px; background:var(--card); color:var(--fg); }
.keys { color:var(--mute); font-size:13px; margin-top:16px; }
kbd { border:1px solid var(--line); border-radius:3px; padding:0 4px; background:var(--card); }
.msg { color:#c0392b; min-height:1.4em; }
</style></head><body>
<header>
  <h1 id="title">Number labelling</h1>
  <span id="count"></span>
  <div class="bar"><div id="bar"></div></div>
  <label>by <input type="text" id="by" size="5" placeholder="initials"></label>
  <label>row <input type="text" id="jump" size="4"></label>
</header>
<main>
  <div class="info" id="info"></div>
  <div class="crops" id="crops"></div>
  <div class="entry">
    <div class="num" id="num">&nbsp;</div>
    <button id="prev">← prev</button><button id="next">next →</button>
    <button id="todo">next open (u)</button><button id="more">more images (m)</button>
    <button id="clear">clear answer</button>
  </div>
  <div class="choices" id="choices"></div>
  <label>note <input type="text" id="note" size="40"></label>
  <div class="msg" id="msg"></div>
  <div class="keys"><kbd>0–9</kbd> number, <kbd>Enter</kbd> save + next, <kbd>?</kbd> unreadable,
    <kbd>n</kbd> none (referee, staff), <kbd>x</kbd> mixed (more than one person), <kbd>Backspace</kbd>,
    <kbd>←</kbd>/<kbd>→</kbd> rows, <kbd>u</kbd> next open row, <kbd>m</kbd> more images.
    A number counts even if only one image shows it — but better <kbd>?</kbd> than a guess.</div>
</main>
<script>
let D, i = 0, typed = "", more = false;
const $ = id => document.getElementById(id);
const store = (k, v) => { try { v === undefined ? v = localStorage.getItem(k) : localStorage.setItem(k, v); } catch (e) {} return v; };
$("by").value = store("by") || "";
$("by").onchange = () => store("by", $("by").value.trim());

{
  const d = D = __DATA__;
  $("title").textContent = "Numbers – game " + d.game;
  const c = $("choices");
  for (const v of d.choices) {
    const b = document.createElement("button");
    b.textContent = v; if (isNaN(v)) b.className = "sp";
    b.onclick = () => answer(v);
    c.appendChild(b);
  }
  const first = d.rows.findIndex(r => !d.answers[r.row]);
  show(first < 0 ? 0 : first);
}

function show(k) {
  i = Math.max(0, Math.min(D.rows.length - 1, k));
  const r = D.rows[i], a = D.answers[r.row];
  typed = a ? a.number : "";
  $("note").value = a ? a.note : "";
  $("info").innerHTML = `<span>row <b>${r.row}</b> / ${D.rows.length}</span><span>time <b>${r.time}</b> (half ${r.half})</span>` +
    `<span>track ${r.track}</span><span>${r.team}</span><span>frames ${r.frame_from}–${r.frame_to}</span>`;
  const ids = more ? r.more : r.show;
  $("crops").className = more ? "crops more" : "crops";
  $("crops").innerHTML = ids.map(c => `<img src="crop/${c}" alt="">`).join("");
  $("msg").textContent = "";
  draw();
  // preload the next row's images
  const n = D.rows[i + 1]; if (n) for (const c of (more ? n.more : n.show)) new Image().src = "crop/" + c;
}

function draw() {
  const r = D.rows[i], a = D.answers[r.row];
  $("num").textContent = typed || " ";
  $("num").className = "num" + (a && a.number === typed ? " saved" : "");
  const n = Object.keys(D.answers).length;
  $("count").textContent = `${n} / ${D.rows.length} done`;
  $("bar").style.width = (100 * n / D.rows.length) + "%";
}

function answer(v) {
  const r = D.rows[i], by = $("by").value.trim(), note = $("note").value.trim();
  if (v !== "" && !by) { $("msg").textContent = "Please enter your initials in “by” first."; $("by").focus(); return; }
  fetch("answer", { method: "POST", headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ row: r.row, number: v, by, note }) })
    .then(res => res.json().then(j => ({ ok: res.ok, j })))
    .then(({ ok, j }) => {
      if (!ok) { $("msg").textContent = j.error || "not saved"; return; }
      if (v === "") { delete D.answers[r.row]; typed = ""; draw(); return; }
      D.answers[r.row] = { number: v, by, note };
      show(i + 1 < D.rows.length ? i + 1 : i);
    })
    .catch(() => { $("msg").textContent = "Not saved: is the labelling server still running?"; });
}

function nextOpen() {
  for (let k = 1; k <= D.rows.length; k++) {
    const j = (i + k) % D.rows.length;
    if (!D.answers[D.rows[j].row]) return show(j);
  }
  $("msg").textContent = "All rows have an answer.";
}

$("prev").onclick = () => show(i - 1);
$("next").onclick = () => show(i + 1);
$("todo").onclick = nextOpen;
$("more").onclick = () => { more = !more; show(i); };
$("clear").onclick = () => answer("");
$("jump").onchange = () => { const k = D.rows.findIndex(r => r.row == $("jump").value); if (k >= 0) show(k); $("jump").value = ""; $("jump").blur(); };
$("note").onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); $("note").blur(); if (typed) answer(typed); } };

document.onkeydown = e => {
  if (!D || e.target.tagName === "INPUT" || e.ctrlKey || e.metaKey || e.altKey) return;
  const k = e.key;
  if (/^[0-9]$/.test(k)) typed = (/^[0-9]$/.test(typed) ? typed : "") + k;
  else if (k === "Backspace") typed = typed.slice(0, -1);
  else if (k === "Enter") { if (typed) answer(typed); return e.preventDefault(); }
  else if (k === "?") return answer("?");
  else if (k === "n") return answer("none");
  else if (k === "x") return answer("mixed");
  else if (k === "ArrowLeft") return show(i - 1);
  else if (k === "ArrowRight") return show(i + 1);
  else if (k === "u") return nextOpen();
  else if (k === "m") { more = !more; return show(i); }
  else return;
  e.preventDefault();
  draw();
};
</script></body></html>
"""


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("crops")
    ap.add_argument("answers", help="CSV the answers go to (read again on a restart)")
    ap.add_argument("--game", required=True)
    ap.add_argument("--half-s", type=float, required=True, help="video second of halftime (as for the sheets)")
    ap.add_argument("--roster", help="timed scoresheet CSV: its numbers become buttons")
    ap.add_argument("--rows", type=int, default=ns.ROWS, help="as for the sheets, so row numbers match")
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 lets others in the network label too")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args(argv)
    npz = np.load(a.crops)
    d = {k: npz[k] for k in ("data", "offsets", "frame", "track_id", "team", "torso_h", "cover", "fps")}
    rows = sheet_rows(d, a.half_s, a.rows)
    state = dict(d=d, rows=rows, game=a.game, out=a.answers, answers=load_answers(a.answers, rows),
                 choices=list(ns.SPECIAL) + [str(n) for n in (ns.read_roster(a.roster) if a.roster else [])])
    srv = ThreadingHTTPServer((a.host, a.port), handler(state))
    url = f"http://{'localhost' if a.host in ('127.0.0.1', '0.0.0.0') else a.host}:{a.port}/"
    print(f"{len(rows)} rows, {len(state['answers'])} answered; answers go to {a.answers}\n"
          f"open {url}  (Ctrl+C stops; every answer is saved at once)")
    if not a.no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    sys.exit(main())
