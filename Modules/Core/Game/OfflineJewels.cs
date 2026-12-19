// set-jewels (Gateway offline command, Program.SetJewels.cs): puts a jewel into a passive tree socket of a saved character as the
// game's own socket handler would: the same refusal (PassiveJewelRefusal: the socket exists and is allocated, the item is an identified
// jewel that fits, the level, the Historic and "limited to" rules), then the same inventory (PassiveJewels, the socket's pane cell),
// which saves the character's items. The parity suite uses it because evryBuild's exporter skips passive tree jewels.
using GameServer.Core;
using GameServer.Core.Protocol.Instance;

public static partial class Game
{
    /// <summary>The jewel in the tree socket <paramref name="node"/> of an offline player, or the reason the game refuses it
    /// (nothing changes). Cluster jewels are not placed here (their expansion cells need the allocated cluster nodes).</summary>
    public static string? OfflineSocketJewel(Player player, ushort node, Item jewel)
    {
        if (Passives.JewelSlotForNode(node) is not int slot) return $"node {node} is not a passive jewel socket";
        var items = ItemsOf(player);
        if (items.Items(PlayerInventories.PassiveJewels).Any(i => i.X == slot))
            return $"socket {node} already holds a jewel";
        if (ClusterSize(jewel) is not null) return "cluster jewels are not placed offline yet";
        if (PassiveJewelRefusal(player, slot, 0, jewel) is { } refusal) return refusal;
        items.Add(PlayerInventories.PassiveJewels, (byte)slot, 0, jewel);
        return null;
    }
}
