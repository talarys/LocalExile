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
        if (args.Length is < 2 or > 3)
        {
            Console.Error.WriteLine("[gateway] usage: set-ascendancy <character> <ascendancy> [<node>,...]");
            return 1;
        }
        var nodes = new List<ushort>();
        foreach (string part in args.Length == 3 ? args[2].Split(',', StringSplitOptions.RemoveEmptyEntries) : [])
        {
            if (!ushort.TryParse(part, out ushort node))
            {
                Console.Error.WriteLine($"[gateway] set-ascendancy: not a node id: {part}");
                return 1;
            }
            nodes.Add(node);
        }
        var stdout = Console.Out;
        if (!OpenOfflineWorld(stdout)) return 1;
        try
        {
            var store = new SqliteAccountStore(Saves.Db);
            if (store.FindCharacter(args[0]) is not { } character)
            {
                Console.Error.WriteLine($"[gateway] set-ascendancy: no character {args[0]}");
                return 1;
            }
            byte baseClass = (byte)character.Class;
            var catalog = new AscendancyCatalog();
            var definition = catalog.Choices(baseClass).FirstOrDefault(d => d.Identity.Family == AscendancyFamily.Normal
                && string.Equals(d.Name, args[1], StringComparison.OrdinalIgnoreCase));
            if (definition is null)
            {
                Console.Error.WriteLine($"[gateway] set-ascendancy: {character.Class} has no ascendancy {args[1]}; it has "
                    + string.Join(", ", catalog.Choices(baseClass).Select(d => d.Name)));
                return 1;
            }
            // The start node is the ascendancy itself, not a point: Path of Building lists it with the allocated nodes.
            var progress = new AscendancyProgress(definition.Identity, [.. nodes.Where(n => n != definition.StartNode)],
                AscendancyRules.AwardKeys);
            new AscendancyRules(catalog).Validate(baseClass, progress);
            CharacterSaves.SetMainAscendancy(character.Name, progress);
            Console.WriteLine($"{character.Name}: {definition.Name}, {progress.Allocated.Count} node(s)");
            return 0;
        }
        catch (AscendancyRuleException e)
        {
            Console.Error.WriteLine($"[gateway] set-ascendancy: {e.Message}");
            return 1;
        }
        finally
        {
            GameData.Close();
        }
    }
}
