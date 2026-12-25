package net.coreprotect.api.result;

import org.bukkit.Material;

/** Test stand-in (getters of CoreProtect CE 25.0). */
public final class BlockResult {
    public int getActionId() { return 0; }
    public String getActionString() { return "break"; }
    public int getData() { return 0; }
    public String getPlayer() { return "Alex"; }
    public long getTimestamp() { return 1_700_000_000_000L; }
    public Material getType() { return Material.DIAMOND_ORE; }
    public int getX() { return 5; }
    public int getY() { return 12; }
    public int getZ() { return 7; }
    public boolean isRolledBack() { return true; }
    public String worldName() { return "world"; }
}
