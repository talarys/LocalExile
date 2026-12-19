using System.Text.Json;
using AccountCharacter = GameServer.Core.Accounts.Character;
using GameServer.Core;
using GameServer.Storage;

/// <summary>
/// `hit-taken [--area <id>] [--n N] [--seed S] <name> ...`: the damage a saved character takes from plain monster hits, per
/// damage type, from the game's own monster-hit code (Game.CommitMonsterHitLocked) with no client or socket. Each character
/// is loaded as character-stats loads it, in a combat area (--area, default 1_1_2) with N hits of each type (default 1000) and
/// a fixed seed (default 1). One JSON line per character; unknown characters or areas exit with code 1.
/// </summary>
public partial class Program
{
    static int HitTakenCommand(string[] args) => OfflineCharacterCommand("hit-taken", args, HitTakenOf);

    /// <summary>An offline command over saved characters (hit-taken, hit-dealt): `[--area <id>] [--n N] [--seed S] <name> ...`,
    /// the offline world opened once, then <paramref name="run"/> per character (store, character, area, n, seed), one JSON
    /// line each. Console output of the rules is silenced while they run.</summary>
    static int OfflineCharacterCommand(string command, string[] args,
        Func<SqliteAccountStore, AccountCharacter, ushort, int, int, object> run)
    {
        ushort? area = null;
        int n = 1000, seed = 1;
        var names = new List<string>();
        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--area" when i + 1 < args.Length:
                    if (AreaHashOf(args[++i]) is not { } hash)
                    {
                        Console.Error.WriteLine($"[gateway] {command}: no area {args[i]}");
                        return 1;
                    }
                    area = hash;
                    break;
                case "--n" when i + 1 < args.Length && int.TryParse(args[i + 1], out n) && n > 0: i++; break;
                case "--seed" when i + 1 < args.Length && int.TryParse(args[i + 1], out seed): i++; break;
                default: names.Add(args[i]); break;
            }
        }
        if (names.Count == 0)
        {
            Console.Error.WriteLine($"[gateway] usage: {command} [--area <id>] [--n N] [--seed S] <character> ...");
            return 1;
        }
        var stdout = Console.Out;
        if (!OpenOfflineWorld(stdout)) return 1;
        // A combat area by default: auras are restored only outside towns (the parity suite's default too).
        ushort where = area ?? AreaHashOf("1_1_2") ?? CharacterStatsTown;
        try
        {
            var store = new SqliteAccountStore(Saves.Db);
            var characters = new List<AccountCharacter>();
            foreach (string name in names)
            {
                if (store.FindCharacter(name) is not { } character)
                {
                    Console.Error.WriteLine($"[gateway] {command}: no character {name}");
                    return 1;
                }
                characters.Add(character);
            }
            var lines = new List<string>();
            // PARITY_LOG=1 keeps the rules' log (on standard error, so the JSON lines stay alone on standard output).
            Console.SetOut(Environment.GetEnvironmentVariable("PARITY_LOG") == "1" ? Console.Error : TextWriter.Null);
            try
            {
                foreach (var character in characters) lines.Add(JsonSerializer.Serialize(run(store, character, where, n, seed)));
            }
            finally
            {
                Console.SetOut(stdout);
            }
            foreach (string line in lines) Console.WriteLine(line);
            return 0;
        }
        finally
        {
            GameData.Close();
        }
    }

    static object HitTakenOf(SqliteAccountStore store, AccountCharacter character, ushort area, int n, int seed)
    {
        var player = OfflinePlayerOf(store, character, area, seed);
        Logic.PrepareCharacter(player, character.Level);
        player.PlayerLife = player.PlayerMaxLife;
        object? run = null;
        string? parityState = WithParityState(player, () =>
            run = Logic.OfflineHitTaken(player, n) ?? throw new InvalidOperationException("the game module has no hit-taken run"));
        return new
        {
            character = character.Name,
            area = AreaTransitionCatalog.IdOf(area),
            level = character.Level,
            @class = character.Class.ToString(),
            seed,
            run,
            parityState,
        };
    }
}
