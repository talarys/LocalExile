"""Parity run: Path of Building numbers vs LocalExile's character sheet, per build.

python tests/parity/run.py [--build NAME] [--keep-server] [--pob EVRYBUILD_DIR] [--port-base 21000]

Stages per build: PobHeadless -> pob json (tests/parity/pob-out or --pob-out); a LocalExile server on its own
ports with a copied database and the parity-probe mod; a headless session client logs in, plays the character,
and `/parity dump` writes the probe's stats; compare.py maps them; the report goes to reports/<date>/report.md.
Exit code 1 when anything mismatches (or a stage fails).
"""
import argparse
import datetime
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
import compare  # noqa: E402

BUILDS = ["bare-marauder-1", "bare-ranger-1", "bare-witch-1", "bare-duelist-1", "bare-templar-1",
          "bare-shadow-1", "bare-scion-1", "bare-marauder-90", "item-body-armour", "item-ring"]
PROBE_SRC = Path(os.environ.get("PARITY_PROBE_DIR", ""))  # folder with parity-probe.dll and mod.json
POB_EXE = HERE / "PobHeadless" / "bin" / "Release" / "net10.0" / "PobHeadless.exe"
ACCOUNT = "parity"
LEAGUE = "Standard"


def character_name(build):
    """Character name for a build: "P" + CamelCase of the build name, 3-23 characters (bare-marauder-1 -> PBareMarauder1)."""
    name = "P" + "".join(part.capitalize() for part in build.split("-"))
    if not 3 <= len(name) <= 23:
        raise StageError(f"character name {name} for {build} is not 3-23 characters")
    return name


class StageError(RuntimeError):
    pass


def run(args, **kw):
    if "game:status" not in args:
        print("  $ " + " ".join(map(str, args)), flush=True)
    kw.setdefault("check", True)
    return subprocess.run(args, **kw)


def pob_stage(name, pob_dir, pob_out):
    out = pob_out / f"{name}.json"
    run([str(POB_EXE), "--pob", str(pob_dir), "--build", str(HERE / "builds" / f"{name}.xml"),
         "--out", str(out)])
    return json.loads(out.read_text(encoding="utf-8"))["phase1"]


def export_stage(name, pob_dir, data_dir, db):
    """Creates the build's character in the test database: evryBuild's exporter, preview then export.

    Returns the findings for the report (omitted items and gems, warnings)."""
    exporter = pob_dir / "LocalExile" / "evryBuild.Export.exe"
    code = (HERE / "builds" / f"{name}.xml").read_text(encoding="utf-8")
    request = {"operation": "preview", "database": str(db), "dataFolder": str(data_dir), "account": ACCOUNT,
               "name": character_name(name), "league": LEAGUE, "code": code}

    def call(payload):
        out = run([str(exporter)], input=json.dumps(payload), capture_output=True, text=True, check=False)
        try:
            reply = json.loads(out.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise StageError(f"exporter gave no JSON for {name}: {out.stdout[:200]} {out.stderr[:200]}")
        if not reply.get("ok"):
            raise StageError(f"exporter refused {name}: {reply.get('error')}")
        return reply

    preview = call(request)
    created = call({**request, "operation": "export", "previewKey": preview["previewKey"]})
    return {"items": created.get("items"), "gems": created.get("gems"),
            "skippedItems": created.get("skippedItems"), "skippedGems": created.get("skippedGems"),
            "warnings": created.get("warnings", [])}


def export_builds(builds, pob_dir, server):
    """Stops this checkout's servers, restores the base database and exports every build into it."""
    server.stop()
    data = REPO / "data"
    base = data / "characters.base.db"
    if not base.exists():  # the current database (with the test account) is the base
        snapshot(data / "characters.db", base)
    snapshot(base, data / "characters.db")
    findings = {}
    for name in builds:
        print(f"== export {name}", flush=True)
        try:
            findings[name] = (export_stage(name, pob_dir, data, data / "characters.db"), None)
        except (StageError, subprocess.CalledProcessError) as e:
            findings[name] = (None, str(e))
    return findings


def snapshot(src, dst):
    """A copy of a SQLite database with its WAL included (SQLite's backup, not a file copy)."""
    with sqlite3.connect(f"file:{src}?mode=ro", uri=True) as source, sqlite3.connect(dst) as target:
        source.backup(target)


def preflight():
    """The live stage runs in a prepared test checkout (README.md, "Setup")."""
    missing = [p for p in ["Client/Game.patched.exe", "data/login-keys.json", "data/instance-secret.bin",
                           "data/characters.db", "data/parity-test-password.txt"]
               if not (REPO / p).exists()]
    if missing:
        raise StageError("live stage needs " + ", ".join(missing) + " in this checkout "
                         "(the client and keys are per checkout; see Agents/GettingStarted.md)")


class Server:
    """A LocalExile stack on its own ports, started with live.ps1 and stopped by pid at the end."""

    def __init__(self, port_base):
        self.port_base = port_base

    def start(self):
        preflight()
        probe = REPO / "Mods" / "Binaries" / "parity-probe"
        if os.environ.get("PARITY_PROBE_DIR"):  # a fresh build of the probe to install
            probe.mkdir(parents=True, exist_ok=True)
            for f in PROBE_SRC.iterdir():
                shutil.copy2(f, probe / f.name)
        if not (probe / "parity-probe.dll").exists():
            raise StageError(f"the parity-probe mod is not installed in {probe} (set PARITY_PROBE_DIR)")
        state = REPO / "Mods" / "Binaries" / "mod-state.txt"
        if "parity-probe on" not in (state.read_text(encoding="utf-8") if state.exists() else ""):
            with state.open("a", encoding="utf-8") as f:
                f.write("parity-probe on\n")
        run([*self.live, "-PortBase", str(self.port_base), "-NoClient", "-NoExtract"])
        self.open_client()

    live = ["pwsh", "-NoProfile", "-File", str(REPO / "scripts/dev/live.ps1")]

    def open_client(self, fresh=False):
        if fresh:  # a client that dropped can leave its launcher behind: stop this session's client first
            run([*self.live, "-Stop", "-ClientOnly", "-Session", "parity"], check=False)
        last = ""
        for attempt in range(3):  # right after the client exits its old record can still refuse a new start
            done = run([*self.live, "-ClientOnly", "-Session", "parity", "-Nullifier"], check=False,
                       capture_output=True, text=True)
            if done.returncode == 0:
                return
            last = (done.stdout + done.stderr).strip()[-400:]
            time.sleep(10)
        raise StageError(f"the headless client did not start: {last}")

    def control(self, *args, stdin=None):
        out = run(["pwsh", "-NoProfile", "-File", str(REPO / "scripts/dev/control.ps1"), *args,
                   "-Session", "parity"], capture_output=True, text=True, input=stdin, check=False).stdout
        return json.loads(out.strip().splitlines()[-1]) if out.strip() else {"ok": False, "error": "no reply"}

    def status(self):
        return self.control("game:status").get("result") or {}

    def wait(self, what, ok, seconds=180):
        deadline = time.time() + seconds
        while not ok(self.status()):
            if time.time() > deadline:
                raise StageError(f"timed out waiting for {what}")
            time.sleep(3)

    def stop(self):
        run(["pwsh", "-NoProfile", "-File", str(REPO / "scripts/dev/live.ps1"), "-PortBase",
             str(self.port_base), "-Stop"], check=False)


def server_stage(name, server):
    """Logs one character in with a session client, dumps the probe, logs out."""
    character = character_name(name)
    dump = REPO / "Mods" / "Binaries" / "parity-probe" / "parity" / f"{name}.json"
    dump.unlink(missing_ok=True)
    if not server.status().get("running"):  # the headless client sometimes exits after a logout
        server.open_client()
    server.wait("the login screen", lambda s: s.get("screen") in ("login", "characters"), 120)
    if server.status().get("screen") == "login":
        password = (REPO / "data" / "parity-test-password.txt").read_text(encoding="utf-8").strip()
        server.control("login:parity", "-PasswordStdin", stdin=password)
        server.wait("the character list", lambda s: s.get("screen") == "characters", 60)
    reply = server.control(f"character:play:{character}")
    if not reply.get("ok"):
        raise StageError(f"play {character}: {reply.get('error')}")
    server.wait(f"{character} in an area", lambda s: s.get("character") == character and s.get("area"))
    time.sleep(5)  # the first stat publications after arrival
    reply = server.control("chat", f"/parity dump parity/{name}.json")
    server.control("logout")
    if not dump.exists():
        raise StageError(f"no probe dump at {dump}: {reply}")
    return json.loads(dump.read_text(encoding="utf-8"))


def export_lines(found):
    if found is None:
        return []
    if isinstance(found, str):
        return [f"Export failed: {found}", ""]
    notes = [w for w in found["warnings"] if w.startswith(("Skipped", "Omitted")) or "unknown" in w or "partial" in w]
    lines = [f"Export: {found['items']} items, {found['gems']} gems; omitted {found['skippedItems']} items, "
             f"{found['skippedGems']} gems."]
    lines += [f"- {w}" for w in notes] or ["- no omitted entries"]
    return lines + [""]


def write_report(results, out_dir, exports=None):
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"# Parity report {out_dir.name}", ""]
    summary = []
    exports = exports or {}
    for name, (rows, error) in results.items():
        lines += [f"## {name}", ""]
        export_error = exports.get(name, (None, None))[1]
        found = exports.get(name, (None, None))[0]
        lines += export_lines(export_error if export_error else found)
        if error:
            lines += [f"Stage failed: {error}", ""]
            summary.append((name, "failed"))
            continue
        lines += [compare.render_table(rows), ""]
        counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("match", "mismatch", "missing")}
        summary.append((name, counts))
    lines += ["## Summary", "", "| build | result |", "|---|---|"]
    for name, counts in summary:
        text = counts if isinstance(counts, str) else ", ".join(f"{v} {k}" for k, v in counts.items())
        lines.append(f"| {name} | {text} |")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="append", choices=BUILDS)
    ap.add_argument("--keep-server", action="store_true")
    ap.add_argument("--pob", required=True, help="evryBuild folder (lua51.dll, LocalExile/evryBuild.Export.exe)")
    ap.add_argument("--pob-out", default=str(HERE / "pob-out"))
    ap.add_argument("--port-base", type=int, default=21000)
    args = ap.parse_args()
    builds = args.build or BUILDS
    pob_out = Path(args.pob_out)
    pob_out.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today().isoformat()
    results = {}
    server = Server(args.port_base)
    started = False
    exports = export_builds(builds, Path(args.pob), server)
    try:
        for name in builds:
            print(f"== {name}", flush=True)
            if exports[name][1]:
                results[name] = ([], "export: " + exports[name][1])
                continue
            try:
                pob = pob_stage(name, Path(args.pob), pob_out)
                if not started:
                    server.start()
                    started = True
                try:
                    dump = server_stage(name, server)
                except StageError as first:  # the headless client sometimes drops right after arriving
                    print(f"  retrying {name}: {first}", flush=True)
                    server.open_client(fresh=True)
                    dump = server_stage(name, server)
                mapping = json.loads((HERE / "mapping.json").read_text(encoding="utf-8"))
                results[name] = (compare.compare_build(pob, dump, mapping), None)
            except (StageError, subprocess.CalledProcessError) as e:
                results[name] = ([], str(e))
    finally:
        if started and not args.keep_server:
            server.stop()
    summary = write_report(results, HERE / "reports" / today, exports)
    print((HERE / "reports" / today / "report.md").read_text(encoding="utf-8"))
    bad = any(isinstance(s, str) or s["mismatch"] for _, s in summary)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
