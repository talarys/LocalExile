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
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
import compare  # noqa: E402

BUILDS = ["aetherion", "artemis", "flash"]
PROBE_SRC = Path(os.environ.get("PARITY_PROBE_DIR", ""))  # folder with parity-probe.dll and mod.json
POB_EXE = HERE / "PobHeadless" / "bin" / "Release" / "net10.0" / "PobHeadless.exe"


class StageError(RuntimeError):
    pass


def run(args, **kw):
    print("  $ " + " ".join(map(str, args)), flush=True)
    return subprocess.run(args, check=True, **kw)


def pob_stage(name, pob_dir, pob_out):
    out = pob_out / f"{name}.json"
    run([str(POB_EXE), "--pob", str(pob_dir), "--build", str(HERE / "builds" / f"{name}.xml"),
         "--out", str(out)])
    return json.loads(out.read_text(encoding="utf-8"))["phase1"]


def preflight():
    """The live stage needs the clone's own game client and login keys (see the report)."""
    missing = [p for p in ["Client/Game.patched.exe", "data/login-keys.json", "data/instance-secret.bin"]
               if not (REPO / p).exists()]
    if missing:
        raise StageError("live stage needs " + ", ".join(missing) + " in this checkout "
                         "(the client and keys are per checkout; see Agents/GettingStarted.md)")


class Server:
    """A LocalExile stack on its own ports, started with live.ps1 and stopped by pid at the end."""

    def __init__(self, port_base, db_dir):
        self.port_base = port_base
        self.db_dir = db_dir

    def start(self):
        preflight()
        probe = REPO / "Mods" / "Binaries" / "parity-probe"
        probe.mkdir(parents=True, exist_ok=True)
        for f in PROBE_SRC.iterdir():
            shutil.copy2(f, probe / f.name)
        env = dict(os.environ, Game_CHARACTERS_DB=str(self.db_dir / "characters.db"),
                   Game_AUTH_DB=str(self.db_dir / "auth.db"), Game_CLIENT_DB=str(self.db_dir / "client.db"))
        run(["pwsh", "-NoProfile", "-File", str(REPO / "scripts/dev/live.ps1"), "-PortBase",
             str(self.port_base), "-NoClient"], env=env)

    def control(self, *args):
        return run(["pwsh", "-NoProfile", "-File", str(REPO / "scripts/dev/control.ps1"), *args,
                    "-Session", "parity"], capture_output=True, text=True).stdout

    def stop(self):
        run(["pwsh", "-NoProfile", "-File", str(REPO / "scripts/dev/live.ps1"), "-PortBase",
             str(self.port_base), "-Stop"], check=False)


def server_stage(name, server):
    """Logs one character in with a session client, dumps the probe, logs out."""
    server.control("game:open")
    server.control("login:offline", "-PasswordStdin")
    server.control(f"character:play:{name}")
    deadline = time.time() + 180
    while "town" not in server.control("game:status").lower():
        if time.time() > deadline:
            raise StageError(f"{name} did not reach town")
        time.sleep(5)
    server.control("command", f"/parity dump parity/{name}.json")
    dump = REPO / "Mods" / "Binaries" / "parity-probe" / "parity" / f"{name}.json"
    if not dump.exists():
        raise StageError(f"no probe dump at {dump}")
    server.control("logout")
    return json.loads(dump.read_text(encoding="utf-8"))


def write_report(results, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"# Parity report {out_dir.name}", ""]
    summary = []
    for name, (rows, error) in results.items():
        lines += [f"## {name}", ""]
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
    ap.add_argument("--db-dir", default=str(REPO.parent / "db-copy"), help="copied save databases (test copy only)")
    ap.add_argument("--port-base", type=int, default=21000)
    args = ap.parse_args()
    builds = args.build or BUILDS
    pob_out = Path(args.pob_out)
    pob_out.mkdir(parents=True, exist_ok=True)
    today = datetime.date.today().isoformat()
    results = {}
    server = Server(args.port_base, Path(args.db_dir))
    started = False
    try:
        for name in builds:
            print(f"== {name}", flush=True)
            try:
                pob = pob_stage(name, Path(args.pob), pob_out)
                if not started:
                    server.start()
                    started = True
                dump = server_stage(name, server)
                mapping = json.loads((HERE / "mapping.json").read_text(encoding="utf-8"))
                results[name] = (compare.compare_build(pob, dump, mapping), None)
            except (StageError, subprocess.CalledProcessError) as e:
                results[name] = ([], str(e))
    finally:
        if started and not args.keep_server:
            server.stop()
    summary = write_report(results, HERE / "reports" / today)
    print((HERE / "reports" / today / "report.md").read_text(encoding="utf-8"))
    bad = any(isinstance(s, str) or s["mismatch"] for _, s in summary)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
