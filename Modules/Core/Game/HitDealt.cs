// Offline damage-dealt run (the Gateway's `hit-dealt` command): the player's main skill used on a plain target through the
// game's own skill-use entry (OnUseObject, the C->S 0x24 handler), in fast-forward area frames, on a player with no connection.
using GameServer.Core;
using GameServer.Core.World;
using GameServer.Core.Protocol.Instance;

public static partial class Game
{
    /// <summary>The game's Target Dummy, the target of an offline damage-dealt run.</summary>
    const string OfflineTargetId = "Metadata/Monsters/Dummy/Dummy";

    /// <summary>The level of the offline target (the parity suite sets the same enemy level in Path of Building).</summary>
    public const int OfflineTargetLevel = 1;

    /// <summary>Uses the player's main skill (its first active gem skill) <paramref name="n"/> times on the game's Target Dummy
    /// with no resistances, armour or evasion, held where it stands and unable to die, through OnUseObject as a client's
    /// 0x24 does. A use the game refuses (the attack time not yet passed) is sent again on the next frame, as a held button
    /// sends it. Life and mana are refilled before each use so the run measures the hit alone. Runs in the player's area
    /// frames (AreaFrames.AttachOffline), whose waits complete in fast-forward. Returns the result for the command's JSON.</summary>
    internal static async Task<object> OfflineHitDealtRun(Player player, int n)
    {
        // The first frame sets the area's frame time (AreaFrames.Time): from then on every time read is a frame's.
        await AreaDelay(player, TickSeconds);
        EnsureMonsterCatalog();
        var dummy = Monsters.Find(OfflineTargetId) ?? throw new InvalidOperationException($"no {OfflineTargetId}");
        var skill = GemSkillEffects(player).FirstOrDefault();
        if (skill.Name is null) return new { error = "no active skill gem" };

        // Zero defences: offset the dummy's own base values, as the target-dummy mod's plain profile does.
        const int level = OfflineTargetLevel;
        var stats = new List<(uint Key, int Value)>();
        void Zero(uint stat, int? own) { if (own is int v && v != 0) stats.Add((stat, -v)); }
        Zero(Stat.BaseFireDamageResistancePct, Monsters.BaseResistance(dummy, level, DamageType.Fire));
        Zero(Stat.BaseColdDamageResistancePct, Monsters.BaseResistance(dummy, level, DamageType.Cold));
        Zero(Stat.BaseLightningDamageResistancePct, Monsters.BaseResistance(dummy, level, DamageType.Lightning));
        Zero(Stat.BaseChaosDamageResistancePct, Monsters.BaseResistance(dummy, level, DamageType.Chaos));
        Zero(Stat.BasePhysicalDamageReductionRating, Monsters.BaseArmour(dummy, level));
        Zero(Stat.BaseEvasionRating, Monsters.BaseEvasion(dummy, level));

        double start = AreaTime(player);
        var here = player.Walk.Position(start);
        uint id = await SpawnMonster(player, dummy, level, MonsterRarity.Normal, here.X + 6, here.Y, extraStats: stats, alone: true);
        var m = player.Area.Monsters[id];
        m.CannotDie = true;
        m.Aggro = false;
        m.ScriptHeld = true;
        m.BusyUntil = double.MaxValue;
        m.LastTarget = null;
        var at = m.Walk.Position(start);
        m.Walk.Order(at.X, at.Y, start);

        var damages = new List<int>();
        int crits = 0, physical = 0, fire = 0, cold = 0, lightning = 0, chaos = 0;
        using var hits = GameEvents.MonsterHitDealt.Add("Game", hit =>
        {
            if (!ReferenceEquals(hit.Target, m) || !ReferenceEquals(hit.Player, player)) return;
            damages.Add(hit.Damage);
            if (hit.Critical) crits++;
            physical += hit.Physical; fire += hit.Fire; cold += hit.Cold; lightning += hit.Lightning; chaos += hit.Chaos;
        });

        // An attack is paced by the game: a use before the attack time has passed is refused (Attack/CastOn), and the run
        // sends it again on the next frame, as a held button does. A spell is not: the game accepts each cast as it comes and
        // leaves the cast time to the client, so the run casts again once the last cast has hit (or after two seconds).
        bool attack = SkillsFor(player).IsAttack(skill.Effect);
        int uses = 0, refused = 0;
        double first = double.NaN, last = double.NaN;
        ushort sequence = 0;
        while (uses < n)
        {
            player.PlayerLife = player.PlayerMaxLife;
            player.PlayerMana = (uint)Math.Max(0, (int)player.Pools.Mana);
            m.Life = m.MaxLife;
            int before = player.ActionCount;
            double now = AreaTime(player);
            await OnUseObject(player, new(id, skill.Id, sequence++, 0), now);
            if (player.ActionCount == before)
            {
                if (++refused > 50 * n + 1000) return new { error = "the game refused the skill use", skill = skill.Name, uses };
                await AreaDelay(player, TickSeconds);
                continue;
            }
            if (double.IsNaN(first)) first = now;
            last = now;
            uses++;
            if (!attack)
                for (double until = AreaTime(player) + 2; damages.Count < uses && AreaTime(player) < until;)
                    await AreaDelay(player, TickSeconds);
        }
        // The last use's hit, or a projectile still in flight, lands within a few seconds.
        await AreaDelay(player, 3);

        int landed = damages.Count;
        double total = damages.Sum(d => (double)d);
        double mean = landed == 0 ? 0 : total / landed;
        double variance = landed < 2 ? 0 : damages.Sum(d => (d - mean) * (d - mean)) / (landed - 1);
        return new
        {
            skill = skill.Name,
            skillLevel = skill.Level,
            target = new { dummy.Id, level },
            uses,
            hits = landed,
            crits,
            avgHit = Math.Round(mean, 2),
            stdHit = Math.Round(Math.Sqrt(variance), 2),
            minHit = landed == 0 ? 0 : damages.Min(),
            maxHit = landed == 0 ? 0 : damages.Max(),
            avgByType = landed == 0 ? null : new
            {
                Physical = Math.Round((double)physical / landed, 2),
                Fire = Math.Round((double)fire / landed, 2),
                Cold = Math.Round((double)cold / landed, 2),
                Lightning = Math.Round((double)lightning / landed, 2),
                Chaos = Math.Round((double)chaos / landed, 2),
            },
            // Uses per second of game time, from the first accepted use to the last, over the uses between them: only for an
            // attack, which the game paces (a spell's pace is the client's).
            pacedBy = attack ? "game" : "client",
            usesPerSecond = !attack || uses < 2 || last <= first ? (double?)null : Math.Round((uses - 1) / (last - first), 4),
            gameSeconds = Math.Round(AreaTime(player) - start, 2),
        };
    }
}
