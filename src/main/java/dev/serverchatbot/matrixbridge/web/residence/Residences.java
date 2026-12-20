package dev.serverchatbot.matrixbridge.web.residence;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.web.Players;
import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.World;
import org.bukkit.plugin.Plugin;

import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.UUID;

/**
 * web.residences {player, all}: the Residence claims a player may see (owner or
 * member; {@code all} = every claim, for OPs) with owner, members, the player's
 * own flags, world, dimension and bounds, so the map widget can list them and
 * jump to them. Residence (Zrips) is read by reflection: it is optional.
 * Server thread.
 */
public final class Residences {
    private static final int MAX = 500;
    private static final String API = "com.bekvon.bukkit.residence.api.ResidenceApi";

    private Residences() {
    }

    public static JsonObject list(JsonObject data) throws Exception {
        Plugin plugin = Bukkit.getPluginManager().getPlugin("Residence");
        if (plugin == null || !plugin.isEnabled()) {
            throw new IllegalArgumentException("服务器没有安装 Residence");
        }
        String name = Players.string(data, "player");
        boolean all = data.has("all") && data.get("all").getAsBoolean();
        OfflinePlayer viewer = name.isBlank() ? null : Players.find(name);
        UUID viewerId = viewer != null ? viewer.getUniqueId() : null;

        // Never reflect on the Residence main class itself: its public methods mention
        // WorldEdit / WorldGuard types, so getMethod() throws NoClassDefFoundError on a
        // server without them. ResidenceApi only exposes Residence's own interfaces.
        Class<?> api = Class.forName(API, true, plugin.getClass().getClassLoader());
        Object manager = api.getMethod("getResidenceManager").invoke(null);
        Object players = call(api, null, "getPlayerManager");
        Map<?, ?> claims = (Map<?, ?>) manager.getClass().getMethod("getResidences").invoke(manager);
        JsonArray result = new JsonArray();
        int total = 0;
        for (Object claim : claims.values()) {
            if (claim == null) {
                continue;
            }
            JsonObject row = describe(players, claim, name, viewerId, all);
            if (row == null) {
                continue;
            }
            total++;
            if (result.size() < MAX) {
                result.add(row);
            }
        }
        JsonObject answer = new JsonObject();
        answer.add("residences", result);
        answer.addProperty("total", total);
        answer.addProperty("plugin", plugin.getDescription().getVersion());
        return answer;
    }

    private static JsonObject describe(Object players, Object claim, String viewerName, UUID viewerId, boolean all)
            throws Exception {
        Class<?> type = claim.getClass();
        String owner = String.valueOf(call(claim, "getOwner"));
        Object ownerId = call(claim, "getOwnerUUID");
        boolean mine = (viewerId != null && viewerId.equals(ownerId)) || owner.equalsIgnoreCase(viewerName);
        Object permissions = type.getMethod("getPermissions").invoke(claim);
        List<String> members = new ArrayList<>();
        Map<String, Boolean> myFlags = null;
        Object raw = call(permissions, "getPlayerFlags");
        if (raw instanceof Map<?, ?> byPlayer) {
            // Residence 6 keys members by UUID, Residence 5 by player name (or UUID text).
            for (Map.Entry<?, ?> entry : byPlayer.entrySet()) {
                Object key = entry.getKey();
                UUID id = key instanceof UUID uuid ? uuid : uuidOf(String.valueOf(key));
                String memberName = id != null ? playerName(players, id) : String.valueOf(key);
                boolean isOwner = id != null ? id.equals(ownerId) : memberName.equalsIgnoreCase(owner);
                if (isOwner || memberName.isBlank()) {
                    continue;
                }
                members.add(memberName);
                boolean isViewer = id != null ? id.equals(viewerId) : memberName.equalsIgnoreCase(viewerName);
                if (isViewer && entry.getValue() instanceof Map<?, ?> flags) {
                    myFlags = new java.util.TreeMap<>();
                    for (Map.Entry<?, ?> flag : flags.entrySet()) {
                        myFlags.put(String.valueOf(flag.getKey()), Boolean.TRUE.equals(flag.getValue()));
                    }
                }
            }
        }
        if (!mine && myFlags == null && !all) {
            return null;
        }
        JsonObject row = new JsonObject();
        row.addProperty("name", String.valueOf(call(claim, "getName")));
        row.addProperty("owner", owner);
        row.addProperty("mine", mine);
        row.addProperty("member", myFlags != null);
        members.sort(String.CASE_INSENSITIVE_ORDER);
        JsonArray memberList = new JsonArray();
        members.forEach(memberList::add);
        row.add("members", memberList);
        JsonArray flags = new JsonArray();
        JsonArray denied = new JsonArray();     // 2.12.0-beta.3: flags set to false (red in the game)
        if (myFlags != null) {
            myFlags.forEach((flag, allowed) -> (allowed ? flags : denied).add(flag));
        }
        row.add("flags", flags);
        row.add("denied", denied);
        String worldName = String.valueOf(call(claim, "getWorldName"));
        row.addProperty("world", worldName);
        World world = Bukkit.getWorld(worldName);
        row.addProperty("dimension", world == null ? "" : world.getEnvironment().name().toLowerCase(java.util.Locale.ROOT));
        int[] box = bounds(claim);
        if (box != null) {
            JsonObject min = new JsonObject();
            min.addProperty("x", box[0]);
            min.addProperty("y", box[1]);
            min.addProperty("z", box[2]);
            JsonObject max = new JsonObject();
            max.addProperty("x", box[3]);
            max.addProperty("y", box[4]);
            max.addProperty("z", box[5]);
            row.add("min", min);
            row.add("max", max);
        }
        return row;
    }

    /** The box around every area of the claim: {minX, minY, minZ, maxX, maxY, maxZ}. */
    private static int[] bounds(Object claim) throws Exception {
        Object areas = call(claim, "getAreaArray");
        Object[] list = areas instanceof Object[] array && array.length > 0 ? array : new Object[]{call(claim, "getMainArea")};
        int[] box = null;
        for (Object area : list) {
            if (area == null) {
                continue;
            }
            org.bukkit.util.Vector low = (org.bukkit.util.Vector) area.getClass().getMethod("getLowVector").invoke(area);
            org.bukkit.util.Vector high = (org.bukkit.util.Vector) area.getClass().getMethod("getHighVector").invoke(area);
            int[] one = {low.getBlockX(), low.getBlockY(), low.getBlockZ(), high.getBlockX(), high.getBlockY(), high.getBlockZ()};
            if (box == null) {
                box = one;
            } else {
                for (int i = 0; i < 3; i++) {
                    box[i] = Math.min(box[i], one[i]);
                    box[i + 3] = Math.max(box[i + 3], one[i + 3]);
                }
            }
        }
        return box;
    }

    /** Bukkit's name for the player, else Residence's own record, else "未知玩家 (uuid…)". */
    private static String playerName(Object players, UUID id) {
        String known = Bukkit.getOfflinePlayer(id).getName();
        if (known != null) {
            return known;
        }
        try {
            if (players == null) {
                throw new IllegalStateException();
            }
            Object player = players.getClass().getMethod("getResidencePlayer", UUID.class).invoke(players, id);
            Object name = player == null ? null : call(player, "getName");
            if (name != null && !String.valueOf(name).isBlank()) {
                return String.valueOf(name);
            }
        } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
            // older Residence: fall through
        }
        return "未知玩家 (" + id.toString().substring(0, 8) + ")";
    }

    private static UUID uuidOf(String text) {
        try {
            return text.length() == 36 ? UUID.fromString(text) : null;
        } catch (IllegalArgumentException error) {
            return null;
        }
    }

    private static Object call(Class<?> type, Object target, String method) {
        try {
            return type.getMethod(method).invoke(target);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
            return null;
        }
    }

    private static Object call(Object target, String method) {
        try {
            Method found = target.getClass().getMethod(method);
            return found.invoke(target);
        } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
            return null;
        }
    }
}
