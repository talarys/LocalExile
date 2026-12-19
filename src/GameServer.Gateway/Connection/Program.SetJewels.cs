using System.Text.Json;
using System.Text.Json.Nodes;
using GameServer.Core.Protocol.Instance;
using GameServer.Storage;

/// <summary>
/// `set-jewels --batch <file>`: puts passive tree jewels into saved characters' sockets, through the game's own socket rules
/// (GameLogic.OfflineSocketJewel: PassiveJewelRefusal, then the PassiveJewels inventory, which saves). The parity suite's export
/// skips passive tree jewels (evryBuild's exporter); this puts them in place afterwards, after set-ascendancy. The socket's
/// passive node must already be allocated by the character.
/// The file is JSON: [{"character": "PName", "jewels": [{"node": 26725, "spec": {...}}, ...]}], each jewel one of
///   "spec": an item spec as /item_give takes it (ItemCrafter.Spec: base, rarity, mods by Id with values, or unique, ...);
///           give every mod's "values" (a value not given is rolled, with a fixed seed);
///   "timeless": {"name": "Lethal Pride", "seed": 10000, "conqueror": 1};
///   "escape": "Heart of the Warrior" (Impossible Escape with that keystone).
/// One JSON line per character: {character, jewels: [{node, item, error}]}. A jewel that cannot be created or is refused is
/// reported with its reason and does not stop the others; an unknown character is an error line.
/// </summary>
public partial class Program
{
    static int SetJewelsCommand(string[] args)
    {
        if (args is not ["--batch", var file] || !File.Exists(file))
        {
            Console.Error.WriteLine("[gateway] usage: set-jewels --batch <json file>");
            return 1;
        }
        JsonArray? batch;
        try { batch = JsonNode.Parse(File.ReadAllText(file)) as JsonArray; }
        catch (JsonException e) { Console.Error.WriteLine($"[gateway] set-jewels: {e.Message}"); return 1; }
        if (batch is null) { Console.Error.WriteLine("[gateway] set-jewels: the file is not a JSON list"); return 1; }
        var stdout = Console.Out;
        if (!OpenOfflineWorld(stdout)) return 1;
        try
        {
            var store = new SqliteAccountStore(Saves.Db);
            var uniques = new UniqueCatalog(Items, "data", Rolls);
            foreach (var entry in batch)
            {
                string name = entry?["character"]?.GetValue<string>() ?? "";
                var lines = new List<object>();
                string? error = null;
                var log = Console.Out;
                Console.SetOut(TextWriter.Null);   // the game's rules log what they load
                try
                {
                    if (store.FindCharacter(name) is not { } character) error = $"no character {name}";
                    else
                    {
                        var player = OfflinePlayerOf(store, character, CharacterStatsTown);
                        Logic.PrepareCharacter(player, character.Level);
                        foreach (var jewel in entry!["jewels"]?.AsArray() ?? [])
                            lines.Add(SetJewel(player, uniques, jewel!));
                    }
                }
                catch (Exception e) when (e is not OutOfMemoryException)
                {
                    error = e.Message;
                }
                finally
                {
                    Console.SetOut(log);
                }
                Console.WriteLine(JsonSerializer.Serialize(new { character = name, error, jewels = lines }));
            }
            return 0;
        }
        finally
        {
            GameData.Close();
        }
    }

    /// <summary>One jewel: created from its description, then socketed. The report line is {node, item, error}.</summary>
    static object SetJewel(Player player, UniqueCatalog uniques, JsonNode jewel)
    {
        int node = jewel["node"]?.GetValue<int>() ?? 0;
        Item? made = null;
        string? error = null;
        try
        {
            if (jewel["spec"] is { } spec)
                made = ItemCrafter.Build(Items, Rolls, uniques, spec.ToJsonString(), 100, new Random(1), out error);
            else if (jewel["timeless"] is { } timeless)
            {
                string timelessName = timeless["name"]?.GetValue<string>() ?? "";
                made = TimelessJewelCatalog.Create(Items, timelessName, timeless["seed"]?.GetValue<int>(),
                    timeless["conqueror"]?.GetValue<int>(), random: new Random(1));
                if (made is null) error = $"no timeless jewel {timelessName} with that seed or conqueror";
            }
            else if (jewel["escape"]?.GetValue<string>() is { } keystone)
            {
                made = ImpossibleEscapeCatalogue.Create(Items, keystone);
                if (made is null) error = $"no Impossible Escape keystone {keystone}";
            }
            else error = "the jewel has no spec, timeless or escape";
        }
        catch (Exception e) when (e is not OutOfMemoryException)
        {
            error = e.Message;
        }
        if (made is null) return new { node, item = (string?)null, error };
        string? refused = Logic.OfflineSocketJewel(player, (ushort)node, made);
        return new { node, item = Items.ByHash(made.TypeHash)?.Name, error = refused };
    }
}
