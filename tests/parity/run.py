"""Parity run: Path of Building numbers vs LocalExile's character sheet, per build.

python tests/parity/run.py [--build NAME] [--pob EVRYBUILD_DIR] [--area 1_1_2] [--live] [--keep-server] [--port-base 21000]
python tests/parity/run.py --update-expected --pob EVRYBUILD_DIR [--build NAME]

Offline (default): the builds' characters are exported into the test database (with --pob, evryBuild's exporter, and the
build's enabled aura gems saved as the character's active auras; without it the database is used as it is), then
`character-stats --area` (the Gateway, no client or network) computes each character's final stats in a combat area
(--area, default 1_1_2 The Coast: auras are not restored in towns), which compare.py maps against the saved Path of
Building numbers in expected/<build>.json. A build whose items or gems need more Str/Dex/Int than the character has is
"invalid" and is not compared (the game disables such items). No Path of Building is needed for a normal run.
--live: the same comparison, with the stats from a LocalExile server on its own ports, a copied database and the
parity-probe mod; a headless session client logs in, plays the character, and `/parity dump` writes the probe's stats.
--update-expected: PobHeadless computes each build's numbers from builds/<name>.xml into expected/<name>.json.
The compare writes reports/<date>/report.md. Exit code 1 when anything mismatches (or a stage fails).
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(HERE))
import compare  # noqa: E402
import generate  # noqa: E402

EXPECTED = HERE / "expected"
COMBAT_AREA = "1_1_2"  # The Coast: a WorldAreas id that is not a town (auras are restored outside towns)
# The auras the server keeps as a character's active auras (characters.active_auras holds these effect ids).
AURA_SKILLS = {"Determination", "Grace", "Haste", "Hatred", "Anger", "Wrath", "Clarity", "Vitality", "Precision"}
HAND_BUILDS = ["bare-marauder-1", "bare-ranger-1", "bare-witch-1", "bare-duelist-1", "bare-templar-1",
          "bare-shadow-1", "bare-scion-1", "bare-marauder-90", "item-body-armour", "item-ring",
          "passive-life", "passive-armour-resists", "mastery-life-no-body-life", "mastery-life-body-life",
          "aura-determination", "mastery-reservation", "item-shield-block", "item-boots-speed", "item-body-evasion",
          "attack-plain", "attack-flat-added", "attack-crit", "spell-plain"]
# The template builds (generate.py): templates/<template>.json's variants, named "<template>--<variant>".
BUILDS = HAND_BUILDS + list(generate.variant_builds())
GENERATED = HERE / "pob-out" / "generated"  # where the template builds' files are written (with --pob)
BATCH = 20  # builds exported and run together: an account holds at most 24 characters
PROBE_SRC = Path(os.environ.get("PARITY_PROBE_DIR", ""))  # folder with parity-probe.dll and mod.json
POB_EXE = HERE / "PobHeadless" / "bin" / "Release" / "net10.0" / "PobHeadless.exe"
ACCOUNT = "parity"
LEAGUE = "Standard"


def character_name(build):
    """Character name for a build: "P" + CamelCase of the build name (bare-marauder-1 -> PBareMarauder1). A name over 23
    characters keeps its first 17 and ends in 5 characters of the build name's hash, so it stays the same and unique."""
    name = "P" + "".join(part.capitalize() for part in build.split("-"))
    if len(name) > 23:
        name = name[:17] + "Z" + hashlib.sha1(build.encode()).hexdigest()[:5].upper()
    if len(name) < 3:
        raise StageError(f"character name {name} for {build} is under 3 characters")
    return name


def build_path(name):
    """A build's Path of Building file: builds/<name>.xml, or the generated file of a template build."""
    return GENERATED / f"{name}.xml" if "--" in name else HERE / "builds" / f"{name}.xml"


def generate_builds(builds, pob_dir):
    """Writes the files of the template builds among `builds` (the gem ids come from the evryBuild folder)."""
    wanted = {b for b in builds if "--" in b}
    if wanted:
        generate.write_all(GENERATED, pob_dir, wanted)


class StageError(RuntimeError):
    pass


def run(args, **kw):
    if "game:status" not in args:
        print("  $ " + " ".join(map(str, args)), flush=True)
    kw.setdefault("check", True)
    return subprocess.run(args, **kw)


def pob_stage(name, pob_dir, pob_out):
    """PobHeadless's dump for a build: {"phase1": the compared numbers, "requirements": Str/Dex/Int needed, ...}."""
    out = pob_out / f"{name}.json"
    run([str(POB_EXE), "--pob", str(pob_dir), "--build", str(build_path(name)),
         "--out", str(out)])
    return json.loads(out.read_text(encoding="utf-8"))


def expected_numbers(name):
    """Path of Building's phase 1 numbers for a build, from expected/<name>.json (the "_" keys say where they came from)."""
    path = EXPECTED / f"{name}.json"
    if not path.exists():
        raise StageError(f"no expected numbers for {name}: run with --update-expected --pob EVRYBUILD_DIR")
    return json.loads(path.read_text(encoding="utf-8"))


HIT_TAKEN_HITS = 1000  # standard monster hits per damage type in hit-taken (the same size as the defence section's)
HIT_DEALT_USES = 1000  # uses of the main skill on the plain target in hit-dealt


def update_expected(builds, pob_dir, pob_out):
    """Writes expected/<name>.json from PobHeadless for each build: the phase 1 numbers and where they came from."""
    EXPECTED.mkdir(parents=True, exist_ok=True)
    for name in builds:
        print(f"== expected {name}", flush=True)
        dump = pob_stage(name, pob_dir, pob_out)
        source = {"_about": "Path of Building phase 1 numbers for builds/" + name + ".xml, from PobHeadless "
                            "(run.py --update-expected, evryBuild " + datetime.date.today().isoformat() + ").",}
        (EXPECTED / f"{name}.json").write_text(json.dumps({**source, "requirements": dump["requirements"],
                                                           "ascendancy": dump["ascendancy"], "ailments": dump["ailments"],
                                                           "skillDot": dump["skillDot"],
                                                           **dump["phase1"], "defence": dump["defence"],
                                                           "offence": dump["offence"]},
                                                          indent=2) + "\n", encoding="utf-8")


def offline_stage(builds, area):
    """character-stats (the Gateway, no client) for the builds' characters in an area: {build: dump or StageError}."""
    return gateway_stage("character-stats", builds, ["--area", area])


def hit_taken_stage(builds, area):
    """hit-taken (the Gateway, no client): each build's character takes HIT_TAKEN_HITS plain monster hits per damage type in
    the area, through the game's hit code. {build: dump or StageError}."""
    return gateway_stage("hit-taken", builds, ["--area", area, "--n", str(HIT_TAKEN_HITS)])


def hit_dealt_stage(builds, area):
    """hit-dealt (the Gateway, no client): each build's character uses its main skill HIT_DEALT_USES times on the plain
    target in the area, through the game's skill-use entry in fast-forward frames. {build: dump or StageError}."""
    return gateway_stage("hit-dealt", builds, ["--area", area, "--n", str(HIT_DEALT_USES)]) if builds else {}


def has_main_skill(name):
    """Whether the build has an enabled active skill gem that is not an aura (with none, Path of Building's main skill is
    its default attack, which the server's run does not use) and Path of Building found a hit, damage over time, or a
    minion, totem, trap or mine (whose damage is not the player's own hit) for it."""
    path = build_path(name)
    root = ET.fromstring(path.read_text(encoding="utf-8")) if path.exists() else None
    if root is not None and not any(g.get("enabled") == "true" and g.get("skillId") not in AURA_SKILLS for g in root.iter("Gem")):
        return False
    try:
        expected = expected_numbers(name)
    except StageError:
        return False
    offence = expected.get("offence") or {}
    return bool(offence.get("skill")) and (offence.get("averageHit", 0) > 0 or bool(expected.get("skillDot"))
                                           or offence.get("kind", "hit") != "hit")


def state_env(builds):
    """The Gateway's environment with PARITY_STATE_FILE: the builds' combat states by character name (templates' "state")."""
    states = {character_name(b): generate.state_of(b) for b in builds if generate.state_of(b)}
    path = HERE / "pob-out" / "states.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(states), encoding="utf-8")
    return {**os.environ, "PARITY_STATE_FILE": str(path)}


def gateway_stage(command, builds, options):
    """One Gateway offline command for the builds' characters, one JSON line each: {build: dump or StageError}."""
    if not builds:
        return {}
    names = {character_name(b): b for b in builds}
    done = run(["dotnet", "run", "--project", str(REPO / "src" / "GameServer.Gateway"), "--", command, *options,
                *names], capture_output=True, text=True, check=False, cwd=REPO, env=state_env(builds))
    dumps = {}
    for line in done.stdout.splitlines():
        if line.startswith("{"):
            dump = json.loads(line)
            dumps[names[dump["character"]]] = dump
    results = {}
    for build in builds:
        if build in dumps:
            results[build] = dumps[build]
        else:
            reason = (done.stderr.strip().splitlines() or ["no output"])[-1]
            results[build] = StageError(f"{command}: {reason}")
    return results


def set_active_auras(db, character, code):
    """Saves the build's enabled aura gems as the character's active auras (the export writes none): the server restores
    saved auras only outside towns, and the stats then count them."""
    root = ET.fromstring(code)
    auras = []
    for skill in root.iter("Skill"):
        if skill.get("enabled") != "true":
            continue
        for gem in skill.iter("Gem"):
            if gem.get("enabled") == "true" and gem.get("skillId") in AURA_SKILLS:
                auras.append(gem.get("skillId"))
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE character_saves SET active_auras = ? WHERE name = ? AND deleted_utc IS NULL",
                     (json.dumps(auras), character))


def export_stage(name, pob_dir, data_dir, db):
    """Creates the build's character in the test database: evryBuild's exporter, preview then export.

    Returns the findings for the report (omitted items and gems, warnings)."""
    exporter = pob_dir / "LocalExile" / "evryBuild.Export.exe"
    code = build_path(name).read_text(encoding="utf-8")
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
    set_active_auras(db, character_name(name), code)
    warnings = created.get("warnings", [])
    if ascended := set_ascendancy(name):
        warnings = [w for w in warnings if not w.startswith("Skipped ascendancy")] + [ascended]
    return {"items": created.get("items"), "gems": created.get("gems"),
            "skippedItems": created.get("skippedItems"), "skippedGems": created.get("skippedGems"),
            "warnings": warnings}


def set_ascendancy(name):
    """Gives the build's character its Path of Building ascendancy and nodes (expected/<name>.json "ascendancy"), which
    the export leaves out, through the Gateway's set-ascendancy (the game's own ascendancy rules). Returns the report's
    line, or None for a build with no ascendancy."""
    ascendancy = expected_numbers(name).get("ascendancy") or {}
    if not ascendancy.get("name"):
        return None
    nodes = ",".join(str(n) for n in ascendancy.get("nodes", []))
    done = run(["dotnet", "run", "--project", str(REPO / "src" / "GameServer.Gateway"), "--", "set-ascendancy",
                character_name(name), ascendancy["name"], *([nodes] if nodes else [])],
               capture_output=True, text=True, check=False, cwd=REPO)
    if done.returncode != 0:
        raise StageError(f"set-ascendancy {name}: {(done.stderr.strip().splitlines() or ['no output'])[-1]}")
    return f"Ascendancy set after the export: {done.stdout.strip().splitlines()[-1]}"


def export_builds(builds, pob_dir, server):
    """Stops this checkout's servers, restores the base database and exports every build into it."""
    if server is not None:
        server.stop()
    data = REPO / "data"
    base = data / "characters.base.db"
    if not base.exists():  # the current database (with the test account) is the base
        snapshot(data / "characters.db", base)
    snapshot(base, data / "characters.db")
    park_other_characters(data / "characters.db", builds)
    findings = {}
    for name in builds:
        print(f"== export {name}", flush=True)
        try:
            findings[name] = (export_stage(name, pob_dir, data, data / "characters.db"), None)
        except (StageError, subprocess.CalledProcessError) as e:
            findings[name] = (None, str(e))
    return findings


PARKED_ACCOUNT = "00000000-0000-0000-0000-000000000000"  # no account: where characters that are not builds wait


def park_other_characters(db, builds):
    """Moves the test database's characters that are not among `builds` off every account (an account holds at most 24
    characters, and the copied base brings the copied account's own). Only the working copy changes; the base keeps them."""
    names = [character_name(b) for b in builds]
    with sqlite3.connect(db) as conn:
        conn.execute(f"UPDATE account_characters SET account_id = ? WHERE name NOT IN ({','.join('?' * len(names))})",
                     [PARKED_ACCOUNT, *names])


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
    notes = [w for w in found["warnings"] if w.startswith(("Skipped", "Omitted", "Ascendancy set")) or "unknown" in w or "partial" in w]
    lines = [f"Export: {found['items']} items, {found['gems']} gems; omitted {found['skippedItems']} items, "
             f"{found['skippedGems']} gems."]
    lines += [f"- {w}" for w in notes] or ["- no omitted entries"]
    return lines + [""]


def count_text(rows):
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in ("match", "mismatch", "missing")}
    return ", ".join(f"{v} {k}" for k, v in counts.items())


def write_report(results, out_dir, exports=None, damage=None, dealt=None, ailing=None):
    """results: {build: (phase 1 rows, error)}; damage: {build: (damage-taken rows, error)}; dealt: {build: (damage-dealt
    rows, error)} (offline runs only; a build with no main skill has none)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"# Parity report {out_dir.name}", ""]
    summary = []
    exports = exports or {}
    damage = damage or {}
    dealt = dealt or {}
    ailing = ailing or {}
    bad = False
    for name, (rows, error) in results.items():
        lines += [f"## {name}", ""]
        if generate.state_of(name):
            lines += [f"Combat state: {json.dumps(generate.state_of(name))}", ""]
        export_error = exports.get(name, (None, None))[1]
        found = exports.get(name, (None, None))[0]
        lines += export_lines(export_error if export_error else found)
        if error:
            invalid = error.startswith("invalid:")
            lines += [(f"Not compared: {error}" if invalid else f"Stage failed: {error}"), ""]
            summary.append((name, "invalid" if invalid else "failed", "-", "-", "-"))
            bad = True
            continue
        lines += [compare.render_table(rows), ""]
        damage_rows, damage_error = damage.get(name, (None, "not measured (live stage)"))
        if damage_error:
            lines += [f"### Damage taken", "", f"Not compared: {damage_error}", ""]
            damage_text = "not compared"
        else:
            lines += ["### Damage taken", "", compare.render_table(damage_rows, sample=True), ""]
            damage_text = count_text(damage_rows)
        dealt_text = "-"
        if name in dealt:
            dealt_rows, dealt_error = dealt[name]
            if dealt_error:
                lines += ["### Damage dealt", "", f"Not compared: {dealt_error}", ""]
                dealt_text = "not compared"
            else:
                lines += ["### Damage dealt", "", compare.render_table(dealt_rows, sample=True), ""]
                dealt_text = count_text(dealt_rows)
        ailing_text = "-"
        if name in ailing:
            ailing_rows, ailing_error = ailing[name]
            if ailing_error:
                ailing_text = "not compared"
            elif ailing_rows:
                lines += ["### Ailments and damage over time", "", compare.render_table(ailing_rows, sample=True), ""]
                ailing_text = count_text(ailing_rows)
        summary.append((name, count_text(rows), damage_text, dealt_text, ailing_text))
        bad = bad or any(r["status"] == "mismatch" for r in rows) \
            or any(r["status"] == "mismatch" for r in damage.get(name, ([], None))[0]) \
            or any(r["status"] == "mismatch" for r in dealt.get(name, ([], None))[0]) \
            or any(r["status"] == "mismatch" for r in ailing.get(name, ([], None))[0])
    lines += ["## Summary", "", "| build | numbers | damage taken | damage dealt | ailments, damage over time |", "|---|---|---|---|---|"]
    for name, counts, damage_text, dealt_text, ailing_text in summary:
        lines.append(f"| {name} | {counts} | {damage_text} | {dealt_text} | {ailing_text} |")
    (out_dir / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return summary, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="append", choices=BUILDS)
    ap.add_argument("--live", action="store_true", help="the stats from a running LocalExile server (see README.md)")
    ap.add_argument("--keep-server", action="store_true", help="with --live: leave the server running")
    ap.add_argument("--update-expected", action="store_true", help="regenerate expected/<build>.json with PobHeadless")
    ap.add_argument("--pob", help="evryBuild folder (lua51.dll, LocalExile/evryBuild.Export.exe): exports the builds "
                                  "into the test database, and with --update-expected computes the numbers")
    ap.add_argument("--pob-out", default=str(HERE / "pob-out"))
    ap.add_argument("--area", default=COMBAT_AREA, help="the WorldAreas id the offline characters are loaded in")
    ap.add_argument("--port-base", type=int, default=21000)
    args = ap.parse_args()
    builds = args.build or BUILDS
    pob_out = Path(args.pob_out)
    pob_out.mkdir(parents=True, exist_ok=True)
    if args.update_expected:
        if not args.pob:
            ap.error("--update-expected needs --pob EVRYBUILD_DIR")
        generate_builds(builds, Path(args.pob))
        update_expected(builds, Path(args.pob), pob_out)
        print(f"expected numbers written to {EXPECTED}", flush=True)
        return 0
    today = datetime.date.today().isoformat()
    results = {}
    damage = {}
    dealt = {}
    ailing = {}
    server = Server(args.port_base) if args.live else None
    exports = {}
    if args.pob:
        generate_builds(builds, Path(args.pob))
    if args.pob and args.live:
        exports = export_builds(builds, Path(args.pob), server)
    mapping = json.loads((HERE / "mapping.json").read_text(encoding="utf-8"))
    started = False
    try:
        if args.live:
            dumps = {}
            for name in builds:
                if exports.get(name, (None, None))[1]:
                    continue
                print(f"== {name}", flush=True)
                try:
                    if not started:
                        server.start()
                        started = True
                    try:
                        dumps[name] = server_stage(name, server)
                    except StageError as first:  # the headless client sometimes drops right after arriving
                        print(f"  retrying {name}: {first}", flush=True)
                        server.open_client(fresh=True)
                        dumps[name] = server_stage(name, server)
                except (StageError, subprocess.CalledProcessError) as e:
                    dumps[name] = e
            taken_dumps = {}
            dealt_dumps = {}
        else:
            dumps, taken_dumps, dealt_dumps = {}, {}, {}
            # With --pob each batch gets the base database again, so an account never holds more than BATCH builds.
            for batch in [builds[i:i + BATCH] for i in range(0, len(builds), BATCH)] if args.pob else [builds]:
                if args.pob:
                    exports.update(export_builds(batch, Path(args.pob), server))
                offline = [b for b in batch if not exports.get(b, (None, None))[1]]
                dumps.update(offline_stage(offline, args.area))
                taken_dumps.update(hit_taken_stage(offline, args.area))
                dealt_dumps.update(hit_dealt_stage([b for b in offline if has_main_skill(b)], args.area))
        for name in builds:
            print(f"== {name}", flush=True)
            if exports.get(name, (None, None))[1]:
                results[name] = ([], "export: " + exports[name][1])
                continue
            try:
                expected = expected_numbers(name)
                dump = dumps[name]
                if isinstance(dump, Exception):
                    raise dump
                problems = compare.requirement_problems(expected, dump)
                if problems:
                    results[name] = ([], "invalid: requirements not met (" + ", ".join(problems) + ")")
                    continue
                results[name] = (compare.compare_build(expected, dump, mapping), None)
                if name in taken_dumps:
                    taken = taken_dumps[name]
                    if isinstance(taken, Exception):
                        damage[name] = ([], str(taken))
                    else:
                        damage[name] = (compare.compare_damage(expected.get("defence"), taken), None)
                if name in dealt_dumps:
                    hit = dealt_dumps[name]
                    if isinstance(hit, Exception):
                        dealt[name] = ([], str(hit))
                        ailing[name] = ([], str(hit))
                    else:
                        dealt[name] = (compare.compare_dealt(expected.get("offence"), hit), None)
                        ailing[name] = (compare.compare_ailments(expected.get("ailments"), hit)
                                        + compare.compare_skill_dot(expected.get("skillDot"), hit), None)
            except (StageError, subprocess.CalledProcessError) as e:
                results[name] = ([], str(e))
    finally:
        if started and not args.keep_server:
            server.stop()
    summary, bad = write_report(results, HERE / "reports" / today, exports, damage, dealt, ailing)
    print((HERE / "reports" / today / "report.md").read_text(encoding="utf-8"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
