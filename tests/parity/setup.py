#!/usr/bin/env python3
"""Checks and prepares what the parity suite needs (see Agents/docs/dev/parity-tests.md), then lists what is left to do
by hand. Safe to rerun: what exists is left alone. It never changes an account other than "parity".

  python -I tests/parity/setup.py [--pob EVRYBUILD_DIR]
"""
import argparse
import os
import secrets
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
ACCOUNT = "parity"
PASSWORD_FILE = REPO / "data" / "parity-test-password.txt"
POB_BIN = HERE / "PobHeadless" / "bin" / "Release" / "net10.0"
SUPPORT = HERE / "pob" / "support"
# Needed by the offline stages (the default run).
OFFLINE_FILES = ["data/characters.db", "data/world.db", "data/auth.db", "data/client.db"]
# Needed only by --live.
LIVE_FILES = ["Client/Game.patched.exe", "data/login-keys.json", "data/instance-secret.bin"]

todo = []


def say(ok, text):
    print(("  ok       " if ok else "  MISSING  ") + text)


def run(cmd, **kw):
    return subprocess.run(cmd, cwd=REPO, text=True, capture_output=True, **kw)


def check_files():
    for rel in OFFLINE_FILES:
        ok = (REPO / rel).exists()
        say(ok, rel)
        if not ok:
            todo.append(f"{rel} is missing: start the servers once from this checkout (Agents/GettingStarted.md), or "
                        "copy it from your own checkout with SQLite's backup (not a file copy: the WAL must come along)")
    for rel in LIVE_FILES:
        say((REPO / rel).exists(), rel + " (only for --live)")


def account_exists(db):
    if not db.exists():
        return False
    with sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True) as conn:
        return conn.execute("SELECT 1 FROM accounts WHERE name = ? COLLATE NOCASE", (ACCOUNT,)).fetchone() is not None


def make_account():
    """Registers "parity" in a scratch auth database with the server's own Auth command, then copies that one row into
    data/auth.db (insert only; no other account is read or changed)."""
    password = secrets.token_urlsafe(18)
    with tempfile.TemporaryDirectory() as scratch:
        env = {**os.environ, "Game_AUTH_DB": str(Path(scratch) / "auth.db")}
        done = run(["dotnet", "run", "--project", "src/GameServer.Auth", "--", "register", ACCOUNT],
                   input=password + "\n", env=env)
        if done.returncode != 0:
            print("  account registration failed:", (done.stdout + done.stderr).strip()[-300:])
            return False
        with sqlite3.connect(Path(scratch) / "auth.db") as src:
            row = src.execute("SELECT id, name, account FROM accounts WHERE name = ? COLLATE NOCASE", (ACCOUNT,)).fetchone()
            src.close()
        if row is None:
            return False
        with sqlite3.connect(REPO / "data" / "auth.db") as dst:
            dst.execute("INSERT INTO accounts (id, name, account) VALUES (?, ?, ?)", row)
            dst.close()
    PASSWORD_FILE.write_text(password + "\n", encoding="utf-8")
    try:
        PASSWORD_FILE.chmod(0o600)
    except OSError:
        pass
    return True


def check_account():
    auth = REPO / "data" / "auth.db"
    in_db, has_file = account_exists(auth), PASSWORD_FILE.exists()
    say(in_db, f'account "{ACCOUNT}" in data/auth.db')
    say(has_file, "data/parity-test-password.txt (git-ignored)")
    if in_db and has_file:
        return
    if in_db:
        todo.append(f'the "{ACCOUNT}" account exists but its password file does not: set a new password with '
                    f"`dotnet run --project src/GameServer.Auth -- passwd {ACCOUNT} <password>` and write it to "
                    "data/parity-test-password.txt (one line)")
        return
    if has_file or not auth.exists():
        todo.append(f'create the "{ACCOUNT}" account by hand: `Game_AUTH_DB=<scratch db> dotnet run --project '
                    f"src/GameServer.Auth -- register {ACCOUNT}` (password on standard input), add its row to "
                    "data/auth.db, and keep the password in data/parity-test-password.txt")
        return
    print(f'  creating account "{ACCOUNT}" ...')
    if make_account():
        say(True, f'account "{ACCOUNT}" created, password written to data/parity-test-password.txt')
    else:
        todo.append(f'creating the "{ACCOUNT}" account failed: do it by hand (README.md, Setup, step 3)')


def pob_built():
    return (POB_BIN / "PobHeadless.exe").exists() or (POB_BIN / "PobHeadless.dll").exists()


def check_pob(pob_dir):
    if not pob_built():
        print("  building PobHeadless ...")
        done = run(["dotnet", "build", "tests/parity/PobHeadless", "-c", "Release", "-v", "q"])
        if done.returncode != 0:
            todo.append("`dotnet build tests/parity/PobHeadless -c Release` failed: " + done.stdout.strip()[-300:])
    say(pob_built(), "PobHeadless built (for --pob and --update-expected)")
    have_support = (SUPPORT / "HeadlessWrapper.lua").exists() and (SUPPORT / "_SimpleGraphic.def.lua").exists()
    if not have_support and pob_dir and shutil.which("gh") and shutil.which("sh"):
        print("  fetching the support files ...")
        run(["sh", "tests/parity/pob/fetch-support.sh", str(pob_dir)])
        have_support = (SUPPORT / "HeadlessWrapper.lua").exists()
    say(have_support, "tests/parity/pob/support/ (HeadlessWrapper.lua, _SimpleGraphic.def.lua)")
    if not have_support:
        todo.append("run `sh tests/parity/pob/fetch-support.sh <evryBuild folder>` (needs `gh` logged in), or rerun this "
                    "script with --pob <evryBuild folder>")
    if pob_dir:
        ok = (pob_dir / "lua51.dll").exists() and (pob_dir / "LocalExile" / "evryBuild.Export.exe").exists()
        say(ok, "evryBuild folder has lua51.dll and LocalExile/evryBuild.Export.exe")
        if not ok:
            todo.append("the --pob folder is not an evryBuild install (needs lua51.dll and LocalExile/evryBuild.Export.exe)")
    else:
        todo.append("install evryBuild (Path of Building for LocalExile) and pass its folder as `--pob` to run.py; this "
                    "script only checks it when you give --pob")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pob", help="evryBuild folder: checked, and used to fetch the support files")
    args = ap.parse_args()
    if not shutil.which("dotnet"):
        print("dotnet (the .NET SDK from global.json) is not on PATH")
        return 1
    print("Files")
    check_files()
    print("Test account")
    check_account()
    print("Path of Building side")
    check_pob(Path(args.pob) if args.pob else None)
    print("Left to do by hand" if todo else "Nothing left to do for the offline suite.")
    for item in todo:
        print(" -", item)
    print("The --live stage also needs the parity-probe mod build (README.md, Setup, step 4) and `pip install frida`.")
    return 1 if todo else 0


if __name__ == "__main__":
    sys.exit(main())
