using System.Net.Sockets;
using GameServer.Core.Protocol.Instance;
using GameServer.Core.Protocol.Login;
using GameServer.Modding;
using GameServer.Data.Terrain.Generation;

/// <summary>What the framework asks of the game. The <c>Game</c> module (Modules/Core/Game) gives it when it loads: the Gateway holds the
/// connections, the state and the saves, and the module the rules. Agents/docs/dev/modules.md.</summary>
public interface IGameLogic
{
    /// <summary>The registering module's lifetime, used to recognize replacement of the active rules.</summary>
    IModuleLifetime? Lifetime => null;

    /// <summary>Settle any work that depends on the old walk while its path is still readable.</summary>
    void BeforeMonsterPathChange(SpawnedMonster monster, double at) { }

    /// <summary>Close source-owned intervals when the source leaves a monster's area.</summary>
    void BeforeMonsterForgetsSource(SpawnedMonster monster, uint source, double at) { }

    /// <summary>Update marks when an instance is refreshed, or the whole kind is consumed (null).</summary>
    void MonsterAilmentChanged(SpawnedMonster monster, MonsterElementalAilments.Kind kind, double at,
        MonsterElementalAilments.Effect? refreshed) { }

    /// <summary>Adjust the incoming ailment limit using the target's current stats.</summary>
    int AilmentLimit(PlayerElementalAilments.Kind kind, int limit, Func<uint, int> get) => limit;

    /// <summary>Collects additional exits and quest objects for the generated area.</summary>
    void AddGeneratedObjects(string area, TerrainCache files, GenerationResult layout,
        List<PlacedExit> exits, List<PlacedTileObject> questObjects) { }
    /// <summary>Validate an imported character's native progress against this game's rules, without saving it.</summary>
    void ValidateImportedBuild(GameServer.Core.Accounts.Character character, CharacterSaves.Save save) { }
    /// <summary>Claim this already active area's player updates after entry or game replacement.</summary>
    void ResumePlayerUpdates(Player player) { }
    /// <summary>A server frame of the connection ended (Program.RunWorldFrames); the next one starts at
    /// <paramref name="nextFrameStart"/>, on the connection's clock.</summary>
    Task WorldFrameEnded(Player player, double nextFrameStart) => Task.CompletedTask;
    /// <summary>A frame's shared world delta is about to be written to <paramref name="player"/> (before its frame window advances).</summary>
    void WritingWorldDelta(Player player, IReadOnlyList<AreaDelta.Record> delta) { }
    /// <summary>Prepare immutable item-value rules for this game generation, or null for the existing calculation.</summary>
    ItemModStats.ModifierValueRule? ItemModifierValues(Item item, ModCatalog mods) => null;
    /// <summary>Whether an item's own implicit modifiers are ignored when aggregating its stats.</summary>
    bool IgnoreItemImplicits(Item item, ModCatalog mods) => false;
    /// <summary>Stats an item gives beyond its modifiers' own values, worked out by a game rule from the item (its
    /// quality, say), each marked local or not; null when there are none. Unconditional. A rule that remembers its answer
    /// keys it by the item (immutable), the mod catalog and <c>GameEvents.ItemExtraMods.Revision</c>.</summary>
    ItemModStats.DerivedValue[]? ItemDerivedValues(Item item, ModCatalog mods) => null;
    /// <summary>An item's additional spawn tag during affix generation, when a game rule grants one.</summary>
    string? ItemAffixTag(Item item, ModCatalog mods) => null;
    /// <summary>One read's client messages, in order, on the connection's handler task.</summary>
    Task OnClientMessages(IReadOnlyList<(ushort Id, byte[] Bytes)> messages, byte[] unknown, Player player, long readAt);
    /// <summary>A connection is about to be prepared; it may fail after this, and <see cref="Left"/> still runs.</summary>
    void Admitting(Player player);
    /// <summary>Before <see cref="Admitting"/>: whether the framework goes on with this connection. A rule that lets one
    /// connection hold a character ends the one it replaces here (Program.EndAsync) and waits for that one's save, so this
    /// connection's load cannot race it. False refuses the connection: its thread still runs <see cref="Save"/> and
    /// <see cref="Left"/>, and its character was not prepared.</summary>
    Task<bool> AdmittingAsync(Player player) => Task.FromResult(true);
    /// <summary>Loads the character into the connection, before the area is sent; the character's level.</summary>
    int PrepareCharacter(Player player, int level);
    /// <summary>What the area's header says of the league (S→C 0x1d).</summary>
    IReadOnlyDictionary<uint, int>? AreaLeagueStats(Player player);
    /// <summary>The area was sent; level is what the character is, ticketLevel what Auth said.</summary>
    Task Entered(Player player, int level, int ticketLevel);
    /// <summary>The connection closes: stops what must not go on (Monsters lock held by the framework).</summary>
    void Closing(Player player);
    /// <summary>The connection ended: saves what waits in memory. prepared: its character was loaded.</summary>
    void Save(Player player, bool prepared);
    /// <summary>The connection ended, after <see cref="Save"/>.</summary>
    void Left(Player player);
    /// <summary>One projectile runtime's commit, as a scope; the framework's own state changes take it too.</summary>
    IDisposable ProjectileMutation(Player player);
    IGamePlayer PlayerFor(Player player);
    IPlayerWorld WorldFor(Player player);
    /// <summary>What an argument of this kind can be, for tools; null when there is no such kind.</summary>
    IEnumerable<(string Value, string Detail)>? CompletionValues(string kind);
    /// <summary>The character's action-speed factor (1 is normal), which scales attack, cast, movement and stun-recovery
    /// pacing: the game's own action_speed_-% bucket plus the ailments the framework tracks.</summary>
    double PlayerActionFactor(Player player);
    /// <summary>An extra multiplier applied by an active movement action (1 when none applies).</summary>
    double MovementSpeedMultiplier(Player player) => 1;
    /// <summary>The character's final stats as the client is sent them (S→C panel stats), by stat id, for character-stats:
    /// the player as <see cref="PrepareCharacter"/> loaded it, with no connection.</summary>
    IReadOnlyList<(uint Id, int Value)> FinalStats(Player player);
    /// <summary>The character's unreserved Life and Mana as the game's reservation rules work them out (LifeUnreserved,
    /// ManaUnreserved), for character-stats; null when the rules give none.</summary>
    IReadOnlyDictionary<string, int>? UnreservedPools(Player player) => null;
    /// <summary>For hit-taken: the damage a plain monster's hits deal to this offline player, per damage type (Modules/Core/Game/
    /// HitTaken.cs); null when the rules have no such run.</summary>
    object? OfflineHitTaken(Player player, int hitsPerType) => null;
    /// <summary>For hit-dealt: the player's main skill used n times on a plain target through the game's skill-use entry, in
    /// fast-forward area frames (Modules/Core/Game/HitDealt.cs); null when the rules have no such run.</summary>
    Task<object>? OfflineHitDealt(Player player, int uses) => null;
    /// <summary>For the offline commands without frames (character-stats, hit-taken): puts the parity suite's combat state
    /// (<see cref="Player.ParityState"/>) on the player (Modules/Core/Game/ParityState.cs); what could not be applied, or null. <paramref name="inFrames"/>: the player is attached to its area's frames (flasks need them).</summary>
    Task<string?>? OfflineParityState(Player player, bool inFrames) => null;
    /// <summary>For set-jewels: puts a jewel into the passive tree socket <paramref name="node"/> of an offline player (as loaded by
    /// <see cref="PrepareCharacter"/>) through the game's own socket checks and its inventory (Modules/Core/Game/OfflineJewels.cs), which
    /// saves the item; null when it went in, else the reason it was refused (nothing changes).</summary>
    string? OfflineSocketJewel(Player player, ushort node, Item jewel) => "the game rules cannot socket a jewel offline";
}

/// <summary>A player as mods see it, with its connection.</summary>
public interface IGamePlayer : IPlayer
{
    Player Player { get; }
}

/// <summary>A connection's projectile runtime, which belongs to the game module.</summary>
public interface IProjectileRuntime
{
    bool Active { get; }
    void Invalidate();
    /// <summary>The runtime's clock, in its ticks; a second is 120000.</summary>
    double NowTicks { get; }
}

/// <summary>Transient rule-owned work. Retirement retains only primitive cleanup receipts in the connection.</summary>
public interface ITransientCombatState
{
    void Clear();
    IReadOnlyCollection<uint> RetiredObjects => [];
    IReadOnlyCollection<(uint Actor, ushort Buff)> RetiredBuffs => [];
}
