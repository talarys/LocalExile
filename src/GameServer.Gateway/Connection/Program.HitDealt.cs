using System.Diagnostics;
using AccountCharacter = GameServer.Core.Accounts.Character;
using GameServer.Core;
using GameServer.Storage;

/// <summary>
/// `hit-dealt [--area <id>] [--n N] [--seed S] <name> ...`: the damage a saved character deals with its main skill (its first
/// active gem skill) to a plain target (the game's Target Dummy with no resistances, armour or evasion), from the game's own
/// skill-use entry (Game.OnUseObject, the C->S 0x24 handler) with no client or socket. The player's area runs its frames in
/// fast-forward (AreaFrames.AttachOffline), so the skill's walk-up, swing and hit take their game time in frames with no
/// wall-clock wait. N uses (default 1000), a fixed seed (default 1). One JSON line per character.
/// </summary>
public partial class Program
{
    static int HitDealtCommand(string[] args) => OfflineCharacterCommand("hit-dealt", args, HitDealtOf);

    static object HitDealtOf(SqliteAccountStore store, AccountCharacter character, ushort area, int n, int seed)
    {
        var player = OfflinePlayerOf(store, character, area, seed);
        Logic.PrepareCharacter(player, character.Level);
        player.PlayerLife = player.PlayerMaxLife;
        LoadParityState(player);   // applied by the game's run, after the area's first frame
        var frames = player.Frames;
        long started = Stopwatch.GetTimestamp();
        // A player the server drives (DriveByServer): it counts as connected, so its updates run as a client's player's do
        // (Righteous Fire's burning, the damage auras, the ailments' ticks on the target, its minions and charges).
        DriveByServer(player, $"hit-dealt:{character.Name}");
        frames.AttachOffline(player);
        object run;
        try
        {
            run = frames.Run(() =>
                {
                    Logic.ResumePlayerUpdates(player);
                    return Logic.OfflineHitDealt(player, n) ?? throw new InvalidOperationException("the game module has no hit-dealt run");
                })
                .GetAwaiter().GetResult();
        }
        finally
        {
            frames.Detach(player);
        }
        return new
        {
            character = character.Name,
            area = AreaTransitionCatalog.IdOf(area),
            level = character.Level,
            @class = character.Class.ToString(),
            seed,
            wallMs = (long)Stopwatch.GetElapsedTime(started).TotalMilliseconds,
            run,
        };
    }
}
