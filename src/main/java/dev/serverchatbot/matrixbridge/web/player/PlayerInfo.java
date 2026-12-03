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
        String name = Players.name(data);
        OfflinePlayer player = Players.find(name);
        JsonObject result = new JsonObject();
        if (player == null || (!player.isOnline() && !player.hasPlayedBefore())) {
            // Never joined, but ops.json may still list the name.
            result.addProperty("found", false);
            result.addProperty("name", name);
            result.addProperty("op", Bukkit.getOperators().stream()
                    .anyMatch(op -> op.getName() != null && op.getName().equalsIgnoreCase(name)));
            return result;
        }
        result.addProperty("found", true);
        result.addProperty("name", player.getName() == null ? name : player.getName());
        result.addProperty("uuid", player.getUniqueId().toString());
        // Version 3 = derived from the name (offline-mode account), 4 = Mojang account.
        result.addProperty("offlineAccount", player.getUniqueId().version() == 3);
        result.addProperty("online", player.isOnline());
        result.addProperty("op", Players.isOp(player));
        result.addProperty("firstPlayed", player.getFirstPlayed());
        result.addProperty("lastPlayed", player.getLastPlayed());
        Player online = player.getPlayer();
        if (online != null) {
            result.addProperty("world", online.getWorld().getName());
        }
        JsonElement rawPlaceholders = data.get("placeholders");
        if (rawPlaceholders != null && rawPlaceholders.isJsonObject()) {
            Map<String, String> templates = new java.util.LinkedHashMap<>();
            for (Map.Entry<String, JsonElement> entry : rawPlaceholders.getAsJsonObject().entrySet()) {
                if (templates.size() < 16 && entry.getValue().isJsonPrimitive()) {
                    templates.put(entry.getKey(), entry.getValue().getAsString());
                }
            }
            // Online, or loaded from the player file through OpenInv: expansions
            // then see a full Player, as if the player were online.
            JsonObject values = OpenInvAccess.withPlayer(player, loaded -> {
                JsonObject resolved = new JsonObject();
                templates.forEach((key, template) ->
                        resolved.addProperty(key, plugin.resolvePlayerPlaceholders(loaded, template)));
                return resolved;
            });
            String source = online != null ? "online" : "openinv";
            if (values == null) {
                values = new JsonObject();
                for (Map.Entry<String, String> entry : templates.entrySet()) {
                    values.addProperty(entry.getKey(), plugin.resolveOfflinePlaceholders(player, entry.getValue()));
                }
                source = "offline";
            }
            result.add("placeholders", values);
            result.addProperty("placeholderSource", source);
        }
        return result;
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
