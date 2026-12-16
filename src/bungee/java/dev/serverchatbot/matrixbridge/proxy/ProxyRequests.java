package dev.serverchatbot.matrixbridge.proxy;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.format.RichText;
import dev.serverchatbot.matrixbridge.web.skin.SkinsRestorerSkins;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import net.md_5.bungee.api.connection.ProxiedPlayer;
import net.md_5.bungee.api.plugin.Plugin;
import net.md_5.bungee.api.plugin.PluginDescription;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Base64;
import java.util.Comparator;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import java.util.regex.Pattern;

/** module_request on the proxy: skins (SkinsRestorer), plugins, sub-servers, the website's public channel. */
final class ProxyRequests {
    private static final List<String> INTEGRATIONS = List.of("SkinsRestorer", "LuckPerms", "AuthMeBungee");
    private static final Pattern PLAYER = Pattern.compile("[A-Za-z0-9_]{1,16}");
    private static final int MAX_BATCH = 50;

    private final ProxyBridgePlugin plugin;

    ProxyRequests(ProxyBridgePlugin plugin) {
        this.plugin = plugin;
    }

    private interface Action {
        JsonObject run() throws Exception;
    }

    JsonObject integrations() {
        JsonObject result = new JsonObject();
        for (String name : INTEGRATIONS) {
            Plugin found = plugin.getProxy().getPluginManager().getPlugin(name);
            if (found != null) {
                result.addProperty(name, found.getDescription().getVersion());
            } else {
                result.add(name, JsonNull.INSTANCE);
            }
        }
        return result;
    }

    private boolean installed(String name) {
        return plugin.getProxy().getPluginManager().getPlugin(name) != null;
    }

    /** Called on the bridge I/O thread; the work runs on the proxy's async scheduler. */
    void handle(JsonObject payload) {
        String requestId = string(payload, "requestId");
        String action = string(payload, "action");
        JsonElement raw = payload.get("data");
        JsonObject data = raw != null && raw.isJsonObject() ? raw.getAsJsonObject() : new JsonObject();
        if (requestId.isBlank()) {
            return;
        }
        Action work = switch (action) {
            case "web.plugins" -> this::plugins;
            case "web.groups" -> () -> dev.serverchatbot.matrixbridge.web.player.LuckPermsGroups.of(installed("LuckPerms"), data);
            case "proxy.servers" -> () -> {
                JsonObject result = new JsonObject();
                result.add("servers", plugin.subServers());
                return result;
            };
            case "web.player" -> () -> player(data);
            case "web.skin.current" -> () -> {
                Target target = target(data);
                return SkinsRestorerSkins.current(target.id(), target.name());
            };
            case "web.skin.of" -> () -> skinsOf(data);
            case "web.skin.apply" -> () -> apply(data);
            case "web.skin.library.list" -> () -> library(SkinsRestorerSkins::library, false);
            case "web.skin.library.add" -> () -> library(() -> SkinsRestorerSkins.addToLibrary(
                    string(data, "name").trim(), png(data), "slim".equals(string(data, "variant"))), true);
            case "web.skin.library.remove" -> () -> library(() -> SkinsRestorerSkins.removeFromLibrary(
                    string(data, "name").trim()), true);
            case "social.enable" -> () -> socialEnable(data);
            case "social.say" -> () -> socialSay(data);
            case "social.tell" -> () -> socialTell(data);
            default -> null;
        };
        if (work == null) {
            plugin.sendModuleResponse(requestId, null,
                    "代理端不处理 " + action + "：请在对应子服安装 MatrixChatBridge（Paper 版）");
            return;
        }
        plugin.getProxy().getScheduler().runAsync(plugin, () -> {
            try {
                plugin.sendModuleResponse(requestId, work.run(), null);
            } catch (IllegalArgumentException error) {
                plugin.sendModuleResponse(requestId, null, error.getMessage());
            } catch (Exception | LinkageError error) {
                plugin.getLogger().warning("处理网页请求 " + action + " 失败: " + error);
                plugin.sendModuleResponse(requestId, null, "代理处理失败：" + error.getClass().getSimpleName());
            }
        });
    }

    // ---------------------------------------------------------------- plugins, players

    private JsonObject plugins() {
        List<Plugin> plugins = new ArrayList<>(plugin.getProxy().getPluginManager().getPlugins());
        plugins.sort(Comparator.comparing(p -> p.getDescription().getName().toLowerCase()));
        JsonArray list = new JsonArray();
        for (Plugin each : plugins) {
            PluginDescription description = each.getDescription();
            JsonObject entry = new JsonObject();
            entry.addProperty("name", description.getName());
            entry.addProperty("version", clip(description.getVersion()));
            entry.addProperty("enabled", true);
            entry.addProperty("description", clip(description.getDescription()));
            entry.addProperty("website", "");
            entry.addProperty("main", clip(description.getMain()));
            JsonArray authors = new JsonArray();
            if (description.getAuthor() != null) {
                authors.add(description.getAuthor());
            }
            entry.add("authors", authors);
            JsonArray depend = new JsonArray();
            description.getDepends().forEach(depend::add);
            entry.add("depend", depend);
            JsonArray soft = new JsonArray();
            description.getSoftDepends().forEach(soft::add);
            entry.add("softDepend", soft);
            list.add(entry);
        }
        JsonObject result = new JsonObject();
        result.addProperty("server", plugin.getProxy().getName() + " " + plugin.getProxy().getVersion());
        result.addProperty("minecraftVersion", plugin.getProxy().getGameVersion());
        result.addProperty("proxy", true);
        result.add("plugins", list);
        return result;
    }

    private JsonObject player(JsonObject data) {
        String name = name(data);
        ProxiedPlayer online = plugin.getProxy().getPlayer(name);
        JsonObject result = new JsonObject();
        result.addProperty("found", online != null);
        result.addProperty("online", online != null);
        if (online != null) {
            result.addProperty("uuid", online.getUniqueId().toString());
            if (online.getServer() != null) {
                result.addProperty("world", online.getServer().getInfo().getName());
            }
        }
        result.add("placeholders", new JsonObject());
        result.addProperty("placeholderSource", "proxy");
        return result;
    }

    // ---------------------------------------------------------------- skins

    private record Target(UUID id, String name, ProxiedPlayer online) {
    }

    private void requireSkinsRestorer() {
        if (!installed("SkinsRestorer")) {
            throw new IllegalArgumentException("代理没有安装 SkinsRestorer");
        }
    }

    /**
     * The player's UUID: online players' own, else Mojang's for an online-mode
     * proxy (through SkinsRestorer), else the offline-mode UUID.
     */
    private Target target(JsonObject data) throws Exception {
        requireSkinsRestorer();
        String name = name(data);
        ProxiedPlayer online = plugin.getProxy().getPlayer(name);
        if (online != null) {
            return new Target(online.getUniqueId(), online.getName(), online);
        }
        if (plugin.getProxy().getConfig().isOnlineMode()) {
            Optional<UUID> id = net.skinsrestorer.api.SkinsRestorerProvider.get().getMojangAPI().getUUID(name);
            if (id.isEmpty()) {
                throw new IllegalArgumentException("找不到正版玩家 " + name);
            }
            return new Target(id.get(), name, null);
        }
        return new Target(UUID.nameUUIDFromBytes(("OfflinePlayer:" + name).getBytes(StandardCharsets.UTF_8)), name, null);
    }

    /** The texture URL SkinsRestorer has stored for a player, or null (no network calls). */
    String storedSkin(UUID id) {
        if (!installed("SkinsRestorer")) {
            return null;
        }
        try {
            JsonObject stored = SkinsRestorerSkins.stored(id);
            return stored.get("found").getAsBoolean() ? stored.get("url").getAsString() : null;
        } catch (Exception | LinkageError error) {
            return null;
        }
    }

    private JsonObject skinsOf(JsonObject data) throws Exception {
        requireSkinsRestorer();
        JsonArray skins = new JsonArray();
        JsonElement raw = data.get("names");
        if (raw != null && raw.isJsonArray()) {
            int count = 0;
            for (JsonElement element : raw.getAsJsonArray()) {
                if (!element.isJsonPrimitive() || count++ >= MAX_BATCH) {
                    continue;
                }
                String name = element.getAsString().trim();
                if (!PLAYER.matcher(name).matches()) {
                    continue;
                }
                JsonObject one;
                try {
                    JsonObject request = new JsonObject();
                    request.addProperty("player", name);
                    Target target = target(request);
                    one = SkinsRestorerSkins.stored(target.id());
                    name = target.name();
                } catch (Exception | LinkageError error) {
                    one = new JsonObject();
                    one.addProperty("found", false);
                    one.addProperty("error", error.getClass().getSimpleName());
                }
                one.addProperty("name", name);
                skins.add(one);
            }
        }
        JsonObject result = new JsonObject();
        result.add("skins", skins);
        return result;
    }

    private JsonObject apply(JsonObject data) throws Exception {
        byte[] png = png(data);
        Target target = target(data);
        boolean slim = "slim".equals(string(data, "variant"));
        JsonObject result;
        try {
            result = SkinsRestorerSkins.store(target.id(), png, slim, string(data, "value"), string(data, "signature"));
        } catch (NoSuchMethodError tooOld) {
            throw new IllegalArgumentException("SkinsRestorer 版本过旧，请更新到 15.9 或更新版本");
        } catch (IllegalArgumentException rethrown) {
            throw rethrown;
        } catch (Exception error) {
            String message = error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage();
            throw new IllegalArgumentException("SkinsRestorer 生成皮肤失败（MineSkin）：" + message);
        }
        if (target.online() != null && target.online().isConnected()) {
            try {
                SkinsRestorerSkins.applyOnline(ProxiedPlayer.class, target.online());
            } catch (Exception error) {
                plugin.getLogger().warning("刷新 " + target.name() + " 的皮肤失败: " + error);
            }
            plugin.rememberSkin(target.id(), result.has("url") ? result.get("url").getAsString() : null);
        }
        result.addProperty("appliedNow", target.online() != null);
        return result;
    }

    private JsonObject library(Action work, boolean writing) throws Exception {
        requireSkinsRestorer();
        ProxyConfig config = plugin.config();
        if (writing && config != null && !config.skinLibrary()) {
            throw new IllegalArgumentException("代理的插件设置不允许网页修改皮肤库（website.skin-library: false）");
        }
        try {
            return work.run();
        } catch (ReflectiveOperationException | ClassCastException | LinkageError unsupported) {
            throw new IllegalArgumentException("这个版本的 SkinsRestorer 不支持读取皮肤库（需要 15.x）");
        } catch (IllegalArgumentException rethrown) {
            throw rethrown;
        } catch (Exception error) {
            String message = error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage();
            throw new IllegalArgumentException("SkinsRestorer 生成皮肤失败（MineSkin）：" + message);
        }
    }

    private static byte[] png(JsonObject data) {
        byte[] png;
        try {
            png = Base64.getDecoder().decode(string(data, "png"));
        } catch (IllegalArgumentException error) {
            throw new IllegalArgumentException("皮肤数据无效");
        }
        if (png.length == 0 || png.length > 48 * 1024) {
            throw new IllegalArgumentException("皮肤文件大小无效");
        }
        return png;
    }

    // ---------------------------------------------------------------- LuckPerms

    /** The player's LuckPerms prefix on the proxy (& codes), or "". */
    String prefix(ProxiedPlayer player) {
        if (!installed("LuckPerms")) {
            return "";
        }
        try {
            net.luckperms.api.model.user.User user = net.luckperms.api.LuckPermsProvider.get()
                    .getUserManager().getUser(player.getUniqueId());
            String prefix = user == null ? null : user.getCachedData().getMetaData().getPrefix();
            return prefix == null ? "" : prefix;
        } catch (RuntimeException | LinkageError error) {
            return "";
        }
    }

    // ---------------------------------------------------------------- website public channel

    private JsonObject socialEnable(JsonObject data) {
        plugin.enableSocial(flag(data, "chat"), flag(data, "join"));
        JsonObject result = new JsonObject();
        JsonArray online = new JsonArray();
        plugin.getProxy().getPlayers().forEach(player -> online.add(player.getName()));
        result.add("online", online);
        return result;
    }

    private JsonObject socialSay(JsonObject data) {
        String name = string(data, "name");
        String format = string(data, "format");
        Component line = format.contains("{msg}")
                ? ProxyBridgePlugin.render(format.replace("{player_name}", name), body(data))
                : RichText.fromLegacy(string(data, "prefix")).append(Component.text(name, NamedTextColor.AQUA))
                        .append(Component.text(": ", NamedTextColor.GRAY)).append(body(data));
        JsonObject result = new JsonObject();
        result.addProperty("players", plugin.broadcast(line));
        return result;
    }

    private JsonObject socialTell(JsonObject data) {
        ProxiedPlayer target = plugin.getProxy().getPlayer(string(data, "to"));
        JsonObject result = new JsonObject();
        result.addProperty("delivered", target != null);
        if (target != null) {
            Component line = RichText.fromLegacy(string(data, "prefix"))
                    .append(Component.text(string(data, "from"), NamedTextColor.LIGHT_PURPLE))
                    .append(Component.text(" → 你: ", NamedTextColor.GRAY))
                    .append(body(data));
            target.sendMessage(ProxyBridgePlugin.toBungee(line));
            if (target.getServer() != null) {
                result.addProperty("server", target.getServer().getInfo().getName());
            }
        }
        return result;
    }

    private static Component body(JsonObject data) {
        String html = string(data, "html");
        if (!html.isBlank()) {
            return RichText.fromMatrixHtml(html);
        }
        return Component.text(string(data, "text"), NamedTextColor.WHITE);
    }

    // ---------------------------------------------------------------- helpers

    private static String name(JsonObject data) {
        String name = string(data, "player").trim();
        if (!PLAYER.matcher(name).matches()) {
            throw new IllegalArgumentException("玩家名无效");
        }
        return name;
    }

    static String string(JsonObject data, String key) {
        JsonElement value = data.get(key);
        return value != null && value.isJsonPrimitive() ? value.getAsString() : "";
    }

    private static boolean flag(JsonObject data, String key) {
        JsonElement value = data.get(key);
        return value != null && value.isJsonPrimitive() && value.getAsBoolean();
    }

    private static String clip(String text) {
        return text == null ? "" : text.length() > 300 ? text.substring(0, 300) : text;
    }
}
