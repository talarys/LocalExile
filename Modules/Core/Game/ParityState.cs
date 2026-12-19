// The parity suite's combat state (tests/parity/templates: "state": {"charges": [...], "flasks": true, "buffs": [...]}): what the
// build is compared in, the same in Path of Building and on the server. The offline commands (character-stats, hit-taken,
// hit-dealt) put the state in place through the game's own paths, and hit-dealt keeps it there for the whole run.
//   charges: frenzy, power, endurance, each at its maximum: a "to maximum" charge grant through the charge session (the
//            session's step takes it as it takes any gain); kept up by granting again before the charges' duration runs out.
//   flasks:  every flask of the flask bar, used through the flask-use handler (UseFlask, the C->S 0x70 handler) after the
//            game's own refill of its charges; a utility flask is used again as its effect ends. A life or mana flask is
//            refused while the pools are full (the game's rule, and hit-dealt keeps them full): noted, not forced.
//   buffs:   onslaught (the timed Onslaught of a kill, an hour long).
using System.Text.Json;
using GameServer.Core.World;

public static partial class Game
{
    sealed record ParityCombatState(string[]? Charges, bool Flasks, string[]? Buffs, string? Spectre = null);

    sealed class ParityHeld(ParityCombatState state)
    {
        public readonly ParityCombatState State = state;
        public readonly List<string> Notes = [];
        public readonly HashSet<uint> NoEffect = [];
        public bool Busy;
    }

    static readonly Store<Player, ParityHeld> ParityStates = new();

    /// <summary>The monster the build's Raise Spectre raises (its "spectre": the monster's metadata id), or null: hit-dealt
    /// raises it from that monster's corpse, as the game raises a spectre from the corpse a player stands by.</summary>
    internal static string? ParitySpectre(Player player) => player.ParityState is { } json
        ? JsonSerializer.Deserialize<ParityCombatState>(json, new JsonSerializerOptions { PropertyNameCaseInsensitive = true })?.Spectre
        : null;
    const double ParityBuffSeconds = 3600;
    const double ParityRefreshSeconds = 3;

    /// <summary>Puts the state the parity suite names (<paramref name="json"/>) on the offline player and returns what could not
    /// be applied (null: all of it). Run after PrepareCharacter; in hit-dealt, after the area's first frame.</summary>
    internal static async Task<string?> ApplyParityState(Player player, string json, bool firstFrame = false)
    {
        if (firstFrame) await AreaDelay(player, TickSeconds);   // the area's first frame sets its time (hit-dealt has had it)
        var state = JsonSerializer.Deserialize<ParityCombatState>(json, new JsonSerializerOptions { PropertyNameCaseInsensitive = true })
            ?? new ParityCombatState(null, false, null);
        var held = new ParityHeld(state);
        ParityStates.AddOrUpdate(player, held);
        if (player.PlayerLife == 0) player.PlayerLife = player.PlayerMaxLife;
        _ = CharacterPlayerStats(player);   // the charge limits are read when the stats are worked out
        foreach (string buff in state.Buffs ?? [])
        {
            if (buff.Equals("onslaught", StringComparison.OrdinalIgnoreCase))
            {
                if (ItemsFor(player).Onslaught is null) { held.Notes.Add("onslaught: the game has no Onslaught buff row"); continue; }
                KillOnslaughtOf(player).Gain(AreaTime(player), ParityBuffSeconds);
                MarkPlayerStats(player, PlayerStatStep.Onslaught);
                KillOnslaughtPresentation(player);
            }
            else held.Notes.Add($"buff {buff}: not known to the parity state");
        }
        if (state.Flasks) await ParityFlasks(player, held, first: true);
        ParityCharges(player, held, first: true);
        if (firstFrame) { await AreaDelay(player, TickSeconds); await AreaDelay(player, TickSeconds); }   // the frames' stat phases take it in
        _ = CharacterPlayerStats(player);
        return held.Notes.Count == 0 ? null : string.Join("; ", held.Notes);
    }

    /// <summary>Hit-dealt's frames: keeps the charges and the flasks of the state up (nothing without a state).</summary>
    internal static async Task HoldParityState(Player player)
    {
        if (!ParityStates.TryGetValue(player, out var held) || held.Busy) return;
        held.Busy = true;
        try
        {
            ParityCharges(player, held, first: false);
            if (held.State.Flasks) await ParityFlasks(player, held, first: false);
        }
        finally { held.Busy = false; }
    }

    static void ParityCharges(Player player, ParityHeld held, bool first)
    {
        if (held.State.Charges is not { Length: > 0 } wanted) return;
        var session = ChargesOf(player);
        double now = ResourceEffectsTime(player);
        bool grant = false;
        foreach (string name in wanted)
        {
            var type = Charges.Types.FirstOrDefault(t => Charges.Name(t).Equals(name, StringComparison.OrdinalIgnoreCase), (ChargeType)(-1));
            if (type == (ChargeType)(-1)) { if (first) held.Notes.Add($"charge {name}: not a charge type"); continue; }
            int max = session.Limits(type).Maximum;
            if (max <= 0) { if (first) held.Notes.Add($"{name} charges: the character's maximum is {max}"); continue; }
            if (session.State.Held(type) >= max && session.State.Remaining(type, now) >= ParityRefreshSeconds) continue;
            session.Enqueue(new ChargeEvent.Grant(type, max, "parity state") { ToMaximum = true });
            grant = true;
        }
        if (!grant) return;
        // The charge ticker's step (StepCharges), with no ticker: the grant is rolled, timed and counted.
        var final = CharacterPlayerStats(player);
        var weapon = WeaponProfileFor(player);
        using (ProjectileMutation(player))
        {
            double at = ProjectileWorldTime(player);
            var step = session.Step(at, key => final.GetValueOrDefault(key), () => weapon, alive: player.PlayerLife > 0, moving: false,
                inTown: InTown(player), new Random(1));
            ChargeSideEffectsLocked(player, session, at);
            if (step.CountsChanged)
            {
                player.Pools = PoolsFor(player, player.Pools.Level);
                player.ApplyMovementSpeed();
            }
        }
        InvalidatePlayerStatSources(player);
    }

    static async Task ParityFlasks(Player player, ParityHeld held, bool first)
    {
        var items = ItemsOf(player);
        var bar = items.Items(PlayerInventories.Flask).OrderBy(f => f.X).ToList();
        if (first && bar.Count == 0) held.Notes.Add("flasks: none in the flask bar");
        foreach (var flask in bar)
        {
            if (held.NoEffect.Contains(flask.Id)) continue;
            double now = AreaTime(player);
            if (player.UtilityFlaskEffects.Of(flask.Id) is { } running && running.Ends - now > 0.5) continue;
            string name = ItemsFor(player).ByHash(flask.Item.TypeHash)?.Name ?? $"flask {flask.X}";
            FillFlasks(items, int.MaxValue, saveNow: false, ItemsFor(player));
            await UseFlask(player, flask.X);
            if (player.UtilityFlaskEffects.Of(flask.Id) is not null) continue;
            held.NoEffect.Add(flask.Id);
            held.Notes.Add($"flask {flask.X} ({name}): used, no utility effect started (a life or mana flask is refused with full pools)");
        }
    }
}
