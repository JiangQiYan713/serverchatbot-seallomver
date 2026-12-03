package dev.serverchatbot.matrixbridge.web;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;
import org.bukkit.plugin.Plugin;

import java.lang.reflect.Method;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Answers module_request messages from the backend's module_MCwebsite:
 * <ul>
 *   <li>{@code web.auth} — checks a player's AuthMe password;</li>
 *   <li>{@code web.player} — UUID, OP, online state, skin and placeholders;</li>
 *   <li>{@code web.overview} — online players, TPS, version.</li>
 * </ul>
 */
public final class WebRequestHandler {
    /** Plugins reported to the backend in hello.integrations. */
    public static final List<String> INTEGRATIONS = List.of(
            "AuthMe", "PlaceholderAPI", "dynmap", "SkinsRestorer", "Residence", "XConomy", "OpenInv");
    private static final Pattern PLAYER_NAME = Pattern.compile("[A-Za-z0-9_.]{1,32}");
    private static final int MAX_PLACEHOLDERS = 16;

    private final MatrixBridgePlugin plugin;

    public WebRequestHandler(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    public static JsonObject integrations() {
        JsonObject result = new JsonObject();
        for (String name : INTEGRATIONS) {
            Plugin found = Bukkit.getPluginManager().getPlugin(name);
            if (found != null && found.isEnabled()) {
                result.addProperty(name, found.getDescription().getVersion());
            } else {
                result.add(name, JsonNull.INSTANCE);
            }
        }
        return result;
    }

    /** Called on the bridge I/O thread. */
    public void handle(JsonObject payload) {
        String requestId = string(payload, "requestId");
        String action = string(payload, "action");
        JsonElement rawData = payload.get("data");
        JsonObject data = rawData != null && rawData.isJsonObject() ? rawData.getAsJsonObject() : new JsonObject();
        if (requestId.isBlank()) {
            return;
        }
        if (!plugin.bridgeConfig().website().enabled()) {
            plugin.sendModuleResponse(requestId, null, "插件已关闭网页功能（website.enabled: false）");
            return;
        }
        switch (action) {
            case "web.auth" -> Bukkit.getScheduler().runTaskAsynchronously(plugin,
                    () -> respond(requestId, () -> authenticate(data)));
            case "web.player" -> Bukkit.getScheduler().runTask(plugin,
                    () -> respond(requestId, () -> playerInfo(data)));
            case "web.overview" -> Bukkit.getScheduler().runTask(plugin,
                    () -> respond(requestId, this::overview));
            default -> plugin.sendModuleResponse(requestId, null, "未知请求 " + action);
        }
    }

    private interface Action {
        JsonObject run() throws Exception;
    }

    private void respond(String requestId, Action action) {
        try {
            plugin.sendModuleResponse(requestId, action.run(), null);
        } catch (IllegalArgumentException error) {
            plugin.sendModuleResponse(requestId, null, error.getMessage());
        } catch (Exception | LinkageError error) {
            plugin.getLogger().warning("处理网页请求失败: " + error);
            plugin.sendModuleResponse(requestId, null, "插件内部错误");
        }
    }

    private static String playerName(JsonObject data) {
        String name = string(data, "player").trim();
        if (!PLAYER_NAME.matcher(name).matches()) {
            throw new IllegalArgumentException("玩家名无效");
        }
        return name;
    }

    // --------------------------------------------------------------- AuthMe

    private JsonObject authenticate(JsonObject data) throws Exception {
        String name = playerName(data);
        String password = string(data, "password");
        Plugin authMe = Bukkit.getPluginManager().getPlugin("AuthMe");
        if (authMe == null || !authMe.isEnabled()) {
            throw new IllegalArgumentException("服务器没有安装 AuthMe");
        }
        // Through AuthMe's own class loader, so no compile-time dependency.
        Class<?> api = Class.forName("fr.xephi.authme.api.v3.AuthMeApi", true,
                authMe.getClass().getClassLoader());
        Object instance = api.getMethod("getInstance").invoke(null);
        Method isRegistered = api.getMethod("isRegistered", String.class);
        Method checkPassword = api.getMethod("checkPassword", String.class, String.class);
        boolean registered = (boolean) isRegistered.invoke(instance, name);
        boolean valid = registered && !password.isEmpty()
                && (boolean) checkPassword.invoke(instance, name, password);
        JsonObject result = new JsonObject();
        result.addProperty("registered", registered);
        result.addProperty("valid", valid);
        return result;
    }

    // --------------------------------------------------------------- players

    private static OfflinePlayer find(String name) {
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

    private JsonObject playerInfo(JsonObject data) {
        String name = playerName(data);
        OfflinePlayer player = find(name);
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
        result.addProperty("online", player.isOnline());
        result.addProperty("op", isOp(player));
        result.addProperty("firstPlayed", player.getFirstPlayed());
        result.addProperty("lastPlayed", player.getLastPlayed());
        Player online = player.getPlayer();
        if (online != null) {
            result.addProperty("world", online.getWorld().getName());
            String skin = plugin.platform().skinUrl(online);
            if (skin != null) {
                result.addProperty("skinTexture", skin);
            }
        }
        JsonElement rawPlaceholders = data.get("placeholders");
        if (rawPlaceholders != null && rawPlaceholders.isJsonObject()) {
            JsonObject values = new JsonObject();
            int count = 0;
            for (Map.Entry<String, JsonElement> entry : rawPlaceholders.getAsJsonObject().entrySet()) {
                if (count++ >= MAX_PLACEHOLDERS || !entry.getValue().isJsonPrimitive()) {
                    continue;
                }
                String template = entry.getValue().getAsString();
                values.addProperty(entry.getKey(), plugin.resolveOfflinePlaceholders(player, template));
            }
            result.add("placeholders", values);
        }
        return result;
    }

    /** OP as in ops.json, so it matches the server's op list exactly. */
    private static boolean isOp(OfflinePlayer player) {
        for (OfflinePlayer op : Bukkit.getOperators()) {
            if (op.getUniqueId().equals(player.getUniqueId())) {
                return true;
            }
        }
        return false;
    }

    private JsonObject overview() {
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
        return result;
    }

    private static String string(JsonObject object, String key) {
        JsonElement value = object.get(key);
        return value != null && value.isJsonPrimitive() ? value.getAsString() : "";
    }
}
