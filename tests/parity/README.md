# Parity tests against Path of Building

Path of Building (the evryBuild edition for LocalExile) is the reference for character math. For each build in
`builds/`, `run.py` asks Path of Building for its numbers and a real LocalExile server for its own, and writes a
report of what matches, what differs and what the server does not have (`reports/<date>/report.md`).

Phase 1 compares the character sheet: attributes, life, mana, energy shield, resistances, armour, evasion, block,
suppression, movement speed, regeneration and maximum charges (`mapping.json` says which server stat each is).

## Setup (once)

The suite runs in its own checkout beside yours, so your own server, client and saves are never touched.

1. A worktree nested in your checkout (`live.ps1` treats it as another checkout, on its own ports):
   `git worktree add .claude/worktrees/parity -b parity/run`
2. In it, a junction `Client` to your checkout's `Client` folder (the patched client is shared, read-only), and copies of
   your `data/login-keys.json`, `data/instance-secret.bin` (the patched client trusts exactly these keys), `client.db`,
   `client-constants.json`, `currency-exchange-rates.json`, `extract-stamps.json`, `league-modules.json`,
   `game-files.zip` and `gateway_list.original.txt`. Copy the SQLite databases (`world`, `characters`, `auth`) with
   SQLite's backup, not a file copy, so their WAL is included.
3. A test account in the copied `data/auth.db`: register one (`GameServer.Auth register parity`, with `Game_AUTH_DB`
   pointing at a scratch database), give it the copied account's id, and put it in place of the copied account. Keep
   its password in `data/parity-test-password.txt` (git-ignored). Your own account's password is never needed.
4. The `parity-probe` mod (LocalExile-Mods) built against this checkout in `Mods/Binaries/parity-probe/`; `run.py` turns
   it on in `Mods/Binaries/mod-state.txt`. Or set `PARITY_PROBE_DIR` to a build of it and `run.py` installs it.
5. `python -m pip install frida` (the headless client needs it), `dotnet build tests/parity/PobHeadless -c Release`,
   and `sh tests/parity/pob/fetch-support.sh <evryBuild folder>`.

## Run

```
python tests/parity/run.py --pob <evryBuild folder> [--build NAME] [--keep-server] [--port-base 21000]
```

It builds and starts this checkout's servers on their own ports, opens a headless session client, logs each build's
character in with the test account, writes its stats with `/parity dump`, and compares. Without `--keep-server` it
stops this checkout's servers and client at the end (`live.ps1 -Stop` only stops this checkout's own).

## Adding a build

A build is a Path of Building build file in `builds/<name>.xml` whose character exists in the test database under the
same name (capitalised). `PobHeadless --import-db <copy of characters.db> --character <Name> --save-xml builds/<name>.xml`
makes one from a character.

## Reading a report

A mismatch is a starting point, not a verdict: the server may be wrong, Path of Building's import may have missed
something, the two may assume a different state (charges, buffs, flasks, being in town), or the mapping may be off.
