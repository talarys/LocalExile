using System.Text.Json;
using AccountCharacter = GameServer.Core.Accounts.Character;
using GameServer.Core;
using GameServer.Storage;

/// <summary>
/// `character-stats [--area <id>] <name> ...`: each saved character's final stats (the panel stats the client is sent) from
/// the save database, one JSON line per character, with no client or socket. The character is loaded the way a login loads
/// it (PrepareCharacter: items, passives, gems and level from its save), on a player with no connection, instance or ticket.
/// Without --area the player stands in Lioneye's Watch (a town: the save's auras are not restored there); --area <WorldAreas
/// id or name, e.g. 1_1_2> loads it in that area instead. Unknown characters or areas are an error on standard error and exit code 1.
/// </summary>
public partial class Program
{
    /// <summary>The town a player with no instance stands in for its layout: the default last town (Lioneye's Watch).</summary>
    const ushort CharacterStatsTown = 0x235c;

    static int CharacterStatsCommand(string[] args)
    {
        ushort area = CharacterStatsTown;
        string[] names = args;
        if (args.Length >= 2 && args[0] == "--area")
        {
            if (AreaHashOf(args[1]) is not { } hash)
            {
                Console.Error.WriteLine($"[gateway] character-stats: no area {args[1]}");
                return 1;
            }
            area = hash;
            names = args[2..];
        }
        var stdout = Console.Out;
        Console.SetOut(TextWriter.Null);
        try
        {
            // The same start as the Gateway's (Main): client tables, game data, the save database, the modules.
            LoadClientTables();
            GameTables.Isolated(() => GameData.Open(GameData.DefaultPath));
            WorldLoader.Load();
            StartMods();
            Saves.Open(Saves.DefaultPath);
            Saves.ImportJson(Saves.Db, "data", CharacterSaves.Opts);
            SaveRows.Migrate(Saves.Db);
        }
        catch (Exception e) when (e is IOException or InvalidDataException or Microsoft.Data.Sqlite.SqliteException or GameServer.Storage.SqlUpdateException)
        {
            Console.SetOut(stdout);
            Console.Error.WriteLine($"[gateway] the databases can't be opened: {e.Message}");
            return 1;
        }
        finally
        {
            Console.SetOut(stdout);
        }
        try
        {
            var store = new SqliteAccountStore(Saves.Db);
            var characters = new List<AccountCharacter>();
            foreach (string name in names)
            {
                if (store.FindCharacter(name) is not { } character)
                {
                    Console.Error.WriteLine($"[gateway] character-stats: no character {name}");
                    return 1;
                }
                characters.Add(character);
            }
            // The game's rules log what they generate on the way (ServerLevels, the fx tables): standard error keeps it.
            var lines = new List<string>();
            var log = Console.Out;
            Console.SetOut(TextWriter.Null);
            try
            {
                foreach (var character in characters) lines.Add(JsonSerializer.Serialize(CharacterStatsOf(store, character, area)));
            }
            finally
            {
                Console.SetOut(log);
            }
            foreach (string line in lines) Console.WriteLine(line);
            return 0;
        }
        finally
        {
            GameData.Close();
        }
    }

    /// <summary>The HASH16 of a WorldAreas id or name: the atlas first, then the WorldAreas table itself (every area has one).</summary>
    static ushort? AreaHashOf(string idOrName)
    {
        if (AreaTransitionCatalog.HashOf(idOrName) is { } atlas) return atlas;
        if (ClientTables.TableOrNull("WorldAreas") is not { } rows) return null;
        foreach (var row in rows)
        {
            if (string.Equals(row.Text("Id"), idOrName, StringComparison.OrdinalIgnoreCase)
                || string.Equals(row.TextOrNull("Name"), idOrName, StringComparison.OrdinalIgnoreCase))
                return (ushort)row.Int("HASH16");
        }
        return null;
    }

    static object CharacterStatsOf(SqliteAccountStore store, AccountCharacter character, ushort area)
    {
        var account = store.GetAccount(character.AccountId)?.Name;
        int classRow = Skills.RowOfClass((int)character.Class);
        var player = new Player(AreaLayouts.For(area, 0), 0, 0)
        {
            Character =
            {
                Name = character.Name, Id = character.Id, Account = account, League = character.League,
                Hardcore = character.HardcoreDeath is not null, ClassRow = classRow,
            },
            Pools = CharacterStats.For(Skills.ClassFor(classRow), character.Level),
        };
        // The login's order (Program.Connection): the level and the save's progress, then the stats the client is sent.
        int level = Logic.PrepareCharacter(player, character.Level);
        var stats = Logic.FinalStats(player).OrderBy(s => s.Id).ToList();
        var values = stats.ToDictionary(s => s.Id, s => s.Value);
        int Get(uint id) => values.GetValueOrDefault(id);
        double manaPerMinute = PanelStats.ManaPerMinute(id => Get(id), (uint)Math.Max(0, Get(Stat.MaximumMana)));
        var derived = new Dictionary<string, object?> { ["ManaRegenRecovery"] = Math.Round(manaPerMinute / 60, 3) };
        // The game's own reservation rules (LifeUnreserved, ManaUnreserved), on the player as the login loaded it.
        foreach (var (key, value) in Logic.UnreservedPools(player) ?? new Dictionary<string, int>())
            derived[key] = value;
        return new
        {
            character = character.Name,
            area = AreaTransitionCatalog.IdOf(area),
            level,
            @class = character.Class.ToString(),
            stats = stats.Select(s => new { id = s.Id, name = Stats.Name(s.Id), value = s.Value }),
            derived,
        };
    }
}
