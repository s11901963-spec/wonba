"""Tries an installed NEXORA the way a factory would: starts it, makes the first account, asks every page for its data, analyses the
example factory, makes its papers, plans an order, lets a phone in by a code, stops it, and finds everything again after a new start.

    python try.py REPORT.json COMMAND [ARGUMENTS…]        COMMAND starts NEXORA's own program, for example:  nexora
"""

from __future__ import annotations

import base64
import datetime
import http.cookiejar
import http.server
import io
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPORT, COMMAND = Path(sys.argv[1]), sys.argv[2:]
ME = {"email": "owner@factory.sa", "name": "صاحب المصنع", "password": "long-enough-1"}
HOME = Path(os.environ.get("NEXORA_HOME") or (Path(os.environ["LOCALAPPDATA"]) / "NEXORA" if sys.platform == "win32" else Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "nexora"))
done: list[dict[str, Any]] = []
if isinstance(sys.stdout, io.TextIOWrapper):  # a window that knows no Arabic shows a mark instead, and the trial goes on
    sys.stdout.reconfigure(errors="replace")
PICTURE = (  # a small photographed paper
    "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"
)


class Visitor:
    def __init__(self, address: str, trust: Path | None = None) -> None:
        self.address, self.jar = address, http.cookiejar.CookieJar()
        context = ssl.create_default_context(cafile=str(trust)) if trust else ssl.create_default_context()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=context), urllib.request.HTTPCookieProcessor(self.jar))

    def ask(self, method: str, path: str, body: Any = None, expect: int = 200) -> Any:
        request = urllib.request.Request(self.address + path, method=method, data=None if body is None else json.dumps(body).encode(), headers={"content-type": "application/json", "x-nexora-client": "web", "accept-language": "ar"})
        try:
            with self.opener.open(request, timeout=120) as reply:
                raw, status = reply.read(), reply.status
        except urllib.error.HTTPError as error:
            raw, status = error.read(), error.code
        assert expect == 0 or status == expect, f"{method} {path} answered {status}: {raw[:300]!r}"
        if expect == 0:
            return status
        try:
            return json.loads(raw)
        except ValueError:
            return raw


def step(name: str) -> Any:
    def run(work: Any) -> Any:
        began, note = time.monotonic(), ""
        try:
            note, ok = str(work() or ""), True
        except Exception as error:  # noqa: BLE001 (every kind of trouble belongs in the report)
            note, ok = f"{type(error).__name__}: {error}"[:600], False
        done.append({"step": name, "ok": ok, "seconds": round(time.monotonic() - began, 2), "note": note})
        print(("ok   " if ok else "FAIL ") + f"{done[-1]['seconds']:7.2f} s  {name}  {note}", flush=True)
        return ok

    return run


def told() -> dict[str, Any]:
    return json.loads((HOME / "computer.json").read_text("utf-8"))


def program(*words: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([*COMMAND, *words], capture_output=True, text=True, timeout=180, check=False)


def ready() -> str:
    until = time.monotonic() + 120
    while time.monotonic() < until:
        try:
            address = f"http://127.0.0.1:{told()['port']}"
            if Visitor(address).ask("GET", "/api/health")["status"] == "ok":
                return address
        except (OSError, ValueError, AssertionError, KeyError):
            pass
        time.sleep(0.1)
    log = HOME / "logs" / "nexora.log"
    raise TimeoutError("NEXORA did not answer. " + (log.read_text("utf-8")[-1500:] if log.is_file() else "It left no log."))


state: dict[str, Any] = {}


@step("starts, and answers")
def _() -> str:
    said = program("start", "--no-browser")
    state["address"] = ready()
    state["owner"] = Visitor(state["address"])
    return f"{state['address']} {said.stdout.strip()} {said.stderr.strip()[-300:]}"


@step("shows its page")
def _() -> None:
    page = state["owner"].ask("GET", "/")
    assert b"NEXORA" in page and b"/assets/" in page


@step("makes the first account")
def _() -> None:
    assert state["owner"].ask("GET", "/api/v1/auth/state")["setup_required"]
    assert state["owner"].ask("POST", "/api/v1/auth/setup", ME | {"factory": "مصنع الواحة"})["role"] == "admin"
    assert state["owner"].ask("GET", "/api/v1/auth/state")["factory"] == "مصنع الواحة"
    state["mine"] = state["owner"].ask("GET", "/api/v1/plants")[0]["id"]


@step("answers every question that has no name in its address")
def _() -> str:
    paths = [p for p, ways in state["owner"].ask("GET", "/api/openapi.json")["paths"].items() if "get" in ways and "{" not in p]
    broken = [f"{p} {s}" for p in paths if (s := state["owner"].ask("GET", p, expect=0)) >= 500 and s != 503]  # 503: something outside this computer did not answer
    assert not broken, "; ".join(broken)
    return f"{len(paths)} addresses"


@step("analyses the example factory")
def _() -> str:
    state["plant"] = state["owner"].ask("POST", "/api/v1/plants", {"example": True, "language": "ar"})["id"]
    found = state["owner"].ask("GET", f"/api/v1/plants/{state['plant']}/analysis")
    assert found["ready"] and found["advice"], str(found)[:300]
    return f"{len(found['advice'])} pieces of advice"


@step("makes the PDF and the Excel file")
def _() -> str:
    pdf = state["owner"].ask("GET", f"/api/v1/plants/{state['plant']}/report.pdf?lang=ar")
    excel = state["owner"].ask("GET", f"/api/v1/plants/{state['plant']}/report.xlsx?lang=ar")
    assert pdf[:4] == b"%PDF" and excel[:2] == b"PK"
    return f"{len(pdf) // 1000} KB, {len(excel) // 1000} KB"


@step("keeps a live connection open")
def _() -> None:
    host, port = state["address"].removeprefix("http://").split(":")
    cookies = "; ".join(f"{c.name}={c.value}" for c in state["owner"].jar)
    with socket.create_connection((host, int(port)), 10) as s:
        s.sendall(f"GET /api/v1/live HTTP/1.1\r\nHost: {host}:{port}\r\nOrigin: {state['address']}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\nCookie: {cookies}\r\n\r\n".encode())
        assert s.recv(200).startswith(b"HTTP/1.1 101")


@step("remembers what got the line running again")
def _() -> str:
    found = state["owner"].ask("POST", "/api/v1/memory/example", {"plant_id": state["plant"], "language": "ar"})
    assert found["known"] and found["invented"], str(found)[:300]
    pdf = state["owner"].ask("GET", f"/api/v1/memory/manual.pdf?plant_id={state['plant']}&lang=ar")
    assert pdf[:4] == b"%PDF"
    return f"{found['stops']} stops, {len(pdf) // 1000} KB"


@step("keeps what an old gauge says, tells when it is outside, and hands out the sheet of the day")
def _() -> str:
    own = state["owner"]
    gauge = own.ask("POST", "/api/v1/gauges", {"name": "ضغط الغلاية", "unit": "bar", "marks": [{"angle": 225, "value": 0}, {"angle": 135, "value": 10}], "low": 4, "high": 8})["id"]
    assert own.ask("POST", f"/api/v1/gauges/{gauge}/readings", {"value": 6.2, "round_id": "r1"})["state"] == "in"
    assert own.ask("POST", f"/api/v1/gauges/{gauge}/readings", {"value": 9.1, "round_id": "r2"})["state"] == "high"
    until = time.monotonic() + 15  # people are told a moment later
    while not any("9.1" in x["title"] for x in own.ask("GET", "/api/v1/notifications")["items"]):
        assert time.monotonic() < until, "nobody was told"
        time.sleep(0.5)
    pdf, xlsx = own.ask("GET", "/api/v1/gauges/sheet.pdf?lang=ar"), own.ask("GET", "/api/v1/gauges/sheet.xlsx?lang=ar")
    assert pdf[:4] == b"%PDF" and xlsx[:2] == b"PK"
    hall = own.ask("GET", "/api/v1/wall")
    assert hall["gauges"][0]["state"] == "high", str(hall)[:300]
    return f"{len(pdf) // 1000} KB"


@step("reads a display with digits, and puts the day into one message with what to do first")
def _() -> str:
    own = state["owner"]
    oven = own.ask("POST", "/api/v1/gauges", {"name": "الفرن", "unit": "°C", "low": 210, "high": 240, "face": "digits:1"})["id"]
    assert own.ask("POST", f"/api/v1/gauges/{oven}/readings", {"value": 224.6})["state"] == "in"
    watch = own.ask("POST", "/api/v1/shifts", {"plant_id": state["mine"], "station": "", "way": "touch"})["id"]
    own.ask("PUT", f"/api/v1/shifts/{watch}", {"length_s": 1200, "pieces": 160, "bad": 2, "usual_s": 6, "usual_how": "given", "unwatched": [], "minutes": [10] * 8 + [0] * 4 + [10] * 8, "stops": [{"from_s": 480, "to_s": 720, "why": "jam"}]})
    day = own.ask("GET", "/api/v1/day")
    assert day["measured"] and day["line"]["came"] == 160 and day["line"]["parts"][0]["why"] == "jam", str(day)[:400]
    assert [x["do"] for x in day["todo"]][:2] == ["gauge", "reason"] and day["gauges"]["readings"] == 3, str(day["todo"])[:300]
    assert own.ask("PUT", "/api/v1/day/reminder", {"at": "17:00"}) == {"at": "17:00"}
    return f"{day['line']['came']} came, {day['line']['lost']} lost"


for example in ("robots", "computing"):  # simulated robots; heavy work shared between processors

    @step(f"runs the example “{example}”")
    def _(example: str = example) -> str:
        run = state["owner"].ask("POST", f"/api/v1/scenarios/{example}/start")
        until = time.monotonic() + 180
        while run["status"] == "running" and time.monotonic() < until:
            time.sleep(1)
            run = state["owner"].ask("GET", f"/api/v1/scenarios/runs/{run['id']}")
        if run["status"] == "running":
            state["owner"].ask("POST", f"/api/v1/scenarios/runs/{run['id']}/stop")
        assert run["status"] == "succeeded", json.dumps([{"step": x["key"], "said": x.get("said"), "facts": [f for f in x.get("facts") or [] if not f["met"]]} for x in run["steps"] if x["status"] != "happened"], ensure_ascii=False)[:1500]
        return run["status"]


@step("lets a phone in by a code, over an encrypted door")
def _() -> str:
    here = state["owner"].ask("PUT", "/api/v1/computer", {"share": True})
    assert here["share"] and not here["trouble"] and len(here["print"]) == 32, str(here)  # the print of its key, for the app on a phone
    phone = state["phone"] = Visitor(f"https://127.0.0.1:{told()['secure_port']}", trust=HOME / "door.crt")
    code = state["owner"].ask("POST", "/api/v1/auth/invitations", {"name": "جوال التعبئة"})["code"]
    assert phone.ask("POST", "/api/v1/auth/join", {"code": code})["role"] == "technician"
    phone.ask("POST", "/api/v1/computer/stop", expect=403)
    return f"{here['network']}"


@step("somebody who works there asks from a phone, and comes in when the manager says so")
def _() -> str:
    own, phone = state["owner"], Visitor(f"https://127.0.0.1:{told()['secure_port']}", trust=HOME / "door.crt")
    secret = {"secret": phone.ask("POST", "/api/v1/auth/ask", {"email": "fahad@factory.sa", "name": "فهد", "job": "technician", "password": "long-enough-2"})["secret"]}
    assert phone.ask("POST", "/api/v1/auth/asked", secret) == {"waiting": True, "user": None}
    phone.ask("GET", "/api/v1/plants", expect=401)
    phone.ask("POST", "/api/v1/auth/sign-in", {"email": "fahad@factory.sa", "password": "long-enough-2"}, expect=401)
    asks = own.ask("GET", "/api/v1/users/asking")
    assert [(a["name"], a["job"]) for a in asks] == [("فهد", "technician")], str(asks)
    own.ask("POST", f"/api/v1/users/asking/{asks[0]['id']}", {"role": "technician"})
    assert phone.ask("POST", "/api/v1/auth/asked", secret)["user"]["role"] == "technician"
    assert phone.ask("GET", "/api/v1/plants")
    phone.ask("GET", "/api/v1/users/asking", expect=403)
    return "one question, one answer"


@step("lets a television in by the number it shows, and it may only look")
def _() -> str:
    tv = Visitor(f"https://127.0.0.1:{told()['secure_port']}", trust=HOME / "door.crt")
    waits = tv.ask("POST", "/api/v1/auth/screens")
    assert tv.ask("POST", "/api/v1/auth/screens/ready", {"secret": waits["secret"]}) == {"ready": False}
    state["owner"].ask("POST", "/api/v1/auth/screens/let-in", {"number": waits["number"], "name": "شاشة الصالة"})
    assert tv.ask("POST", "/api/v1/auth/screens/ready", {"secret": waits["secret"]}) == {"ready": True}
    assert tv.ask("GET", "/api/v1/wall")["gauges"]
    tv.ask("POST", "/api/v1/gauges", {"name": "x1", "unit": ""}, expect=403)
    return "six digits"


@step("a sticker opens its machine for any phone, without an account or a warning, and nothing else")
def _() -> str:
    own = state["owner"]
    machine = own.ask("POST", "/api/v1/upkeep/machines", {"name": "مكينة التغليف", "place": "التغليف", "line": True})
    ways = own.ask("GET", "/api/v1/computer")["stickers"]
    anyone, key = Visitor(f"http://127.0.0.1:{told()['sticker_port']}"), machine["key"]
    assert b'id="root"' in anyone.ask("GET", f"/m/{key}") and anyone.ask("GET", f"/api/v1/sticker/{key}")["name"] == "مكينة التغليف"
    job = anyone.ask("POST", f"/api/v1/sticker/{key}", {"why": "jam", "stands": True, "by": "Rahim"})
    anyone.ask("GET", "/api/v1/upkeep", expect=404)
    anyone.ask("POST", "/api/v1/auth/sign-in", {k: ME[k] for k in ("email", "password")}, expect=404)
    assert own.ask("GET", "/api/v1/upkeep")["open"][0]["stands"] and own.ask("GET", "/api/v1/day")["todo"][0]["do"] == "machine"
    own.ask("POST", f"/api/v1/upkeep/jobs/{job['id']}/take", {})
    own.ask("POST", f"/api/v1/upkeep/jobs/{job['id']}/done", {"how": "tight", "text": "وسّعنا الدليل نصف لفة"})
    assert anyone.ask("GET", f"/api/v1/sticker/{key}/{job['id']}")["done_at"]
    anyone.ask("POST", f"/api/v1/sticker/{key}", {"why": "jam"})
    assert own.ask("GET", "/api/v1/upkeep")["open"][0]["helps"]["text"] == "وسّعنا الدليل نصف لفة"
    return ", ".join(ways) or "no network here"


@step("a mended machine takes its part from the shelf, and says when to order")
def _() -> str:
    own = state["owner"]
    machine, key = next((m, k) for m, k in own.ask("GET", "/api/v1/upkeep/keys").items())
    belt = own.ask("POST", "/api/v1/spares", {"name": "سير 1120", "count": 2, "least": 1, "machines": [machine], "supplier": "محل السيور"})["id"]  # a spare part
    job = own.ask("POST", f"/api/v1/sticker/{key}", {"why": "noise"})["id"]
    done_ = own.ask("POST", f"/api/v1/upkeep/jobs/{job}/done", {"how": "part", "text": "", "spare": belt})
    assert done_["left"] == 1 and own.ask("GET", "/api/v1/spares")["order"] == 1
    own.ask("PUT", f"/api/v1/spares/{belt}/order", {"count": 3})
    own.ask("POST", f"/api/v1/spares/{belt}/moves", {"why": "came", "count": 3})
    part = own.ask("GET", "/api/v1/spares")["parts"][0]
    assert (part["count"], part["state"], part["ordered"]) == (4, "ok", None)
    return f"{part['count']} on the shelf"


@step("a list out of Excel is understood, taken over once, and brought up to date by a newer file")
def lists() -> str:
    own = state["owner"]
    table = "جرد المستودع\n\nرقم القطعة\tاسم القطعة\tالكمية المتوفرة\tحد الطلب\tجوال المورد\nBR-6204\tرمان بلي\t{}\t4\t512345678\nVB-1120\tسير مروحة\t٣\t2\t\nالإجمالي\t\t15\t\t\n"
    seen = own.ask("POST", "/api/v1/lists/read", {"text": table.format(12)})
    assert seen["kind"] == "spares" and [r["is"] for r in seen["rows"]] == ["new", "new"] and seen["rows"][0]["values"]["phone"] == "0512345678", str(seen)[:600]
    first = own.ask("POST", "/api/v1/lists/take", {"text": table.format(12), "kind": "spares"})
    later = own.ask("POST", "/api/v1/lists/take", {"text": table.format(9), "kind": "spares", "renew": True})
    part = next(p for p in own.ask("GET", "/api/v1/spares")["parts"] if p["name"] == "رمان بلي BR-6204")
    assert (first["added"], later["added"], later["renewed"], later["left"], part["count"]) == (2, 0, 1, 1, 9), f"{first} {later} {part}"[:600]
    book = own.ask("GET", "/api/v1/lists/spares.xlsx?lang=ar")
    back = own.ask("POST", "/api/v1/lists/read", {"data": base64.b64encode(book).decode()})
    assert book[:2] == b"PK" and {r["is"] for r in back["rows"]} == {"there"}, str(back)[:400]
    return f"{len(back['rows'])} parts, {len(book) // 1000} kB as a file"


@step("a job that a phone was taught comes back as it was, its pieces are counted once for each day, and it can be deleted")
def _() -> str:
    own, day, picture = state["owner"], time.strftime("%Y-%m-%d", time.gmtime()), "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8 a small picture \xff\xd9").decode()
    steps = [{"name": n, "picture": picture, "box": {"x": 0.1, "y": 0.2, "w": 0.3, "h": 0.4}, "faint": False} for n in ("الكرتون", "القارورة", "الورقة")]
    job = own.ask("POST", "/api/v1/bench", {"name": "علبة هدية", "plant_id": None, "steps": steps, "packed": '{"v":1,"w":240,"h":180,"strict":true,"steps":[]}'})["id"]
    for _ in range(2):  # the second time the answer was lost on the way
        own.ask("POST", f"/api/v1/bench/{job}/count", {"turn": "trial-of-the-installer", "day": day, "done": 12, "caught": 1, "gone": 0, "asked": 2})
    back = own.ask("GET", f"/api/v1/bench/{job}")
    assert back["steps"] == steps and [(d["done"], d["caught"], d["asked"]) for d in back["days"]] == [(12, 1, 2)], str(back["days"])
    own.ask("DELETE", f"/api/v1/bench/{job}")
    assert own.ask("GET", "/api/v1/bench") == []
    return "12 pieces, 1 put right after the call"


@step("a machine's steps are read from its sticker in the worker's language, and it is written down who learnt them")
def _() -> str:
    own, anyone = state["owner"], Visitor(f"http://127.0.0.1:{told()['sticker_port']}")
    machine, key = next((m, k) for m, k in own.ask("GET", "/api/v1/upkeep/keys").items())
    own.ask("PUT", f"/api/v1/upkeep/machines/{machine}/guides/start", {"steps": [{"text": "أغلق الباب", "say": {"ur": "دروازہ بند کریں"}, "photo": "data:image/jpeg;base64," + PICTURE}, {"text": "اضغط الزر الأخضر", "sign": "s_button"}]})
    guide = anyone.ask("GET", f"/api/v1/sticker/{key}")["guides"][0]["id"]
    seen = anyone.ask("GET", f"/api/v1/sticker/{key}/guides/{guide}")["steps"]
    assert seen[0]["say"]["ur"] == "دروازہ بند کریں" and anyone.ask("GET", f"/api/v1/sticker/{key}/pictures/{seen[0]['picture']}")["photo"].startswith("data:image/jpeg")
    anyone.ask("POST", f"/api/v1/sticker/{key}/guides/{guide}", {"name": "Rahim", "lang": "ur"})
    learnt = own.ask("GET", f"/api/v1/upkeep/machines/{machine}/guides")[0]["learnt"]
    assert [(x["name"], x["lang"], x["old"]) for x in learnt] == [("Rahim", "ur", False)], str(learnt)
    return f"{len(seen)} steps, learnt by {learnt[0]['name']}"


@step("a phone in a pocket is told at once that a machine stands still, and falls silent when somebody goes there")
def _() -> str:
    own, phone, heard = state["owner"], state["phone"], []
    key = next(iter(own.ask("GET", "/api/v1/upkeep/keys").values()))
    for j in own.ask("GET", "/api/v1/upkeep")["open"]:
        own.ask("POST", f"/api/v1/upkeep/jobs/{j['id']}/done", {"how": "nothing", "text": ""})
    assert phone.ask("GET", "/api/v1/upkeep/ring") == {"mark": "", "jobs": []}
    waits = threading.Thread(target=lambda: heard.append((phone.ask("GET", "/api/v1/upkeep/ring?wait=40"), time.monotonic())))
    waits.start()
    time.sleep(1.5)
    began = time.monotonic()
    job = own.ask("POST", f"/api/v1/sticker/{key}", {"why": "heat", "stands": True})["id"]
    waits.join(20)
    assert heard and heard[0][0]["jobs"][0]["id"] == job, str(heard)[:300]
    own.ask("POST", f"/api/v1/upkeep/jobs/{job}/take", {})
    assert phone.ask("GET", "/api/v1/upkeep/ring")["jobs"] == []
    own.ask("POST", f"/api/v1/upkeep/jobs/{job}/done", {"how": "nothing", "text": ""})
    return f"after {heard[0][1] - began:.2f} s"


@step("a sensor reports through the same door, says by itself that its machine stands still, and that it runs again")
def _() -> str:
    own, device = state["owner"], Visitor(f"http://127.0.0.1:{told()['sticker_port']}")
    machine = own.ask("POST", "/api/v1/upkeep/machines", {"name": "المضخة", "place": "الغلاية"})["id"]
    sensor = own.ask("POST", "/api/v1/inlets", {"name": "تيار المحرك", "tells": "power", "unit": "A", "way": "web", "machine_id": machine})
    device.ask("GET", f"/in/{sensor['key']}?v=4.8")
    own.ask("PATCH", f"/api/v1/inlets/{sensor['id']}", {"watch": {"when": "low", "limit": 2.4, "hold_s": 1, "means": "stopped"}})
    device.ask("GET", "/in/not-an-address?v=1", expect=404)
    stands, began = lambda: [j for j in own.ask("GET", "/api/v1/upkeep")["open"] if j["machine"]["id"] == machine], time.monotonic()
    while not stands() and time.monotonic() - began < 25:
        device.ask("GET", f"/in/{sensor['key']}?v=0.1")
        time.sleep(0.5)
    took = time.monotonic() - began
    assert stands() and stands()[0]["why"] == "stopped", str(own.ask("GET", "/api/v1/inlets"))[:300]
    while stands() and time.monotonic() - began < 60:
        device.ask("GET", f"/in/{sensor['key']}?v=4.7")
        time.sleep(0.5)
    assert not stands()
    return f"reported after {took:.1f} s"


@step("a sensor remembers what it said, and gives its record on paper")
def _() -> str:
    own = state["owner"]
    sensor = next(x for x in own.ask("GET", "/api/v1/inlets") if x["name"] == "تيار المحرك")["id"]
    past = own.ask("GET", f"/api/v1/inlets/{sensor}/past?days=1")
    assert past["points"] and past["whole"]["low"] == 0.1 and past["whole"]["high"] == 4.8 and past["whole"]["out_s"] >= 1, str(past)[:400]
    paper = own.ask("GET", f"/api/v1/inlets/{sensor}/record.pdf?days=31&lang=ar")
    assert paper[:5] == b"%PDF-"
    return f"{past['whole']['seconds']} s, {len(paper) // 1000} kB"


@step("another system is told that a machine stopped, misses nothing while it is away, and a lamp burns as long as it stands")
def _() -> str:
    own, took, lamp, away = state["owner"], [], [], [False]

    class There(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            if not away[0]:
                took.append((body, self.headers.get("authorization"), time.monotonic()))
            self.send_response(503 if away[0] else 204)
            self.end_headers()

        def do_GET(self) -> None:
            lamp.append(self.path.endswith("true"))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_: Any) -> None: ...

    def until(true: Any, seconds: float) -> None:
        end = time.monotonic() + seconds
        while not true():
            assert time.monotonic() < end, str({"took": took, "lamp": lamp, "seen": own.ask("GET", "/api/v1/outlets")})[:500]
            time.sleep(0.05)

    there = http.server.ThreadingHTTPServer(("127.0.0.1", 0), There)
    threading.Thread(target=there.serve_forever, daemon=True).start()
    at = f"http://127.0.0.1:{there.server_port}"
    machine = own.ask("POST", "/api/v1/upkeep/machines", {"name": "الفرن", "place": "الخبز"})["id"]
    key = own.ask("GET", "/api/v1/upkeep/keys")[machine]
    system = own.ask("POST", "/api/v1/outlets", {"name": "ERP", "kind": "system", "address": f"{at}/in", "token": "Bearer trial", "machine_id": machine, "lang": "ar"})["id"]
    light = own.ask("POST", "/api/v1/outlets", {"name": "لمبة", "kind": "lamp", "address": f"{at}/lamp?on=true", "off_address": f"{at}/lamp?on=false", "machine_id": machine})["id"]
    assert own.ask("POST", f"/api/v1/outlets/{system}/test")["ok"] and took.pop()[0]["test"]
    until(lambda: lamp == [False], 10)
    began = time.monotonic()
    job = own.ask("POST", f"/api/v1/sticker/{key}", {"why": "jam", "stands": True, "by": "سالم"})["id"]
    until(lambda: took and lamp[-1], 10)
    first, sign, when = took[0]
    assert first["event"] == "machine.stopped" and first["report"]["id"] == job and first["machine"]["name"] == "الفرن" and sign == "Bearer trial", str(first)[:400]
    away[0] = True
    own.ask("POST", f"/api/v1/upkeep/jobs/{job}/done", {"how": "freed", "text": ""})
    until(lambda: not lamp[-1] and own.ask("GET", "/api/v1/outlets")["systems"][0]["waiting"] == 1, 10)
    away[0] = False
    until(lambda: len(took) == 2, 45)
    assert took[1][0]["event"] == "machine.running"
    for x in (system, light):
        own.ask("DELETE", f"/api/v1/outlets/{x}")
    there.shutdown()
    return f"told after {when - began:.2f} s"


@step("a shift counts itself with no page open, asks at the machine's sticker why the line stopped, finishes an order at its last unit, takes its bottles off the store, and tells the group")
def _() -> str:
    own, device, took = state["owner"], Visitor(f"http://127.0.0.1:{told()['sticker_port']}"), []

    class Group(http.server.BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            took.append(json.loads(self.rfile.read(int(self.headers["content-length"]))))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *_: Any) -> None: ...

    group = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Group)
    threading.Thread(target=group.serve_forever, daemon=True).start()
    outlet = own.ask("POST", "/api/v1/outlets", {"name": "المجموعة", "kind": "chat", "address": f"http://127.0.0.1:{group.server_port}/hook", "news": ["shift", "orders"], "lang": "ar"})["id"]
    machine = own.ask("POST", "/api/v1/upkeep/machines", {"name": "آخر الخط", "place": "التعبئة"})["id"]
    key = own.ask("GET", "/api/v1/upkeep/keys")[machine]
    eye = own.ask("POST", "/api/v1/inlets", {"name": "عين الخط", "tells": "count", "way": "board", "machine_id": machine})
    now = time.gmtime(time.time() - 600)
    begins, ends = f"{now.tm_hour:02}:{now.tm_min:02}", f"{(now.tm_hour + 6) % 24:02}:{now.tm_min:02}"
    spec = {"plant_id": state["mine"], "station": "التعبئة", "days": list(range(7)), "hours": [{"begins": begins, "ends": ends}], "offset_min": 0}
    own.ask("PUT", f"/api/v1/shifts/auto/{eye['id']}", spec)
    time.sleep(2)
    order = own.ask("POST", "/api/v1/promises", {"count": 25, "due": (datetime.date.today() + datetime.timedelta(days=2)).isoformat(), "name": "مدرسة النور", "plant_id": state["mine"], "station": "التعبئة"})["id"]

    bottles = own.ask("POST", "/api/v1/materials", {"name": "عبوات 330 مل", "unit": "عبوة", "each": 24, "count": 1000, "days": 4, "plant_id": state["mine"], "station": "التعبئة"})["id"]

    def pieces(n: int) -> None:
        for _ in range(n):
            device.ask("GET", f"/in/{eye['key']}?pulse=1")
            time.sleep(0.4)

    pieces(20)
    began = time.monotonic()
    while not (asks := device.ask("GET", f"/api/v1/sticker/{key}")["asks"]):
        assert time.monotonic() - began < 60, str(own.ask("GET", "/api/v1/shifts/auto"))[:400]
        device.ask("GET", f"/in/{eye['key']}?pulse=0")
        time.sleep(1)
    asked = time.monotonic() - began
    device.ask("POST", f"/api/v1/sticker/{key}/reason", {"watch_id": asks[0]["watch_id"], "from_s": asks[0]["from_s"], "why": "material", "by": "رحيم"})
    pieces(10)
    own.ask("PUT", f"/api/v1/shifts/auto/{eye['id']}", spec | {"active": False})
    while not all(any(w in t["text"] for t in took) for w in ("انتهت الوردية", "خلص طلب «مدرسة النور»")):
        assert time.monotonic() - began < 120, str(took)[:600]
        time.sleep(0.1)
    w = own.ask("GET", f"/api/v1/shifts/{asks[0]['watch_id']}")
    assert w["status"] == "ended" and w["pieces"] in (29, 30) and [(s["why"], s["by"]) for s in w["stops"]] == [("material", "رحيم")], str(w)[:500]
    over = [r for r in own.ask("GET", "/api/v1/promises")["done"] if r["id"] == order]
    assert len(over) == 1 and over[0]["made"] == 25, str(over)
    left = next(m["left"] for p in own.ask("GET", "/api/v1/materials")["places"] for m in p["materials"] if m["id"] == bottles)
    assert left == 1000 - 24 * w["pieces"], f"{left} bottles are left after {w['pieces']} cartons"
    found = own.ask("POST", f"/api/v1/materials/{bottles}/moves", {"why": "counted", "amount": left - 6})
    assert found["lost"] == 6 and found["units"] == w["pieces"], str(found)
    own.ask("DELETE", f"/api/v1/outlets/{outlet}")
    own.ask("DELETE", f"/api/v1/inlets/{eye['id']}")
    group.shutdown()
    return f"asked after {asked:.0f} s without a piece; the order was done at its unit 25; {left:.0f} of 1,000 bottles are left"


@step("a trial of two weeks compares the days before one change with the days after it, and puts the answer on paper")
def _() -> str:
    own, today = state["owner"], datetime.date.today()
    trial = own.ask("POST", "/api/v1/trials", {"plant_id": state["mine"], "way": "hand", "aim": 4, "offset_min": 0})["id"]
    day = lambda n, good: own.ask("PUT", f"/api/v1/trials/{trial}/days/{today - datetime.timedelta(days=n)}", {"good": good, "bad": 40, "hours": 8})
    for n, good in zip((9, 8, 7, 6), (4610, 4385, 4790, 4520), strict=True):
        day(n, good)
    own.ask("PUT", f"/api/v1/trials/{trial}/change", {"title": "الكراتين عند الخط قبل الوردية", "on": str(today - datetime.timedelta(days=5))})
    for n, good in zip((5, 4, 3, 2), (4985, 5120, 4890, 5235), strict=True):
        day(n, good)
    said = own.ask("GET", f"/api/v1/trials/{trial}")
    assert said["trial"]["phase"] == "result" and said["proof"]["result"]["verdict"] == "worked", str(said)[:600]
    paper = own.ask("GET", f"/api/v1/plants/{state['mine']}/steps/{trial}/case.pdf?lang=ar")
    assert paper[:5] == b"%PDF-" and len(paper) > 15_000, f"{len(paper)} bytes"
    own.ask("POST", f"/api/v1/trials/{trial}/end", {})
    assert own.ask("GET", f"/api/v1/trials/{trial}")["trial"]["phase"] == "done"
    return f"{round(said['proof']['result']['difference'][1])} more a day; {len(paper) // 1000} kB of paper"


@step("the Neural Fabric learns from a real well's recording that comes along, and notices when its valve closed")
def _() -> str:
    r = state["owner"].ask("GET", "/api/v1/fabric/recordings/well-valve")
    assert r["truth"][0] < r["noticed"] <= r["truth"][0] + 12, str({k: r[k] for k in ("truth", "noticed", "first")})
    return f"{(r['noticed'] - r['truth'][0]) * r['step_s']} s after it"


@step("a demonstration counts only what really happened, and gives its papers")
def _() -> str:
    own = state["owner"]
    shown = own.ask("POST", "/api/v1/visits", {"name": "مصنع التجربة"})
    steps = shown["steps"]
    trial = own.ask("GET", "/api/v1/visits/trial.pdf?lang=ar")
    assert trial[:5] == b"%PDF-" and any(not x.get("at") for x in steps), str(steps)[:300]
    own.ask("POST", f"/api/v1/visits/{shown['id']}/end", {"note": ""})
    report = own.ask("GET", f"/api/v1/visits/{shown['id']}/report.pdf?lang=ar")
    assert report[:5] == b"%PDF-"
    return f"{len(steps)} steps"


@step("the inspector's file holds what was done, and a paper with its pages")
def _() -> str:
    own, page = state["owner"], "data:image/jpeg;base64,%s"
    machine = own.ask("GET", "/api/v1/upkeep")["machines"][0]["id"]
    care = own.ask("POST", f"/api/v1/upkeep/machines/{machine}/care", {"what": "غسيل وتعقيم", "every_days": 1, "kind": "clean"})
    own.ask("POST", f"/api/v1/upkeep/care/{care['id']}/done", {"text": ""})
    own.ask("POST", "/api/v1/ready/documents", {"item": "health", "title": "عامل 1", "until": "2099-01-01", "pages": [page % PICTURE]})
    found = own.ask("GET", "/api/v1/ready")
    assert {i["key"] for i in found["items"] if i["state"] == "ready"} >= {"cleaning", "health", "corrective"}, found["ready"]
    paper = own.ask("GET", "/api/v1/ready/file.pdf?lang=ar&days=30")
    assert paper[:5] == b"%PDF-" and len(paper) > 20_000
    return f"{found['ready']} of {found['of']}, {len(paper) // 1024} KB"


@step("knows whether it begins with the computer")
def _() -> str:
    return f"{state['owner'].ask('GET', '/api/v1/computer')['autostart']}"


@step("stops when told")
def _() -> None:
    assert program("stop").returncode == 0
    try:
        Visitor(state["address"]).ask("GET", "/api/health")
    except (OSError, AssertionError):
        return
    raise AssertionError("It still answers.")


@step("finds everything again after a new start")
def _() -> None:
    program("start", "--no-browser")
    owner = Visitor(ready())
    owner.ask("POST", "/api/v1/auth/sign-in", {k: ME[k] for k in ("email", "password")})
    assert state["plant"] in [p["id"] for p in owner.ask("GET", "/api/v1/plants")] and owner.ask("GET", "/api/v1/computer")["share"]
    assert owner.ask("GET", "/api/v1/auth/state")["factory"] == "مصنع الواحة" and [r["name"] for r in owner.ask("GET", "/api/v1/promises")["done"]] == ["مدرسة النور"]


REPORT.write_text(json.dumps({"system": sys.platform, "steps": done}, ensure_ascii=False, indent=1), "utf-8")
sys.exit(0 if all(d["ok"] for d in done) else 1)
