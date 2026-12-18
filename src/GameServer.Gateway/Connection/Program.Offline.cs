using AccountCharacter = GameServer.Core.Accounts.Character;
using GameServer.Core;
using GameServer.Core.World;
using GameServer.Storage;

/// <summary>
/// The offline commands' world and players (character-stats, hit-taken): they run the game's rules with no client and no
/// socket. An offline player has no connection (Connection.Offline): nothing it is sent is written, which the send paths check
/// in one place each. Its area is an instance of its own (InstanceState) with no other players in it.
/// </summary>
public partial class Program
{
    /// <summary>Starts the offline world the way the Gateway starts (Main): client tables, game data, the modules, the save
    /// database. False after writing the reason to standard error (stdout is the caller's to restore).</summary>
    static bool OpenOfflineWorld(TextWriter stdout)
    {
        Console.SetOut(TextWriter.Null);
        try
        {
            LoadClientTables();
            GameTables.Isolated(() => GameData.Open(GameData.DefaultPath));
            WorldLoader.Load();
            StartMods();
            Saves.Open(Saves.DefaultPath);
            Saves.ImportJson(Saves.Db, "data", CharacterSaves.Opts);
            SaveRows.Migrate(Saves.Db);
            return true;
        }
        catch (Exception e) when (e is IOException or InvalidDataException or Microsoft.Data.Sqlite.SqliteException or GameServer.Storage.SqlUpdateException)
        {
            Console.SetOut(stdout);
            Console.Error.WriteLine($"[gateway] the databases can't be opened: {e.Message}");
            return false;
        }
        finally
        {
            Console.SetOut(stdout);
        }
    }

    /// <summary>A saved character on an offline player in <paramref name="area"/> (a WorldAreas hash), with no connection and
    /// its own instance. <paramref name="seed"/> seeds the player's rolls (hit-taken); null keeps the player's own.</summary>
    static Player OfflinePlayerOf(SqliteAccountStore store, AccountCharacter character, ushort area, int? seed = null)
    {
        var account = store.GetAccount(character.AccountId)?.Name;
        int classRow = Skills.RowOfClass((int)character.Class);
        int s = seed ?? 0;
        var player = new Player(AreaLayouts.For(area, 0), 0, 0)
        {
            Character =
            {
                Name = character.Name, Id = character.Id, Account = account, League = character.League,
                Hardcore = character.HardcoreDeath is not null, ClassRow = classRow,
            },
            Pools = CharacterStats.For(Skills.ClassFor(classRow), character.Level),
            Instance = new InstanceState(),
            IncomingHitRandom = seed is null ? Random.Shared : new Random(s),
            CriticalRandom = seed is null ? Random.Shared : new Random(s + 1),
            AttackAccuracyRandom = seed is null ? Random.Shared : new Random(s + 2),
        };
        // No client reports its actions: the server walks up and swings by itself, as for a predictive client. A connection
        // whose mode is unknown counts as lockstep (Connection.LockstepClient), whose swings wait for the client's frames.
        player.Connection.LockstepClient = false;
        return player;
    }
}
