using GameServer.Storage;

/// <summary>
/// `set-ascendancy <character> <ascendancy> [<node>,...]`: gives a saved character an ordinary main ascendancy with all four
/// Labyrinth awards and those ascendancy nodes, checked by the game's own rules (AscendancyRules.Validate) and written
/// as the game writes a choice (CharacterSaves.SetMainAscendancy). The parity suite's export leaves characters
/// unascended (evryBuild's exporter does not write ascendancies); this puts the build's ascendancy in place offline.
/// An unknown character, ascendancy or a refused allocation exits with code 1 and changes nothing.
/// </summary>
public partial class Program
{
    static int SetAscendancyCommand(string[] args)
    {
        if (args is ["--batch", ..])
            return SetAscendancyBatch(args[1..]);
        if (args.Length is < 2 or > 3)
        {
            Console.Error.WriteLine("[gateway] usage: set-ascendancy <character> <ascendancy> [<node>,...]");
            return 1;
        }
        var stdout = Console.Out;
        if (!OpenOfflineWorld(stdout)) return 1;
        try
        {
            var store = new SqliteAccountStore(Saves.Db);
            string? error = SetAscendancyOf(store, args[0], args[1], args.Length == 3 ? args[2] : "", out string message);
            if (error is not null) { Console.Error.WriteLine($"[gateway] set-ascendancy: {error}"); return 1; }
            Console.WriteLine(message);
            return 0;
        }
        finally
        {
            GameData.Close();
        }
    }

    /// <summary>`set-ascendancy --batch <character>=<ascendancy>[=<node>,...] ...`: many characters in one process (one
    /// world start). One JSON line each: {character, message} or {character, error}; a refused one changes nothing and
    /// the others still go through.</summary>
    static int SetAscendancyBatch(string[] items)
    {
        var stdout = Console.Out;
        if (!OpenOfflineWorld(stdout)) return 1;
        try
        {
            var store = new SqliteAccountStore(Saves.Db);
            foreach (string item in items)
            {
                var parts = item.Split('=', 3);
                if (parts.Length < 2)
                {
                    Console.Error.WriteLine($"[gateway] set-ascendancy: not <character>=<ascendancy>[=<nodes>]: {item}");
                    return 1;
                }
                string? error = SetAscendancyOf(store, parts[0], parts[1], parts.Length == 3 ? parts[2] : "", out string message);
                Console.WriteLine(System.Text.Json.JsonSerializer.Serialize(
                    new { character = parts[0], message = error is null ? message : null, error }));
            }
            return 0;
        }
        finally
        {
            GameData.Close();
        }
    }

    /// <summary>One character's ascendancy, checked and written. Null when it went through (<paramref name="message"/> says
    /// what was set), else the reason it was refused (nothing is changed).</summary>
    static string? SetAscendancyOf(SqliteAccountStore store, string characterName, string ascendancy, string nodeList, out string message)
    {
        message = "";
        var nodes = new List<ushort>();
        foreach (string part in nodeList.Split(',', StringSplitOptions.RemoveEmptyEntries))
        {
            if (!ushort.TryParse(part, out ushort node)) return $"not a node id: {part}";
            nodes.Add(node);
        }
        if (store.FindCharacter(characterName) is not { } character) return $"no character {characterName}";
        byte baseClass = (byte)character.Class;
        var catalog = new AscendancyCatalog();
        var definition = catalog.Choices(baseClass).FirstOrDefault(d => d.Identity.Family == AscendancyFamily.Normal
            && string.Equals(d.Name, ascendancy, StringComparison.OrdinalIgnoreCase));
        if (definition is null)
            return $"{character.Class} has no ascendancy {ascendancy}; it has "
                + string.Join(", ", catalog.Choices(baseClass).Select(d => d.Name));
        // The start node is the ascendancy itself, not a point: Path of Building lists it with the allocated nodes.
        var progress = new AscendancyProgress(definition.Identity, [.. nodes.Where(n => n != definition.StartNode)],
            AscendancyRules.AwardKeys);
        try
        {
            new AscendancyRules(catalog).Validate(baseClass, progress);
        }
        catch (AscendancyRuleException e)
        {
            return e.Message;
        }
        CharacterSaves.SetMainAscendancy(character.Name, progress);
        message = $"{character.Name}: {definition.Name}, {progress.Allocated.Count} node(s)";
        return null;
    }
}
