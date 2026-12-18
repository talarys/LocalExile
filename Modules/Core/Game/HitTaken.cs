// Offline damage-taken run (the Gateway's `hit-taken` command): the real monster->player hit, on a player with no connection.
using GameServer.Core;
using GameServer.Core.Protocol.Instance;
using GameServer.Core.World;

public static partial class Game
{
    /// <summary>The fixed size of every standard hit in an offline damage-taken run (the parity suite sets the same number in
    /// Path of Building's enemy damage inputs).</summary>
    public const int OfflineHitSize = 1000;

    /// <summary>The damage types an offline run hits with, in the order the run reports them.</summary>
    public static readonly DamageType[] OfflineHitTypes = [DamageType.Physical, DamageType.Fire, DamageType.Cold, DamageType.Lightning, DamageType.Chaos];

    /// <summary>The monster catalog the offline commands read. The Gateway loads no catalog at start (/spawn_mob loads it on
    /// its first use), so an offline command loads it here.</summary>
    internal static void EnsureMonsterCatalog() => Monsters ??= new MonsterCatalog("data");

    /// <summary>For each damage type: <paramref name="n"/> plain monster attacks of <see cref="OfflineHitSize"/> that type,
    /// each committed by CommitMonsterHitLocked (the real hit: evasion, block, armour, resistances, mods). A hit is evaded
    /// when the call returns null; the monster is a plain one (no mods, no critical strikes, level 1). Each hit is one second
    /// after the last, so the evasion entropy keeps its usual rate. Returns a per-type result for the command's JSON.</summary>
    internal static object OfflineHitTakenRun(Player player, int n)
    {
        EnsureMonsterCatalog();
        var variety = Monsters.All.FirstOrDefault(v => v.Name.Contains("Zombie", StringComparison.OrdinalIgnoreCase)) ?? Monsters.All[0];
        var here = player.Walk.Position(0);
        uint id = SpawnMonster(player, variety, 1, MonsterRarity.Normal, here.X + 3, here.Y, alone: true).GetAwaiter().GetResult();
        var m = player.Area.Monsters[id];
        var results = new List<object>();
        double start = AreaTime(player);
        foreach (var type in OfflineHitTypes)
        {
            // WeaponBaseCriticalChance 0: a plain attack never rolls a base critical strike (the enemy crit input is 0 in PoB).
            var attack = new MonsterAttack(0, 1.0, 10, DamagePacket.Of(type, OfflineHitSize, OfflineHitSize)) { WeaponBaseCriticalChance = 0 };
            int evaded = 0, blocked = 0, landed = 0;
            long taken = 0;
            for (int i = 0; i < n; i++)
            {
                player.PlayerLife = player.PlayerMaxLife;
                double now = start + i;
                var outcome = CommitMonsterHitLocked(player, id, m, attack, now, here, m.Walk.Position(now), checkRange: false);
                if (outcome is null) { evaded++; continue; }
                if (outcome.Blocked) { blocked++; continue; }
                landed++;
                taken += outcome.Damage;
            }
            start += n;
            results.Add(new
            {
                type = type.ToString(),
                hits = n,
                evaded,
                blocked,
                landed,
                avgTakenPerLandedHit = landed == 0 ? 0 : Math.Round((double)taken / landed, 2),
            });
        }
        return new { monster = new { variety.Id, variety.Name, level = 1 }, hitSize = OfflineHitSize, types = results };
    }
}
