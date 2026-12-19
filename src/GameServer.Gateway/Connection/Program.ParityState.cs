using System.Text.Json;
using GameServer.Core;

/// <summary>The combat state of a parity build (tests/parity/templates "state": charges, flasks, buffs), kept on the offline
/// player: the file PARITY_STATE_FILE names (written by tests/parity/run.py) maps a character's name to its state. The game
/// module puts it in place (Modules/Core/Game/ParityState.cs): character-stats and hit-taken here, hit-dealt in its frames.</summary>
public sealed partial class Player
{
    /// <summary>The offline player's parity state as JSON; null for none.</summary>
    public string? ParityState { get; set; }
}

public partial class Program
{
    /// <summary>Gives the offline player its state from PARITY_STATE_FILE (none when the file or the character's entry is
    /// missing).</summary>
    static void LoadParityState(Player player)
    {
        if (Environment.GetEnvironmentVariable("PARITY_STATE_FILE") is not { Length: > 0 } path || !File.Exists(path)) return;
        using var doc = JsonDocument.Parse(File.ReadAllText(path));
        if (doc.RootElement.TryGetProperty(player.Character.Name ?? "", out var state)) player.ParityState = state.GetRawText();
    }

    /// <summary>For the offline commands with no frames (character-stats, hit-taken): loads the player's state, applies it and
    /// runs <paramref name="measure"/> with it in place. A state with flasks needs the area's frames (a flask is used through
    /// the game's use handler, which waits on them), so then both run inside them, as hit-dealt's run does. Returns what could
    /// not be applied (null: all of it, or no state).</summary>
    static string? WithParityState(Player player, Action measure)
    {
        LoadParityState(player);
        if (player.ParityState is null) { measure(); return null; }
        if (!(JsonDocument.Parse(player.ParityState).RootElement.TryGetProperty("flasks", out var flasks) && flasks.ValueKind == JsonValueKind.True))
        {
            string? notes = Logic.OfflineParityState(player, inFrames: false)?.GetAwaiter().GetResult();
            measure();
            return notes;
        }
        var frames = player.Frames;
        DriveByServer(player, $"parity-state:{player.Character.Name}");
        frames.AttachOffline(player);
        try
        {
            return frames.Run(async () =>
            {
                Logic.ResumePlayerUpdates(player);
                string? notes = await (Logic.OfflineParityState(player, inFrames: true) ?? Task.FromResult<string?>(null));
                measure();
                return notes;
            }).GetAwaiter().GetResult();
        }
        finally
        {
            frames.Detach(player);
        }
    }
}
