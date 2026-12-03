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

    /** Online player, or a known offline one (case-insensitive), or null. */
    public static OfflinePlayer find(String name) {
        Player online = Bukkit.getPlayerExact(name);
        if (online != null) {
            return online;
        }
        for (OfflinePlayer known : Bukkit.getOfflinePlayers()) {
            if (known.getName() != null && known.getName().equalsIgnoreCase(name)) {
                return known;
            }
        }
        return null;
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
