using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace PobHeadless;

// Runs Path of Building (evryBuild) headless. Two modes:
//   --pob <dir> --build <xml> --out <json>                         calculate a build and write its character sheet numbers
//   --pob <dir> --import-db <characters.db> --character <name> --save-xml <xml> [--account <name>]
//                                                                  read a character through the LocalExile exporter and save it as build XML
internal static class Program
{
    private static int Main(string[] args)
    {
        try
        {
            var options = Options.Parse(args);
            using var lua = Boot(options);
            if (options.Build is not null) RunBuild(lua, options);
            else ImportCharacter(lua, options);
            return 0;
        }
        catch (UsageException e)
        {
            Console.Error.WriteLine($"PobHeadless: {e.Message}");
            Console.Error.WriteLine("usage: PobHeadless --pob <evryBuild> --build <xml> --out <json> [--scripts <dir>] [--support <dir>]");
            Console.Error.WriteLine("       PobHeadless --pob <evryBuild> --import-db <characters.db> --character <name> --save-xml <xml> [--account <name>]");
            return 2;
        }
        catch (Exception e)
        {
            Console.Error.WriteLine($"PobHeadless failed: {e.Message}");
            return 1;
        }
    }

    private static LuaHost Boot(Options options)
    {
        string pob = options.PobDirectory;
        if (!File.Exists(Path.Combine(pob, "lua51.dll"))) throw new UsageException($"lua51.dll not found in {pob}.");
        if (!File.Exists(Path.Combine(options.Support, "HeadlessWrapper.lua")))
            throw new UsageException($"HeadlessWrapper.lua not found in {options.Support}; run tests/parity/pob/fetch-support.sh.");

        Directory.SetCurrentDirectory(pob);
        LuaHost lua = LuaHost.Open(pob);
        lua.SetGlobal("EB_POB", pob);
        lua.SetGlobal("EB_SUPPORT", options.Support);
        lua.RunFile(Path.Combine(options.Scripts, "bootstrap.lua"));
        lua.RunFile(Path.Combine(options.Support, "HeadlessWrapper.lua"));
        return lua;
    }

    private static void RunBuild(LuaHost lua, Options options)
    {
        lua.SetGlobal("EB_BUILD_XML", options.Build!);
        lua.SetGlobal("EB_OUT", options.Out!);
        lua.RunFile(Path.Combine(options.Scripts, "dump.lua"));
        Console.WriteLine($"wrote {options.Out}");
    }

    private static void ImportCharacter(LuaHost lua, Options options)
    {
        string database = options.ImportDb!;
        string dataFolder = Path.GetDirectoryName(database)!;
        string exporter = Path.Combine(options.PobDirectory, "LocalExile", "evryBuild.Export.exe");
        if (!File.Exists(exporter)) throw new UsageException($"exporter not found at {exporter}.");

        JsonNode inspect = Exporter(exporter, new { operation = "inspect", database, dataFolder, account = options.Account })
            ?? throw new InvalidOperationException("exporter returned no inspect reply");
        string account = options.Account ?? SingleAccount(inspect);
        JsonNode reply = Exporter(exporter, new { operation = "import", database, dataFolder, account, name = options.Character })
            ?? throw new InvalidOperationException("exporter returned no import reply");

        string characterJson = Path.Combine(Path.GetTempPath(), $"pobheadless-{Guid.NewGuid():N}.json");
        File.WriteAllText(characterJson, reply["character"]!.ToJsonString());
        try
        {
            string saveXml = options.SaveXml!;
            Directory.CreateDirectory(Path.GetDirectoryName(saveXml)!);
            lua.SetGlobal("EB_CHARACTER_JSON", characterJson);
            lua.SetGlobal("EB_SAVE_XML", saveXml);
            lua.RunFile(Path.Combine(options.Scripts, "import.lua"));
            Console.WriteLine($"saved {saveXml}");
        }
        finally
        {
            File.Delete(characterJson);
        }
    }

    private static string SingleAccount(JsonNode inspect)
    {
        var accounts = inspect["accounts"]!.AsArray().Select(a => a!.GetValue<string>()).ToList();
        if (accounts.Count == 1) return accounts[0];
        throw new UsageException($"database has {accounts.Count} accounts; pass --account (one of: {string.Join(", ", accounts)}).");
    }

    private static JsonNode? Exporter(string exporter, object request)
    {
        var start = new ProcessStartInfo(exporter)
        {
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
            CreateNoWindow = true,
        };
        using var process = Process.Start(start) ?? throw new InvalidOperationException("cannot start exporter");
        process.StandardInput.Write(JsonSerializer.Serialize(request));
        process.StandardInput.Close();
        string stdout = process.StandardOutput.ReadToEnd();
        process.WaitForExit();
        JsonNode? reply = JsonNode.Parse(stdout);
        if (reply?["ok"]?.GetValue<bool>() != true)
            throw new InvalidOperationException($"exporter: {reply?["error"]?.ToString() ?? stdout.Trim()}");
        return reply;
    }
}

internal sealed class UsageException(string message) : Exception(message);

internal sealed class Options
{
    public string PobDirectory { get; private init; } = "";
    public string? Build { get; private init; }
    public string? Out { get; private init; }
    public string? ImportDb { get; private init; }
    public string? Character { get; private init; }
    public string? SaveXml { get; private init; }
    public string? Account { get; private init; }
    public string Scripts { get; private init; } = "";
    public string Support { get; private init; } = "";

    public static Options Parse(string[] args)
    {
        var values = new Dictionary<string, string>();
        for (int i = 0; i < args.Length; i += 2)
        {
            if (!args[i].StartsWith("--") || i + 1 >= args.Length) throw new UsageException($"bad argument '{args[i]}'.");
            values[args[i][2..]] = args[i + 1];
        }

        string? pob = values.GetValueOrDefault("pob");
        if (pob is null) throw new UsageException("--pob is required.");
        string scripts = Path.GetFullPath(values.GetValueOrDefault("scripts") ?? FindScripts());
        var options = new Options
        {
            PobDirectory = Path.GetFullPath(pob),
            Build = Full(values, "build"),
            Out = Full(values, "out"),
            ImportDb = Full(values, "import-db"),
            Character = values.GetValueOrDefault("character"),
            SaveXml = Full(values, "save-xml"),
            Account = values.GetValueOrDefault("account"),
            Scripts = scripts,
            Support = Path.GetFullPath(values.GetValueOrDefault("support") ?? Path.Combine(scripts, "support")),
        };
        bool runMode = options.Build is not null || options.Out is not null;
        bool importMode = options.ImportDb is not null || options.Character is not null || options.SaveXml is not null;
        if (runMode == importMode) throw new UsageException("give either --build/--out or --import-db/--character/--save-xml.");
        if (runMode && (options.Build is null || options.Out is null)) throw new UsageException("--build and --out are both required.");
        if (importMode && (options.ImportDb is null || options.Character is null || options.SaveXml is null))
            throw new UsageException("--import-db, --character and --save-xml are all required.");
        return options;
    }

    // Paths are made absolute before the runner changes the working directory to the evryBuild folder.
    private static string? Full(Dictionary<string, string> values, string key) =>
        values.TryGetValue(key, out string? value) ? Path.GetFullPath(value) : null;

    private static string FindScripts()
    {
        for (var dir = new DirectoryInfo(Directory.GetCurrentDirectory()); dir is not null; dir = dir.Parent)
        {
            string candidate = Path.Combine(dir.FullName, "tests", "parity", "pob");
            if (File.Exists(Path.Combine(candidate, "dump.lua"))) return candidate;
        }
        throw new UsageException("cannot find tests/parity/pob from the current directory; pass --scripts.");
    }
}
