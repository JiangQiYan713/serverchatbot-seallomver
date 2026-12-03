package dev.serverchatbot.matrixbridge.web;

import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.web.auth.AuthMeAccess;
import dev.serverchatbot.matrixbridge.web.files.PlayerFiles;
import dev.serverchatbot.matrixbridge.web.inventory.InventoryReader;
import dev.serverchatbot.matrixbridge.web.player.PlayerInfo;
import dev.serverchatbot.matrixbridge.web.skin.SkinRequests;
import org.bukkit.Bukkit;
import org.bukkit.plugin.Plugin;

import java.util.List;
import java.util.UUID;

/**
 * Answers module_request messages from the backend's module_MCwebsite.
 * Each action lives in a sub-package:
 * <ul>
 *   <li>{@code auth/}: web.auth, web.password.change (AuthMe);</li>
 *   <li>{@code player/}: web.player, web.overview;</li>
 *   <li>{@code inventory/}: web.inventory (OpenInv for offline players);</li>
 *   <li>{@code skin/}: web.skin.current, web.skin.apply (SkinsRestorer);</li>
 *   <li>{@code files/}: web.files.list, web.files.read (the player's own data files, for exports).</li>
 * </ul>
 */
public final class WebRequestHandler {
    /** Plugins reported to the backend in hello.integrations. */
    public static final List<String> INTEGRATIONS = List.of(
            "AuthMe", "PlaceholderAPI", "dynmap", "SkinsRestorer", "Residence", "XConomy", "OpenInv");

    private final MatrixBridgePlugin plugin;
    private final PlayerInfo players;
    private final InventoryReader inventories;
    private final SkinRequests skins;

    public WebRequestHandler(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
        this.players = new PlayerInfo(plugin);
        this.inventories = new InventoryReader(plugin);
        this.skins = new SkinRequests(plugin, this);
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
        String requestId = Players.string(payload, "requestId");
        String action = Players.string(payload, "action");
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
            case "web.auth" -> async(requestId, () -> AuthMeAccess.authenticate(data));
            case "web.password.change" -> async(requestId, () -> AuthMeAccess.changePassword(data));
            case "web.player" -> sync(requestId, () -> players.player(data));
            case "web.overview" -> sync(requestId, players::overview);
            case "web.inventory" -> sync(requestId, () -> inventories.read(data));
            case "web.skin.current" -> skins.current(requestId, data);
            case "web.skin.apply" -> skins.apply(requestId, data);
            case "web.files.list" -> files(requestId, data, PlayerFiles::list);
            case "web.files.read" -> files(requestId, data, id -> PlayerFiles.read(id, data));
            default -> plugin.sendModuleResponse(requestId, null, "未知请求 " + action);
        }
    }

    public interface Action {
        JsonObject run() throws Exception;
    }

    private interface FileAction {
        JsonObject run(UUID player) throws Exception;
    }

    private void sync(String requestId, Action action) {
        Bukkit.getScheduler().runTask(plugin, () -> respond(requestId, action));
    }

    private void async(String requestId, Action action) {
        Bukkit.getScheduler().runTaskAsynchronously(plugin, () -> respond(requestId, action));
    }

    /** Finds (and saves) the player on the server thread, reads the files off it. */
    private void files(String requestId, JsonObject data, FileAction action) {
        Bukkit.getScheduler().runTask(plugin, () -> {
            UUID id;
            try {
                id = PlayerFiles.prepare(data);
            } catch (IllegalArgumentException error) {
                plugin.sendModuleResponse(requestId, null, error.getMessage());
                return;
            }
            async(requestId, () -> action.run(id));
        });
    }

    public void respond(String requestId, Action action) {
        try {
            plugin.sendModuleResponse(requestId, action.run(), null);
        } catch (IllegalArgumentException error) {
            plugin.sendModuleResponse(requestId, null, error.getMessage());
        } catch (Exception | LinkageError error) {
            plugin.getLogger().warning("处理网页请求失败: " + error);
            plugin.sendModuleResponse(requestId, null, "插件内部错误");
        }
    }
}
