using System.Text.Json;
using System.Text.Json.Nodes;
using AccountCharacter = GameServer.Core.Accounts.Character;
using GameServer.Core;
using GameServer.Storage;

/// <summary>
/// `parity-run [--area <id>] [--taken-n N] [--dealt-n N] [--seed S] <name>[:dealt] ...`: the parity suite's three offline
/// stages (character-stats, hit-taken, hit-dealt) for each named character in one process, so the world starts once. A name
/// with ":dealt" also gets hit-dealt (characters with no main skill do not). One JSON line per character per stage, each
/// with a "stage" field ("character-stats", "hit-taken", "hit-dealt"); the lines are the stages' own (CharacterStatsOf,
/// HitTakenOf, HitDealtOf). Unknown characters or areas exit with code 1 and print nothing.
/// </summary>
public partial class Program
{
    static int ParityRunCommand(string[] args)
    {
        ushort? area = null;
        int takenN = 1000, dealtN = 1000, seed = 1;
        var names = new List<(string Name, bool Dealt)>();
        for (int i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--area" when i + 1 < args.Length:
                    if (AreaHashOf(args[++i]) is not { } hash)
                    {
                        Console.Error.WriteLine($"[gateway] parity-run: no area {args[i]}");
                        return 1;
                    }
                    area = hash;
                    break;
                case "--taken-n" when i + 1 < args.Length && int.TryParse(args[i + 1], out takenN) && takenN > 0: i++; break;
                case "--dealt-n" when i + 1 < args.Length && int.TryParse(args[i + 1], out dealtN) && dealtN > 0: i++; break;
                case "--seed" when i + 1 < args.Length && int.TryParse(args[i + 1], out seed): i++; break;
                default:
                    bool dealt = args[i].EndsWith(":dealt", StringComparison.Ordinal);
                    names.Add((dealt ? args[i][..^":dealt".Length] : args[i], dealt));
                    break;
            }
        }
        if (names.Count == 0)
        {
            Console.Error.WriteLine("[gateway] usage: parity-run [--area <id>] [--taken-n N] [--dealt-n N] [--seed S] <character>[:dealt] ...");
            return 1;
        }
        var stdout = Console.Out;
        if (!OpenOfflineWorld(stdout)) return 1;
        ushort where = area ?? AreaHashOf("1_1_2") ?? CharacterStatsTown;
        try
        {
            var store = new SqliteAccountStore(Saves.Db);
            var characters = new List<(AccountCharacter Character, bool Dealt)>();
            foreach (var (name, dealt) in names)
            {
                if (store.FindCharacter(name) is not { } character)
                {
                    Console.Error.WriteLine($"[gateway] parity-run: no character {name}");
                    return 1;
                }
                characters.Add((character, dealt));
            }
            var lines = new List<string>();
            // PARITY_LOG=1 keeps the rules' log (on standard error, so the JSON lines stay alone on standard output).
            Console.SetOut(Environment.GetEnvironmentVariable("PARITY_LOG") == "1" ? Console.Error : TextWriter.Null);
            try
            {
                foreach (var (character, dealt) in characters)
                {
                    lines.Add(Tagged("character-stats", CharacterStatsOf(store, character, where)));
                    lines.Add(Tagged("hit-taken", HitTakenOf(store, character, where, takenN, seed)));
                    if (dealt) lines.Add(Tagged("hit-dealt", HitDealtOf(store, character, where, dealtN, seed)));
                }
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

    /// <summary>A stage's result as its JSON line with the stage's name added.</summary>
    static string Tagged(string stage, object result)
    {
        var node = JsonSerializer.SerializeToNode(result)!.AsObject();
        node["stage"] = stage;
        return node.ToJsonString();
    }
}
