package dev.serverchatbot.matrixbridge.web;

import dev.serverchatbot.matrixbridge.web.coreprotect.CoreProtectAccess;

import com.google.gson.JsonElement;
import com.google.gson.JsonNull;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.web.auth.AuthMeAccess;
import dev.serverchatbot.matrixbridge.web.auth.AuthMeRegister;
import dev.serverchatbot.matrixbridge.web.files.PlayerFiles;
import dev.serverchatbot.matrixbridge.web.inventory.InventoryReader;
import dev.serverchatbot.matrixbridge.web.leaderboard.AjLeaderboards;
import dev.serverchatbot.matrixbridge.web.pack.ResourcePacks;
import dev.serverchatbot.matrixbridge.web.player.PlayerInfo;
import dev.serverchatbot.matrixbridge.web.plugins.PluginReport;
import dev.serverchatbot.matrixbridge.web.skin.SkinRequests;
import org.bukkit.Bukkit;
import org.bukkit.plugin.Plugin;

import java.util.List;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;

/**
 * Answers module_request messages from the backend's module_MCwebsite.
 * Each action lives in a sub-package:
 * <ul>
 *   <li>{@code auth/}: web.auth, web.password.change (AuthMe);</li>
 *   <li>{@code player/}: web.player, web.overview (with ViaVersion's client range), web.birthday;</li>
 *   <li>{@code inventory/}: web.inventory (OpenInv for offline players);</li>
 *   <li>{@code skin/}: web.skin.current, web.skin.apply (SkinsRestorer);</li>
 *   <li>{@code files/}: web.files.list, web.files.read (the player's own data files, for exports);</li>
 *   <li>{@code plugins/}: web.plugins (every plugin, version, enabled);</li>
 *   <li>{@code pack/}: web.pack.list, web.pack.read (resource packs for item icons);</li>
 *   <li>{@code leaderboard/}: web.leaderboards (ajLeaderboards boards, top entries, the player's rank);</li>
 *   <li>{@code fawe/}: fawe.* (FastAsyncWorldEdit schematic libraries, module_FAWE; fawe.registry /
 *   fawe.validate for its editor);</li>
 * </ul>
 */
public final class WebRequestHandler {
    /** Plugins reported to the backend in hello.integrations. */
    public static final List<String> INTEGRATIONS = List.of(
            "AuthMe", "PlaceholderAPI", "dynmap", "SkinsRestorer", "Residence", "XConomy", "OpenInv", "Slimefun", "ajLeaderboards",
            "ViaVersion", "ViaBackwards", "ViaRewind", "ProtocolSupport", "Geyser-Spigot", "Parkour", "LuckPerms",
            "FastAsyncWorldEdit", "WorldEdit", "CoreProtect");

    private final MatrixBridgePlugin plugin;
    private final PlayerInfo players;
    private final InventoryReader inventories;
    private final SkinRequests skins;
    private final ResourcePacks packs;
    private final dev.serverchatbot.matrixbridge.jcoin.Jcoin jcoin;
    private final dev.serverchatbot.matrixbridge.web.perf.Performance performance;
    private final dev.serverchatbot.matrixbridge.web.fawe.FaweFiles fawe;

    public WebRequestHandler(MatrixBridgePlugin plugin) {
        this.performance = new dev.serverchatbot.matrixbridge.web.perf.Performance(plugin);
        this.plugin = plugin;
        this.players = new PlayerInfo(plugin);
        this.inventories = new InventoryReader(plugin);
        this.skins = new SkinRequests(plugin, this);
        this.packs = new ResourcePacks(plugin);
        this.jcoin = new dev.serverchatbot.matrixbridge.jcoin.Jcoin(plugin);
        this.fawe = new dev.serverchatbot.matrixbridge.web.fawe.FaweFiles(plugin.getDataFolder().toPath());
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
            case "web.register.rules" -> async(requestId, () -> AuthMeRegister.rules(data));
            case "web.register" -> async(requestId, () -> AuthMeRegister.register(data));
            case "web.player" -> withAutoOp(data, autoOp -> sync(requestId, () -> players.player(data, autoOp)));
            case "web.overview" -> sync(requestId, players::overview);
            case "web.groups" -> async(requestId, () -> dev.serverchatbot.matrixbridge.web.player.LuckPermsGroups.of(
                    Bukkit.getPluginManager().getPlugin("LuckPerms") != null, data));
            case "web.inventory" -> syncLater(requestId, () -> inventories.readWithBackpacks(data));
            case "web.plugins" -> sync(requestId, PluginReport::report);
            case "web.pack.list" -> async(requestId, () -> packs.list());
            case "web.pack.read" -> async(requestId, () -> packs.read(data));
            case "web.skin.current" -> skins.current(requestId, data);
            case "web.skin.apply" -> skins.apply(requestId, data);
            case "web.skin.of" -> skins.of(requestId, data);
            case "web.authme.names" -> async(requestId, () -> AuthMeAccess.names(data));
            case "web.leaderboards" -> leaderboards(requestId, data);
            case "web.leaderboard.page" -> async(requestId, () -> AjLeaderboards.page(Players.string(data, "board"),
                    Players.string(data, "type"), number(data, "offset", 0), number(data, "limit", 10)));
            case "web.perf" -> sync(requestId, performance::sample);
            case "web.parkour" -> async(requestId, () -> dev.serverchatbot.matrixbridge.web.leaderboard.ParkourBoards.read(
                    Players.string(data, "player"), Players.string(data, "course"), number(data, "top", 10),
                    number(data, "offset", 0), number(data, "limit", 10)));
            case "web.birthday" -> sync(requestId, () -> dev.serverchatbot.matrixbridge.web.player.Birthday.greet(plugin, data));
            case "web.residences" -> sync(requestId, () -> dev.serverchatbot.matrixbridge.web.residence.Residences.list(data));
            case "jcoin.sync" -> sync(requestId, () -> jcoin.sync(data));
            case "jcoin.check" -> sync(requestId, () -> jcoin.check(data));
            case "jcoin.notify" -> sync(requestId, () -> jcoin.notify(data));
            case "jcoin.commands" -> sync(requestId, () -> jcoin.commands(data));
            case "social.enable" -> sync(requestId, () -> plugin.social().enable(data));
            case "social.say" -> sync(requestId, () -> plugin.social().say(data));
            case "social.tell" -> sync(requestId, () -> plugin.social().tell(data));
            case "web.files.list" -> files(requestId, data, PlayerFiles::list);
            case "web.files.read" -> files(requestId, data, id -> PlayerFiles.read(id, data));
            case "fawe.info" -> async(requestId, fawe::info);
            case "fawe.owners" -> async(requestId, fawe::owners);
            case "fawe.write.chunk" -> async(requestId, () -> fawe.chunk(data));
            case "fawe.write.abort" -> async(requestId, () -> fawe.abort(data));
            case "fawe.access" -> fawe(requestId, data, fawe::access);
            case "fawe.list" -> fawe(requestId, data, fawe::list);
            case "fawe.read" -> fawe(requestId, data, target -> fawe.read(target, data));
            case "fawe.write.begin" -> fawe(requestId, data, target -> fawe.begin(target, data));
            case "fawe.write.end" -> fawe(requestId, data, target -> fawe.end(target, data));
            case "fawe.delete" -> fawe(requestId, data, target -> fawe.delete(target, data));
            case "fawe.registry" -> sync(requestId, dev.serverchatbot.matrixbridge.web.fawe.FaweRegistry::registry);
            case "fawe.validate" -> sync(requestId, () -> dev.serverchatbot.matrixbridge.web.fawe.FaweRegistry.validate(data));
            case "coreprotect.info" -> coreprotect(requestId, data, true, (rights, position, players) -> CoreProtectAccess.info(rights, position, players));
            case "coreprotect.lookup" -> coreprotect(requestId, data, false, (rights, position, players) -> CoreProtectAccess.lookup(data, rights));
            case "coreprotect.rollback" -> coreprotect(requestId, data, false, (rights, position, players) -> CoreProtectAccess.change(data, rights, false));
            case "coreprotect.restore" -> coreprotect(requestId, data, false, (rights, position, players) -> CoreProtectAccess.change(data, rights, true));
            default -> plugin.sendModuleResponse(requestId, null, "未知请求 " + action);
        }
    }

    private interface CoreProtectAction {
        JsonObject run(JsonObject rights, JsonObject position, JsonObject players) throws Exception;
    }

    /** The asker's CoreProtect rights (and position, and the names to suggest) on the server thread, the CoreProtect
     * call off it. */
    /**
     * 2.12.0-beta.22: whether LuckPerms auto-op makes data.player an OP here (not in ops.json while
     * offline), looked up off the server thread; then {@code next} runs. Straight on without LuckPerms.
     */
    private void withAutoOp(JsonObject data, java.util.function.Consumer<Boolean> next) {
        if (!dev.serverchatbot.matrixbridge.web.player.LuckPermsOp.enabled()) {
            next.accept(false);
            return;
        }
        String name = Players.string(data, "player");
        Bukkit.getScheduler().runTaskAsynchronously(plugin, () -> next.accept(
                dev.serverchatbot.matrixbridge.web.player.LuckPermsOp.isAutoOp(name, plugin.getLogger())));
    }

    private void coreprotect(String requestId, JsonObject data, boolean withPlayers, CoreProtectAction action) {
        withAutoOp(data, autoOp -> Bukkit.getScheduler().runTask(plugin, () -> {
            JsonObject rights;
            JsonObject position;
            JsonObject players;
            try {
                rights = CoreProtectAccess.permissions(data, autoOp);
                position = CoreProtectAccess.position(Players.string(data, "player"));
                players = withPlayers ? CoreProtectAccess.players() : null;
            } catch (RuntimeException error) {
                plugin.sendModuleResponse(requestId, null, error.getMessage());
                return;
            }
            async(requestId, () -> action.run(rights, position, players));
        }));
    }

    public interface Action {
        JsonObject run() throws Exception;
    }

    private interface FileAction {
        JsonObject run(UUID player) throws Exception;
    }

    public interface LaterAction {
        CompletableFuture<JsonObject> run() throws Exception;
    }

    /** Starts on the server thread; answers when the future completes. */
    private void syncLater(String requestId, LaterAction action) {
        Bukkit.getScheduler().runTask(plugin, () -> {
            CompletableFuture<JsonObject> future;
            try {
                future = action.run();
            } catch (Exception | LinkageError error) {
                respond(requestId, () -> {
                    throw error instanceof Exception exception ? exception : new IllegalStateException(error);
                });
                return;
            }
            future.whenComplete((value, failure) -> respond(requestId, () -> {
                Throwable error = failure instanceof java.util.concurrent.CompletionException wrapped
                        && wrapped.getCause() != null ? wrapped.getCause() : failure;
                if (error != null) {
                    throw error instanceof Exception exception ? exception : new IllegalStateException(error);
                }
                return value;
            }));
        });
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

    private interface FaweAction {
        JsonObject run(dev.serverchatbot.matrixbridge.web.fawe.FaweFiles.Target target) throws Exception;
    }

    /** Works out the player (permissions, FAWE limit) on the server thread, does the file work off it. */
    private void fawe(String requestId, JsonObject data, FaweAction action) {
        Bukkit.getScheduler().runTask(plugin, () -> {
            dev.serverchatbot.matrixbridge.web.fawe.FaweFiles.Target target;
            try {
                target = fawe.target(data);
            } catch (IllegalArgumentException error) {
                plugin.sendModuleResponse(requestId, null, error.getMessage());
                return;
            } catch (Exception | LinkageError error) {
                respond(requestId, () -> {
                    throw error instanceof Exception exception ? exception : new IllegalStateException(error);
                });
                return;
            }
            async(requestId, () -> action.run(target));
        });
    }

    /** Finds the player on the server thread, queries ajLeaderboards off it. */
    private void leaderboards(String requestId, JsonObject data) {
        Bukkit.getScheduler().runTask(plugin, () -> {
            org.bukkit.OfflinePlayer player;
            try {
                player = Players.string(data, "player").isBlank() ? null : Players.find(Players.name(data));
            } catch (IllegalArgumentException error) {
                plugin.sendModuleResponse(requestId, null, error.getMessage());
                return;
            }
            String type = Players.string(data, "type");
            int top = data.has("top") && data.get("top").isJsonPrimitive() ? data.get("top").getAsInt() : 10;
            async(requestId, () -> AjLeaderboards.read(player, type, top));
        });
    }

    private static int number(JsonObject data, String key, int fallback) {
        try {
            return data.has(key) && data.get(key).isJsonPrimitive() ? data.get(key).getAsInt() : fallback;
        } catch (NumberFormatException | UnsupportedOperationException error) {
            return fallback;
        }
    }

    public void respond(String requestId, Action action) {
        try {
            plugin.sendModuleResponse(requestId, action.run(), null);
        } catch (IllegalArgumentException error) {
            plugin.sendModuleResponse(requestId, null, error.getMessage());
        } catch (Exception | LinkageError error) {
            plugin.getLogger().log(java.util.logging.Level.WARNING, "处理网页请求失败: " + error, error);
            plugin.sendModuleResponse(requestId, null,
                    "插件内部错误（" + error.getClass().getSimpleName() + "，详见游戏服务器控制台）");
        }
    }
}
