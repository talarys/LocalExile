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
        // Every frame the run waits: full life and mana for the player (Righteous Fire burns its owner, a skill costs mana)
        // and full life for the target, so neither ends the run's skill.
        async Task Step()
        {
            player.PlayerLife = player.PlayerMaxLife;
            player.PlayerMana = (uint)Math.Max(0, (int)player.Pools.Mana);
            m.Life = m.MaxLife;
            await AreaDelay(player, TickSeconds);
        }
        async Task Wait(double seconds) { for (double until = AreaTime(player) + seconds; AreaTime(player) < until;) await Step(); }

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
        // The skill's own damage over time on the target (a tick with no ailment's source: Righteous Fire's burning, Vortex's
        // ground), apart from the hits and the ailments.
        var dot = new SkillDotTally();
        using var ticks = GameEvents.MonsterDamageOverTime.Add("Game", tick =>
        {
            if (ReferenceEquals(tick.Target, m) && ReferenceEquals(tick.Player, player) && tick.Source.Kind == "dot")
                dot.Add(tick.Now, tick.Damage);
        });
        // Just before each hit's damage is worked out: what the hits before it left on the target, then a clean target, so
        // each hit is measured alone (not raised by an earlier hit's shock or by modifiers that count the target's
        // ailments). Here and not between uses: a projectile can still be in flight when the next use starts.
        var ailments = new AilmentTally();
        int read = 0;
        using var clean = GameEvents.OutgoingDamage.Add("Game", (who, _, target, packet) =>
        {
            if (!ReferenceEquals(target, m) || !ReferenceEquals(who, player)) return packet;
            double at = AreaTime(player);
            if (damages.Count > read) { ailments.Read(m, at, damages.Count - read); read = damages.Count; }
            ClearAilments(m, at);
            return packet;
        });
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
                await Step();
                continue;
            }
            if (double.IsNaN(first)) first = now;
            last = now;
            uses++;
            if (!attack)
                for (double until = AreaTime(player) + 2; damages.Count < uses && AreaTime(player) < until;)
                    await Step();
            // A skill that deals no hit but damage over time (Righteous Fire) is used once: a second use can end it.
            if (uses == 1 && damages.Count == 0 && dot.Ticks > 0)
            {
                for (double until = AreaTime(player) + 3; damages.Count == 0 && AreaTime(player) < until;)
                    await Step();
                if (damages.Count == 0) break;
            }
        }
        // The last use's hit, or a projectile still in flight, lands within a few seconds; then what it left on the target.
        for (double until = AreaTime(player) + 3; damages.Count < uses && AreaTime(player) < until;)
            await Step();
        await Step();
        if (damages.Count > read) ailments.Read(m, AreaTime(player), damages.Count - read);
        await Wait(3);
        // The hits are counted: the damage-over-time use below is not one of the uses.
        hits.Dispose();
        clean.Dispose();
        var skillDot = dot.Ticks == 0 ? null : await MeasureSkillDot(player, id, skill.Id, sequence, dot, Step);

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
            ailments = ailments.Result(),
            skillDot,
            pacedBy = attack ? "game" : "client",
            usesPerSecond = !attack || uses < 2 || last <= first ? (double?)null : Math.Round((uses - 1) / (last - first), 4),
            gameSeconds = Math.Round(AreaTime(player) - start, 2),
        };
    }

    /// <summary>Takes the player's ailments off the target: ignites, bleeds, poisons, Decay, chill, freeze, shock and the
    /// rule-defined kinds (scorch, brittle, sap and others).</summary>
    static void ClearAilments(SpawnedMonster m, double now)
    {
        m.Ignites.Clear();
        m.Bleeds.Clear();
        m.Poisons.Clear();
        m.Decay.Clear();
        m.RuleAilments.Clear();
        foreach (var kind in Enum.GetValues<MonsterElementalAilments.Kind>()) m.Ailments.RemoveActive(kind, now);
    }

    /// <summary>One instance of the skill's own damage over time on the target, after the uses: one that still burns
    /// (Righteous Fire, no duration) over <see cref="SkillDotWindow"/> seconds; else the skill used once more on a target
    /// its earlier uses no longer burn, over that use's ticks, until they stop (its duration) or the window ends.</summary>
    static async Task<object> MeasureSkillDot(Player player, uint id, ushort skillId, ushort sequence, SkillDotTally dot,
        Func<Task> Step)
    {
        // Wait for the earlier uses' damage over time to end; one that does not end within the window is a lasting one.
        double quietFrom = AreaTime(player);
        int before = dot.Ticks;
        for (double until = quietFrom + SkillDotWindow; AreaTime(player) < until;)
        {
            await Step();
            if (dot.Ticks != before) { before = dot.Ticks; quietFrom = AreaTime(player); }
            else if (AreaTime(player) - quietFrom >= SkillDotQuiet) break;
        }
        bool lasting = AreaTime(player) - quietFrom < SkillDotQuiet;
        dot.Restart();
        if (lasting)
        {
            for (double until = AreaTime(player) + SkillDotWindow; AreaTime(player) < until;) await Step();
            return dot.Result(lasting: true);
        }
        int actions = player.ActionCount;
        for (int tries = 0; player.ActionCount == actions && tries < 200; tries++)
        {
            await OnUseObject(player, new(id, skillId, sequence++, 0), AreaTime(player));
            if (player.ActionCount == actions) await Step();
        }
        if (player.ActionCount == actions) return new { error = "the game refused the skill use" };
        bool ended = false;
        for (double until = AreaTime(player) + SkillDotWindow; AreaTime(player) < until && !ended;)
        {
            await Step();
            ended = dot.Ticks > 0 && AreaTime(player) - dot.Last >= SkillDotQuiet;
        }
        // Still burning when the window closed: one that lasts after all, measured over the window.
        return dot.Result(lasting: !ended && dot.Ticks > 0);
    }

    /// <summary>The longest a skill damage-over-time measurement runs, in game seconds.</summary>
    const double SkillDotWindow = 10;

    /// <summary>Game seconds with no tick after which a skill's damage over time has ended.</summary>
    const double SkillDotQuiet = 1;

    /// <summary>The skill's own damage-over-time ticks on the target: their damage and when they landed.</summary>
    sealed class SkillDotTally
    {
        public int Ticks;
        public double First = double.NaN, Last = double.NaN;
        double total;

        public void Add(double now, int damage)
        {
            if (Ticks == 0) First = now;
            Ticks++;
            Last = now;
            total += damage;
        }

        public void Restart() { Ticks = 0; First = Last = double.NaN; total = 0; }

        /// <summary>Damage per second over the ticks' span, and the span as the duration unless the damage over time outlasted
        /// the window. A tick deals the damage of the time since the one before it, so the span is the ticks' count times their
        /// mean interval: every frame for a burning radius, every few frames for a ground.</summary>
        public object Result(bool lasting)
        {
            if (Ticks == 0) return new { ticks = 0, dps = 0.0, seconds = (double?)null, lasting };
            double span = Ticks < 2 ? TickSeconds : (Last - First) * Ticks / (Ticks - 1);
            return new { ticks = Ticks, dps = Math.Round(total / span, 2), seconds = lasting ? (double?)null : Math.Round(span, 3), lasting };
        }
    }

    /// <summary>The ailments the hits of an offline damage-dealt run left on the target, read before the next hit clears
    /// them: how many readings found each, and the instances' own magnitude, damage per second and duration. A reading
    /// covers the hits that landed since the last one, normally one (several for a skill that hits several times).</summary>
    sealed class AilmentTally
    {
        public int Samples;
        int hits, ignited, bleeding, poisoned, shocked, chilled, frozen, poisonStacks;
        double igniteDps, igniteSeconds, bleedDps, bleedSeconds, poisonDps, poisonSeconds, shock, chill;
        // Sums of squares of the damage per second, for its standard deviation.
        double igniteDps2, bleedDps2, poisonDps2;

        public void Read(SpawnedMonster m, double now, int hitsCovered)
        {
            Samples++;
            hits += hitsCovered;
            var ignite = m.Ignites.Running(now);
            if (ignite.Count > 0)
            {
                ignited++;
                igniteDps += ignite.StrongestPerSecond;
                igniteDps2 += ignite.StrongestPerSecond * ignite.StrongestPerSecond;
                igniteSeconds += ignite.StrongestSeconds;
            }
            var bleed = m.Bleeds.Running(now);
            if (bleed.Count > 0)
            {
                bleeding++;
                bleedDps += bleed.StrongestPerSecond;
                bleedDps2 += bleed.StrongestPerSecond * bleed.StrongestPerSecond;
                bleedSeconds += bleed.StrongestSeconds;
            }
            var poison = m.Poisons.Running(now);
            if (poison.Count > 0)
            {
                poisoned++;
                poisonStacks += poison.Count;
                poisonDps += poison.PerSecond;
                // Each stack's own damage is not kept apart: the reading's mean per stack stands for its stacks.
                poisonDps2 += poison.PerSecond * poison.PerSecond / poison.Count;
                poisonSeconds += poison.MeanSeconds * poison.Count;
            }
            double s = m.Ailments.Magnitude(MonsterElementalAilments.Kind.Shock, now);
            if (s > 0) { shocked++; shock += s; }
            double c = m.Ailments.Magnitude(MonsterElementalAilments.Kind.Chill, now);
            if (c > 0) { chilled++; chill += c; }
            if (m.Ailments.Magnitude(MonsterElementalAilments.Kind.Freeze, now) > 0) frozen++;
        }

        // Each kind: the share of uses that applied it (%) and, over those uses, the mean of what they applied.
        public object Result()
        {
            double Pct(int k) => Samples == 0 ? 0 : Math.Round(100.0 * k / Samples, 2);
            static double Mean(double total, int k) => k == 0 ? 0 : Math.Round(total / k, 2);
            static double Sd(double total, double squares, int k) =>
                k < 2 ? 0 : Math.Round(Math.Sqrt(Math.Max(0, (squares - total * total / k) / (k - 1))), 2);
            return new
            {
                samples = Samples,
                hits,
                ignite = new
                {
                    pct = Pct(ignited), dps = Mean(igniteDps, ignited), dpsSd = Sd(igniteDps, igniteDps2, ignited),
                    seconds = Mean(igniteSeconds, ignited),
                },
                bleed = new
                {
                    pct = Pct(bleeding), dps = Mean(bleedDps, bleeding), dpsSd = Sd(bleedDps, bleedDps2, bleeding),
                    seconds = Mean(bleedSeconds, bleeding),
                },
                // A poisoned use's stacks, their damage per second each and their duration.
                poison = new
                {
                    pct = Pct(poisoned), stacks = Mean(poisonStacks, poisoned), dps = Mean(poisonDps, poisonStacks),
                    dpsSd = Sd(poisonDps, poisonDps2, poisonStacks),
                    seconds = Mean(poisonSeconds, poisonStacks),
                },
                shock = new { pct = Pct(shocked), magnitude = Mean(shock, shocked) },
                chill = new { pct = Pct(chilled), magnitude = Mean(chill, chilled) },
                freeze = new { pct = Pct(frozen) },
            };
        }
    }
}
