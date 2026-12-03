package dev.serverchatbot.matrixbridge.web;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;

import java.util.regex.Pattern;

/** Request helpers shared by the web.* actions. */
public final class Players {
    private static final Pattern PLAYER_NAME = Pattern.compile("[A-Za-z0-9_.]{1,32}");

    private Players() {
    }

    public static String string(JsonObject object, String key) {
        JsonElement value = object.get(key);
        return value != null && value.isJsonPrimitive() ? value.getAsString() : "";
    }

    /** The {@code player} field, validated; IllegalArgumentException becomes the error text. */
    public static String name(JsonObject data) {
        String name = string(data, "player").trim();
        if (!PLAYER_NAME.matcher(name).matches()) {
            throw new IllegalArgumentException("玩家名无效");
        }
        return name;
    }

    /**
     * The player for a name, resolved exactly like {@code /papi parse <name>}
     * and the ParseOther expansion do: the online player, else
     * {@link Bukkit#getOfflinePlayer(String)} (the server's name → UUID cache,
     * or the name-based UUID on an offline-mode server).
     *
     * <p>Scanning {@code getOfflinePlayers()} for the name is wrong whenever
     * the playerdata folder holds more than one UUID for a name (a server that
     * changed online-mode, moved behind BungeeCord, or imported old data):
     * it returns whichever comes first. On online-mode servers an uncached
     * name is not looked up at Mojang (that would block the server thread).
     */
    public static OfflinePlayer find(String name) {
        Player online = Bukkit.getPlayerExact(name);
        if (online != null) {
            return online;
        }
        OfflinePlayer cached = cachedOfflinePlayer(name);
        if (cached != null) {
            return cached;
        }
        if (!Bukkit.getOnlineMode()) {
            return Bukkit.getOfflinePlayer(name);  // no network on offline-mode servers
        }
        return null;
    }

    /** Paper's getOfflinePlayerIfCached (no Mojang lookup), when available. */
    private static OfflinePlayer cachedOfflinePlayer(String name) {
        try {
            Object result = Bukkit.getServer().getClass().getMethod("getOfflinePlayerIfCached", String.class)
                    .invoke(Bukkit.getServer(), name);
            return (OfflinePlayer) result;
        } catch (ReflectiveOperationException | RuntimeException unavailable) {
            return null;
        }
    }

    public static boolean joinedBefore(OfflinePlayer player) {
        return player != null && (player.isOnline() || player.hasPlayedBefore());
    }

    /** OP as in ops.json, so it matches the server's op list exactly. */
    public static boolean isOp(OfflinePlayer player) {
        for (OfflinePlayer op : Bukkit.getOperators()) {
            if (op.getUniqueId().equals(player.getUniqueId())) {
                return true;
            }
        }
        return false;
    }

    public static boolean isOpName(String name) {
        return Bukkit.getOperators().stream()
                .anyMatch(op -> op.getName() != null && op.getName().equalsIgnoreCase(name));
    }
}
