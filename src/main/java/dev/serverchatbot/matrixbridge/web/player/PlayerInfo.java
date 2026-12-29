package dev.serverchatbot.matrixbridge.web.player;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.web.Players;
import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;

import java.util.Locale;
import java.util.Map;
import dev.serverchatbot.matrixbridge.web.inventory.OpenInvAccess;

/** web.player (account, OP, placeholders; offline players through OpenInv) and web.overview. Server thread. */
public final class PlayerInfo {
    private final MatrixBridgePlugin plugin;

    public PlayerInfo(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    public JsonObject player(JsonObject data) throws ReflectiveOperationException {
        return player(data, false);
    }

    /**
     * {@code autoOp}: LuckPerms auto-op makes the player an OP here when online (2.12.0-beta.22);
     * LuckPerms takes OP away on quit, so ops.json alone would call them a player while offline.
     */
    public JsonObject player(JsonObject data, boolean autoOp) throws ReflectiveOperationException {
        String name = Players.name(data);
        OfflinePlayer player = Players.find(name);
        JsonObject result = new JsonObject();
        if (player == null || (!player.isOnline() && !player.hasPlayedBefore())) {
            // Never joined, but ops.json may still list the name.
            result.addProperty("found", false);
            result.addProperty("name", name);
            result.addProperty("op", autoOp || Bukkit.getOperators().stream()
                    .anyMatch(op -> op.getName() != null && op.getName().equalsIgnoreCase(name)));
            if (autoOp) {
                result.addProperty("opSource", "luckperms");
            }
            return result;
        }
        result.addProperty("found", true);
        result.addProperty("name", player.getName() == null ? name : player.getName());
        result.addProperty("uuid", uuidOf(player));
        // Version 3 = derived from the name (offline-mode account), 4 = Mojang account.
        result.addProperty("offlineAccount", player.getUniqueId().version() == 3);
        result.addProperty("online", player.isOnline());
        boolean listed = Players.isOp(player);
        result.addProperty("op", listed || autoOp);
        if (autoOp && !listed) {
            result.addProperty("opSource", "luckperms");   // auto-op: not in ops.json while offline
        }
        result.addProperty("firstPlayed", player.getFirstPlayed());
        result.addProperty("lastPlayed", player.getLastPlayed());
        Player online = player.getPlayer();
        if (online != null) {
            result.addProperty("world", online.getWorld().getName());
            String skin = plugin.platform().skinUrl(online);   // 2.1.0: the website's player heads
            if (skin != null) {
                result.addProperty("skinTexture", skin);
            }
        }
        JsonElement rawPlaceholders = data.get("placeholders");
        if (rawPlaceholders != null && rawPlaceholders.isJsonObject()) {
            Map<String, String> templates = new java.util.LinkedHashMap<>();
            for (Map.Entry<String, JsonElement> entry : rawPlaceholders.getAsJsonObject().entrySet()) {
                if (templates.size() < 16 && entry.getValue().isJsonPrimitive()) {
                    templates.put(entry.getKey(), entry.getValue().getAsString());
                }
            }
            // Exactly what `/papi parse <name> <text>` (and ParseOther) gives: PAPI with
            // the player's OfflinePlayer, or the online Player. Expansions that only
            // answer for online players get a second chance with the player loaded
            // from the player file by OpenInv (no join event).
            JsonObject values = new JsonObject();
            Map<String, String> unresolved = new java.util.LinkedHashMap<>();
            for (Map.Entry<String, String> entry : templates.entrySet()) {
                String value = online != null
                        ? plugin.placeholders().resolveFor(online, entry.getValue())
                        : plugin.placeholders().resolveOffline(player, entry.getValue());
                values.addProperty(entry.getKey(), value);
                if (online == null && (value.isBlank() || value.equals(entry.getValue()))) {
                    unresolved.put(entry.getKey(), entry.getValue());
                }
            }
            String source = online != null ? "online" : "papi";
            if (!unresolved.isEmpty()) {
                JsonObject loaded = OpenInvAccess.withPlayer(player, loadedPlayer -> {
                    JsonObject resolved = new JsonObject();
                    unresolved.forEach((key, template) ->
                            resolved.addProperty(key, plugin.placeholders().resolveFor(loadedPlayer, template)));
                    return resolved;
                });
                if (loaded != null) {
                    for (Map.Entry<String, JsonElement> entry : loaded.entrySet()) {
                        String value = entry.getValue().getAsString();
                        if (!value.isBlank() && !value.equals(unresolved.get(entry.getKey()))) {
                            values.addProperty(entry.getKey(), value);
                            source = "papi+openinv";
                        }
                    }
                }
            }
            result.add("placeholders", values);
            result.addProperty("placeholderSource", source);
        }
        return result;
    }

    /**
     * The UUID PlaceholderAPI reports (%player_uuid%, as `/papi parse <name>
     * %player_uuid%` shows) when the Player expansion is installed; it is the
     * same OfflinePlayer, so this only guards against a server that remaps it.
     */
    private String uuidOf(OfflinePlayer player) {
        String own = player.getUniqueId().toString();
        String papi = plugin.placeholders().resolveOffline(player, "%player_uuid%");
        try {
            return java.util.UUID.fromString(papi.trim()).toString();
        } catch (IllegalArgumentException notResolved) {
            return own;
        }
    }

    public JsonObject overview() {
        JsonObject result = new JsonObject();
        JsonArray players = new JsonArray();
        Bukkit.getOnlinePlayers().stream()
                .sorted((a, b) -> a.getName().toLowerCase(Locale.ROOT).compareTo(b.getName().toLowerCase(Locale.ROOT)))
                .forEach(player -> {
                    JsonObject entry = new JsonObject();
                    entry.addProperty("name", player.getName());
                    entry.addProperty("op", player.isOp());
                    entry.addProperty("world", player.getWorld().getName());
                    entry.addProperty("pingMs", Math.max(0, player.getPing()));
                    players.add(entry);
                });
        result.add("players", players);
        result.addProperty("onlineCount", players.size());
        result.addProperty("maxPlayers", Bukkit.getMaxPlayers());
        result.addProperty("minecraftVersion", plugin.platform().minecraftVersion());
        JsonObject cross = CrossVersion.read();
        if (cross != null) {
            result.add("crossVersion", cross);
        }
        Double tps = plugin.platform().tps();
        Double mspt = plugin.platform().mspt();
        if (tps != null) {
            result.addProperty("tps", tps);
        }
        if (mspt != null) {
            result.addProperty("mspt", mspt);
        }
        result.addProperty("onlineMode", Bukkit.getOnlineMode());
        String pack = Bukkit.getServer().getResourcePack();
        if (pack != null && !pack.isBlank()) {
            JsonObject resourcePack = new JsonObject();
            resourcePack.addProperty("url", pack);
            resourcePack.addProperty("sha1", Bukkit.getServer().getResourcePackHash());
            result.add("resourcePack", resourcePack);
        }
        return result;
    }
}
