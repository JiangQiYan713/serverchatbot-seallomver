package dev.serverchatbot.matrixbridge.web.skin;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.web.Players;
import dev.serverchatbot.matrixbridge.web.WebRequestHandler;
import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;

import java.util.Locale;
import java.util.Map;
import org.bukkit.plugin.Plugin;

import java.util.Base64;

/** web.skin.current / web.skin.apply through SkinsRestorer (lookups and MineSkin run off the server thread). */
public final class SkinRequests {
    private final MatrixBridgePlugin plugin;
    private final WebRequestHandler handler;

    public SkinRequests(MatrixBridgePlugin plugin, WebRequestHandler handler) {
        this.plugin = plugin;
        this.handler = handler;
    }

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
                String name = Players.name(data);
                player = Players.find(name);
                if (player == null || (!player.isOnline() && !player.hasPlayedBefore())) {
                    throw new IllegalArgumentException("该玩家从未进入过服务器");
                }
            } catch (IllegalArgumentException error) {
                plugin.sendModuleResponse(requestId, null, error.getMessage());
                return;
            }
            OfflinePlayer target = player;
            Bukkit.getScheduler().runTaskAsynchronously(plugin, () -> handler.respond(requestId, () -> work.run(target)));
        });
    }

    private interface PlayerAction {
        JsonObject run(OfflinePlayer player) throws Exception;
    }

    public void current(String requestId, JsonObject data) {
        withPlayerAsync(requestId, data, player -> SkinsRestorerSkins.current(
                player.getUniqueId(), player.getName() == null ? Players.name(data) : player.getName()));
    }

    /** Runs {@code work} off the server thread when SkinsRestorer is enabled. */
    private void libraryAsync(String requestId, boolean writing, WebRequestHandler.Action work) {
        if (!skinsRestorer()) {
            plugin.sendModuleResponse(requestId, null, "服务器没有安装 SkinsRestorer");
            return;
        }
        if (writing && !plugin.bridgeConfig().website().skinLibrary()) {
            plugin.sendModuleResponse(requestId, null, "该服务器的插件设置不允许网页修改皮肤库（website.skin-library: false）");
            return;
        }
        Bukkit.getScheduler().runTaskAsynchronously(plugin, () -> handler.respond(requestId, () -> {
            try {
                return work.run();
            } catch (ReflectiveOperationException | LinkageError | ClassCastException unsupported) {
                throw new IllegalArgumentException("这个版本的 SkinsRestorer 不支持读取皮肤库（需要 15.x）");
            }
        }));
    }

    /** web.skin.library.list: every custom skin on this server. */
    public void library(String requestId) {
        libraryAsync(requestId, false, SkinsRestorerSkins::library);
    }

    /** web.skin.library.add: {name, png, variant}. */
    public void addToLibrary(String requestId, JsonObject data) {
        byte[] png = decodePng(requestId, data);
        if (png == null) {
            return;
        }
        boolean slim = "slim".equals(Players.string(data, "variant"));
        String name = Players.string(data, "name").trim();
        libraryAsync(requestId, true, () -> {
            try {
                return SkinsRestorerSkins.addToLibrary(name, png, slim);
            } catch (IllegalArgumentException | ReflectiveOperationException | LinkageError rethrown) {
                throw rethrown;
            } catch (Exception error) {
                String message = error.getMessage() == null ? error.getClass().getSimpleName() : error.getMessage();
                throw new IllegalArgumentException("SkinsRestorer 生成皮肤失败（MineSkin）：" + message);
            }
        });
    }

    /** web.skin.library.remove: {name}. */
    public void removeFromLibrary(String requestId, JsonObject data) {
        String name = Players.string(data, "name").trim();
        libraryAsync(requestId, true, () -> SkinsRestorerSkins.removeFromLibrary(name));
    }

    private byte[] decodePng(String requestId, JsonObject data) {
        byte[] png;
        try {
            png = Base64.getDecoder().decode(Players.string(data, "png"));
        } catch (IllegalArgumentException error) {
            plugin.sendModuleResponse(requestId, null, "皮肤数据无效");
            return null;
        }
        if (png.length == 0 || png.length > 48 * 1024) {
            plugin.sendModuleResponse(requestId, null, "皮肤文件大小无效");
            return null;
        }
        return png;
    }

    public void apply(String requestId, JsonObject data) {
        byte[] png = decodePng(requestId, data);
        if (png == null) {
            return;
        }
        boolean slim = "slim".equals(Players.string(data, "variant"));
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
}
