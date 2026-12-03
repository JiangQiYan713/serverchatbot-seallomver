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
import java.util.Base64;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

/**
 * Answers module_request messages from the backend's module_MCwebsite:
 * <ul>
 *   <li>{@code web.auth} — checks a player's AuthMe password;</li>
 *   <li>{@code web.player} — UUID, OP, online state and placeholders (offline
 *       players are loaded through OpenInv when it is installed);</li>
 *   <li>{@code web.overview} — online players, TPS, version, resource pack;</li>
 *   <li>{@code web.inventory} — inventory and ender chest (online players, or
 *       offline ones through OpenInv);</li>
 *   <li>{@code web.skin.current} / {@code web.skin.apply} — the player's
 *       SkinsRestorer skin, and setting an uploaded PNG as that skin.</li>
 * </ul>
 */
public final class WebRequestHandler {
    /** Plugins reported to the backend in hello.integrations. */
    public static final List<String> INTEGRATIONS = List.of(
            "AuthMe", "PlaceholderAPI", "dynmap", "SkinsRestorer", "Residence", "XConomy", "OpenInv");
    private static final Pattern PLAYER_NAME = Pattern.compile("[A-Za-z0-9_.]{1,32}");
    private static final int MAX_PLACEHOLDERS = 16;
    private static final int MAX_SKIN_BYTES = 48 * 1024;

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
            case "web.inventory" -> Bukkit.getScheduler().runTask(plugin,
                    () -> respond(requestId, () -> inventory(data)));
            case "web.skin.current" -> skinCurrent(requestId, data);
            case "web.skin.apply" -> skinApply(requestId, data);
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

    private JsonObject playerInfo(JsonObject data) throws ReflectiveOperationException {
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
        // Version 3 = derived from the name (offline-mode account), 4 = Mojang account.
        result.addProperty("offlineAccount", player.getUniqueId().version() == 3);
        result.addProperty("online", player.isOnline());
        result.addProperty("op", isOp(player));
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
                if (templates.size() < MAX_PLACEHOLDERS && entry.getValue().isJsonPrimitive()) {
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

    // ------------------------------------------------------------- inventory

    private JsonObject inventory(JsonObject data) throws ReflectiveOperationException {
        String name = playerName(data);
        OfflinePlayer player = find(name);
        JsonObject result = new JsonObject();
        result.addProperty("name", name);
        if (player == null || (!player.isOnline() && !player.hasPlayedBefore())) {
            result.addProperty("available", false);
            result.addProperty("reason", "该玩家从未进入过服务器");
            return result;
        }
        boolean online = player.isOnline();
        JsonObject contents = OpenInvAccess.withPlayer(player, loaded -> {
            JsonObject inventories = new JsonObject();
            inventories.add("inventory", ItemJson.slots(loaded.getInventory().getContents(), plugin::plainLegacy));
            inventories.add("enderChest", ItemJson.slots(loaded.getEnderChest().getContents(), plugin::plainLegacy));
            inventories.addProperty("selectedSlot", loaded.getInventory().getHeldItemSlot());
            return inventories;
        });
        result.addProperty("name", player.getName() == null ? name : player.getName());
        result.addProperty("online", online);
        if (contents == null) {
            result.addProperty("available", false);
            result.addProperty("reason", OpenInvAccess.available()
                    ? "OpenInv 未能读取该玩家的存档（可能关闭了离线访问）"
                    : "玩家不在线；查看离线玩家的背包需要服务器安装 OpenInv");
            return result;
        }
        result.addProperty("available", true);
        result.addProperty("source", online ? "online" : "openinv");
        contents.entrySet().forEach(entry -> result.add(entry.getKey(), entry.getValue()));
        return result;
    }

    // ------------------------------------------------------------------ skins

    private static boolean skinsRestorer() {
        Plugin skins = Bukkit.getPluginManager().getPlugin("SkinsRestorer");
        return skins != null && skins.isEnabled();
    }

    /** Finds the player on the server thread, then runs {@code work} off it. */
    private void withPlayerAsync(String requestId, JsonObject data, PlayerAction work) {
        Bukkit.getScheduler().runTask(plugin, () -> {
            OfflinePlayer player;
            try {
                if (!skinsRestorer()) {
                    throw new IllegalArgumentException("服务器没有安装 SkinsRestorer");
                }
                String name = playerName(data);
                player = find(name);
                if (player == null || (!player.isOnline() && !player.hasPlayedBefore())) {
                    throw new IllegalArgumentException("该玩家从未进入过服务器");
                }
            } catch (IllegalArgumentException error) {
                plugin.sendModuleResponse(requestId, null, error.getMessage());
                return;
            }
            OfflinePlayer target = player;
            Bukkit.getScheduler().runTaskAsynchronously(plugin, () -> respond(requestId, () -> work.run(target)));
        });
    }

    private interface PlayerAction {
        JsonObject run(OfflinePlayer player) throws Exception;
    }

    private void skinCurrent(String requestId, JsonObject data) {
        withPlayerAsync(requestId, data, player -> SkinsRestorerSkins.current(
                player.getUniqueId(), player.getName() == null ? playerName(data) : player.getName()));
    }

    private void skinApply(String requestId, JsonObject data) {
        byte[] png;
        try {
            png = Base64.getDecoder().decode(string(data, "png"));
        } catch (IllegalArgumentException error) {
            plugin.sendModuleResponse(requestId, null, "皮肤数据无效");
            return;
        }
        if (png.length == 0 || png.length > MAX_SKIN_BYTES) {
            plugin.sendModuleResponse(requestId, null, "皮肤文件大小无效");
            return;
        }
        boolean slim = "slim".equals(string(data, "variant"));
        withPlayerAsync(requestId, data, player -> {
            JsonObject result;
            try {
                result = SkinsRestorerSkins.store(player.getUniqueId(), png, slim);
            } catch (NoSuchMethodError tooOld) {
                throw new IllegalArgumentException("SkinsRestorer 版本过旧，请更新到 15.9 或更新版本");
            } catch (Exception error) {
                String message = error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage();
                throw new IllegalArgumentException("SkinsRestorer 生成皮肤失败（MineSkin）：" + message);
            }
            Bukkit.getScheduler().runTask(plugin, () -> {
                Player online = player.getPlayer();
                if (online != null) {
                    try {
                        SkinsRestorerSkins.applyOnline(online);
                    } catch (Exception error) {
                        plugin.getLogger().warning("刷新 " + online.getName() + " 的皮肤失败: " + error);
                    }
                }
            });
            result.addProperty("appliedNow", player.isOnline());
            return result;
        });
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

    private static String string(JsonObject object, String key) {
        JsonElement value = object.get(key);
        return value != null && value.isJsonPrimitive() ? value.getAsString() : "";
    }
}
