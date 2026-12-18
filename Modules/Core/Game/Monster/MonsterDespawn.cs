/// <summary>Public mod hook: removes a monster from its area without killing it.</summary>
public static partial class Game
{
    /// <summary>
    /// Removes the monster <paramref name="objectId"/> from the player's area. No death animation, no loot, no rewards,
    /// and no kill events; clients are told the object is gone. Returns false when the area holds no such monster.
    /// </summary>
    public static bool DespawnMonster(Player player, uint objectId)
    {
        if (!player.Area.Monsters.ContainsKey(objectId)) return false;
        CampaignBossHelpers.RetireMonsters(player.Area, player.Instance.World, [objectId]);
        return true;
    }
}
