# Parity tests against Path of Building

Path of Building (the evryBuild edition for LocalExile) is the reference for character math. For each build in
`builds/`, `run.py` compares Path of Building's saved numbers (`expected/<build>.json`) with LocalExile's own final
stats for the build's character, and writes a report of what matches, what differs and what the server does not have
(`reports/<date>/report.md`). The server's stats come from the Gateway's `character-stats` command: the character is
loaded from the save database the way a login loads it, with no client or socket, in a combat area (`--area`, default
1_1_2 The Coast): the server restores saved auras only outside towns. A run takes about a minute (export included).

Phase 1 compares the character sheet: attributes, life, mana, energy shield, resistances, armour, evasion, block,
suppression, movement speed, regeneration and maximum charges (`mapping.json` says which server stat each is).

Phase 2a compares damage taken (offline only): each build's character takes 1000 plain monster hits of 1000 damage per type
(physical, fire, cold, lightning, chaos) through the game's real monster-hit code (`hit-taken`). Path of Building's
`defence` section gives the damage the same enemy hit deals (`<Type>TakenHit`), its melee evade chance and its block chance;
the report's second table per build compares the average taken per landed hit (within 1%) and the evade and block shares
(within 3 standard errors of the chance). Suppression is not measured: a monster's melee hit is never suppressed (Path of
Building's spell suppression chance is in the `defence` section for reference only). The live stage does not run it.

Phase 2b compares damage dealt (offline only, builds with a main skill): the build's character uses its main skill (its
first active gem skill) 1000 times on the game's Target Dummy (level 1, no resistances, armour or evasion, unable to die)
through the game's skill-use entry (`hit-dealt`: `OnUseObject`, the C→S 0x24 handler), in fast-forward area frames.
Path of Building's `offence` section is the same skill against the same plain enemy (`dump.lua` sets the enemy to no
boss with no defences). The report's third table compares the average hit, critical strikes weighted in, and each damage
type of it (within 3 standard errors of the server's per-hit sample), the critical strike and hit shares (a use that hits several times, as
Double Strike's two, counts each hit's roll: `offence.hitsPerUse`, Path of Building's dpsMultiplier; within 3
standard errors of the chances) and uses per second (within 1%). An attack's uses per second come from the game, which
refuses a use before the attack time has passed; a spell's do not: the game accepts each cast as it comes and leaves the
cast time to the client, so the run casts again once the last cast has hit and the speed row reads `missing` ("paced by
the client").

## Setup (once)

The offline suite needs only this checkout's built Gateway and its test database. For the live stage, and for
regenerating the expected numbers or exporting builds, the suite runs in its own checkout beside yours, so your own
server, client and saves are never touched.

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
5. `dotnet build tests/parity/PobHeadless -c Release` and `sh tests/parity/pob/fetch-support.sh <evryBuild folder>`
   (for `--update-expected` and for the export). `python -m pip install frida` is needed only for `--live`.

## Run

```
python tests/parity/run.py [--build NAME] [--pob <evryBuild folder>]
```

Offline (the default): with `--pob`, each build's character is first exported into the test database (evryBuild's
exporter; this stops this checkout's servers, as the database is restored). The export saves the build's enabled aura
gems as the character's active auras (the exporter writes none). Then one `dotnet run ... -- character-stats --area
<area>` computes every character's final stats in the combat area (`run.py --area`, default `1_1_2`; `--area` of
character-stats takes a WorldAreas id or name, and without it a character stands in Lioneye's Watch, a town), then one
`hit-taken --area <area> --n 1000` for the damage-taken table, one `hit-dealt --area <area> --n 1000` for the builds whose
expected offence section has a main skill, and the comparison runs against `expected/`. Without `--pob` the database is used as it is. A normal run does not need Path of
Building.

Requirements: each expected file has `requirements` (Path of Building's ReqStr/ReqDex/ReqInt: the highest Str, Dex and Int
that an item or gem of the build needs). The game disables an item whose requirements the character does not meet, so
when the server's Str/Dex/Int is below one, the build is reported as `invalid: requirements not met (Str 111 > 32)`
(needed > has), counts as a failure and is not compared. Fix the build (an item it can wear, a lower gem level, or
Strength from gear), then regenerate its expected numbers. Level requirements are not checked.

```
python tests/parity/run.py --update-expected --pob <evryBuild folder> [--build NAME]
```

regenerates `expected/<build>.json` (PobHeadless's phase 1 numbers) for all builds or the named ones. Run it when a build
file or Path of Building changes, and commit the result.

```
python tests/parity/run.py --live --pob <evryBuild folder> [--build NAME] [--keep-server] [--port-base 21000]
```

The live stage (the first way the suite ran): it builds and starts this checkout's servers on their own ports, opens a
headless session client, logs each build's character in with the test account, writes its stats with `/parity dump`,
and compares with `expected/`. Without `--keep-server` it stops this checkout's servers and client at the end
(`live.ps1 -Stop` only stops this checkout's own). Use it to check that the offline stats match a running server.

## Adding a build

A build is a Path of Building build file in `builds/<name>.xml` whose character exists in the test database under the
same name (capitalised). `PobHeadless --import-db <copy of characters.db> --character <Name> --save-xml builds/<name>.xml`
makes one from a character. Then `run.py --update-expected --pob <evryBuild folder> --build <name>` writes its expected
numbers.

### Template builds

A template is a build file in `templates/<template>.xml` (a character with its passive tree and gear); `templates/<template>.json`
lists its variants, each a suite build named `<template>--<variant>`: the skill group to put in a slot (gems by Path of
Building's names, with level, quality and optionally enabled), the items to put in slots (Path of Building item text) and
Config inputs (`generate.py` has the format). The build names come from the JSON alone; with `--pob` the suite writes the
variants' build files into `pob-out/generated/` (the gem ids come from the evryBuild folder's `Data/Gems.lua`), then treats
them as any build. A build name too long for a character name (23 characters) gets a hashed ending (`PMarauderAxeDoublZ88B20`).

Builds run in batches of 20 (`BATCH` in `run.py`): with `--pob` each batch restores the base database, exports its builds and
runs the three stages, since an account holds at most 24 characters.

`dotnet run --project src/GameServer.Gateway -- hit-taken [--area <id>] [--n N] [--seed S] <Name> [<Name> ...]` prints one JSON line per
character: for each damage type, the hits, the evaded and blocked counts, and the average taken per landed hit (the
standard hit is 1000 damage of the type, as `run.py` and `dump.lua` set it up, and the monster is a plain level 1 Zombie
Rhoa with no critical strikes).

`dotnet run --project src/GameServer.Gateway -- hit-dealt [--area <id>] [--n N] [--seed S] <Name> [<Name> ...]` prints one JSON line per
character: the skill, its uses, hits and critical strikes, the average hit (and its standard deviation, minimum, maximum
and split by damage type), who paced it (`game` for an attack, `client` for a spell), uses per second (attacks only), and
the game and wall-clock time taken.

`dotnet run --project src/GameServer.Gateway -- character-stats [--area <id>] <Name> [<Name> ...]` prints one JSON line per character
(its final stats by stat id and name, and the derived mana regeneration), for checking one character by hand.

`PARITY_LOG=1` keeps the server's log (on standard error) while hit-taken or hit-dealt runs: where a skill use was
refused or cancelled shows there.

### Offline players (how the commands run with no client)

A player with no connection is legitimate for the offline commands (`Connection.Offline`: no ciphers, nothing is written).
`Program.Offline.cs` opens the offline world and makes the player (`OfflinePlayerOf`, in its own instance, with seeded
rolls). It is not a lockstep client: the server walks it up and swings for it, as for a predictive client.

- character-stats and hit-taken run with no frames: the send paths drop what the player is sent (`SendRecordsAsync`,
  `SendSingleWorldRecord` in `Program.WorldOutput.cs`, `SendWorldCreate` in `WorldRecords.cs`). `Modules/Core/Game/HitTaken.cs`
  runs the monster hits through `CommitMonsterHitLocked` and loads the monster catalog (`EnsureMonsterCatalog`; the Gateway
  loads it only for `/spawn_mob`).
- hit-dealt attaches the player to its area's frames (`AreaFrames.AttachOffline`): its world frames begin as a joining
  client's do, and the frames run in fast-forward (`AreaFrames.FastForward`: no wait for the frame boundary, so the area time
  steps one frame per frame with no wall-clock wait). What it is sent goes through as anyone's, and `EndWorldFrame` writes
  nothing. `Modules/Core/Game/HitDealt.cs` spawns the dummy and uses the skill.

### Combat state

A template variant may name a combat state, `"state": {"charges": ["frenzy","power","endurance"], "flasks": true, "buffs": ["onslaught"]}`
(`templates/combat-state.json`). `generate.py` writes it into the build as Path of Building Config inputs (`useFrenzyCharges`, ...,
`buffOnslaught`) and `active="true"` on the flask slots; `run.py` writes the same state per character to `pob-out/states.json`
(`PARITY_STATE_FILE`), and the Gateway's character-stats, hit-taken and hit-dealt apply it through the game's own paths
(`Modules/Core/Game/ParityState.cs`). A life or mana flask is refused while the pools are full, so only utility flasks apply.

### Known export issues

evryBuild's exporter saves some implicits as another modifier with the same stat: a Paua Amulet's mana regeneration as
`HellscapeUpsideManaRegeneration2` (which the server does not count), an Iron Ring's added physical damage as
`AddedPhysicalDamageImplicitQuiver1`. Check the saved item mods (`items` and `item_mods` of the test database) when an
item's numbers differ.

## Reading a report

A mismatch is a starting point, not a verdict: the server may be wrong, Path of Building's import may have missed
something, the two may assume a different state (charges, buffs, flasks, being in town), or the mapping may be off.
