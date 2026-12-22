package dev.serverchatbot.matrixbridge.web.fawe;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.web.Players;
import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;
import org.bukkit.plugin.Plugin;

import java.lang.reflect.Field;
import java.nio.file.Path;
import java.util.Base64;
import java.util.Collection;
import java.util.Map;
import java.util.UUID;

/**
 * fawe.* (2.12.0-beta.9, module_FAWE): FastAsyncWorldEdit's schematic libraries for the website. FAWE is read by
 * reflection (optional, and its API classes stay out of the plugin jar): the schematics folder
 * ({@code WorldEdit#getSchematicsFolderPath}), {@code paths.per-player-schematics} and the per-player limits
 * ({@code limits.<group>.schem-file-size-limit} kB / {@code schem-file-num-limit}, by the player's
 * {@code fawe.limit.<group>} permissions; {@code fawe.limit.unlimited} = none). A player who is offline gets the
 * {@code default} group's limits, which every player has at least.
 *
 * <p>The website's own quota comes with each upload; the stricter one is used, and FAWE's is applied here again,
 * so the backend cannot give more room than FAWE allows.
 */
public final class FaweFiles {
    public static final String PLUGIN = "FastAsyncWorldEdit";
    static final String SAVE = "worldedit.schematic.save";
    static final String LOAD = "worldedit.schematic.load";
    static final String LIST = "worldedit.schematic.list";
    static final String DELETE = "worldedit.schematic.delete";

    private final Path temp;
    private SchemLibrary library;

    public FaweFiles(Path dataFolder) {
        this.temp = dataFolder.resolve("fawe-uploads");
    }

    /** Who a request is about, worked out on the server thread. owner == null: the shared folder. */
    public record Target(UUID owner, String name, boolean online, boolean canSave, boolean canLoad, boolean canList,
                         boolean canDelete, SchemLibrary.Quota limit, String limitSource) {
    }

    static Plugin fawe() {
        Plugin plugin = Bukkit.getPluginManager().getPlugin(PLUGIN);
        if (plugin == null || !plugin.isEnabled()) {
            throw new IllegalArgumentException("服务器没有安装 FastAsyncWorldEdit");
        }
        return plugin;
    }

    private static Class<?> type(Plugin fawe, String name) throws ClassNotFoundException {
        return Class.forName(name, true, fawe.getClass().getClassLoader());
    }

    private static Object settings(Plugin fawe) throws ReflectiveOperationException {
        return type(fawe, "com.fastasyncworldedit.core.configuration.Settings").getMethod("settings").invoke(null);
    }

    static boolean perPlayer(Plugin fawe) throws ReflectiveOperationException {
        Object settings = settings(fawe);
        Object paths = settings.getClass().getField("PATHS").get(settings);
        return paths.getClass().getField("PER_PLAYER_SCHEMATICS").getBoolean(paths);
    }

    static Path folder(Plugin fawe) throws ReflectiveOperationException {
        Class<?> worldEdit = type(fawe, "com.sk89q.worldedit.WorldEdit");
        Object instance = worldEdit.getMethod("getInstance").invoke(null);
        return ((Path) worldEdit.getMethod("getSchematicsFolderPath").invoke(instance)).toAbsolutePath().normalize();
    }

    /** limits.default (LIMITS block) or a player's FaweLimit: both have the two fields. */
    static SchemLibrary.Quota quota(Object limit) throws ReflectiveOperationException {
        return new SchemLibrary.Quota(unlimited(intField(limit, "SCHEM_FILE_SIZE_LIMIT")),
                (int) unlimited(intField(limit, "SCHEM_FILE_NUM_LIMIT")));
    }

    private static int intField(Object target, String name) throws ReflectiveOperationException {
        Field field = target.getClass().getField(name);
        return field.getInt(target);
    }

    /** FAWE: -1 (or less) = no limit; fawe.limit.unlimited gives Integer.MAX_VALUE. */
    static long unlimited(int value) {
        return value < 0 || value == Integer.MAX_VALUE ? -1 : value;
    }

    static SchemLibrary.Quota defaultLimit(Plugin fawe) throws ReflectiveOperationException {
        Object settings = settings(fawe);
        Object limits = settings.getClass().getField("LIMITS").get(settings);
        Object group = limits.getClass().getMethod("get", String.class).invoke(limits, "default");
        return group == null ? SchemLibrary.Quota.NONE : quota(group);
    }

    static SchemLibrary.Quota playerLimit(Plugin fawe, Player player) throws ReflectiveOperationException {
        Object actor = type(fawe, "com.sk89q.worldedit.bukkit.BukkitAdapter").getMethod("adapt", Player.class)
                .invoke(null, player);
        Object settings = settings(fawe);
        Class<?> actorType = type(fawe, "com.sk89q.worldedit.extension.platform.Actor");
        Object limit = settings.getClass().getMethod("getLimit", actorType).invoke(settings, actor);
        return quota(limit);
    }

    synchronized SchemLibrary library() throws ReflectiveOperationException {
        Path root = folder(fawe());
        if (library == null || !library.root().equals(root)) {
            library = new SchemLibrary(root, temp);
        }
        return library;
    }

    // ------------------------------------------------------------ server thread

    /**
     * {player} or {shared: true}. The player must have joined before (their library is their UUID folder); the
     * shared folder needs nothing (the website only asks for it for owners).
     */
    public Target target(JsonObject data) throws ReflectiveOperationException {
        Plugin fawe = fawe();
        if (data.has("shared") && data.get("shared").getAsBoolean()) {
            return new Target(null, "", false, true, true, true, true, SchemLibrary.Quota.NONE, "shared");
        }
        if (!perPlayer(fawe)) {
            throw new IllegalArgumentException("FAWE 没有开启每个玩家独立的结构文件夹（config.yml 的 paths.per-player-schematics）");
        }
        String owner = Players.string(data, "owner");
        OfflinePlayer player;
        if (!owner.isBlank()) {
            player = Bukkit.getOfflinePlayer(UUID.fromString(owner));
        } else {
            player = Players.find(Players.name(data));
            if (!Players.joinedBefore(player)) {
                throw new IllegalArgumentException("该玩家从未进入过这台服务器");
            }
        }
        Player online = player.getPlayer();
        if (online != null) {
            return new Target(player.getUniqueId(), online.getName(), true, online.hasPermission(SAVE),
                    online.hasPermission(LOAD), online.hasPermission(LIST), online.hasPermission(DELETE),
                    playerLimit(fawe, online), "online");
        }
        String name = player.getName() != null ? player.getName() : player.getUniqueId().toString();
        return new Target(player.getUniqueId(), name, false, false, false, false, false, defaultLimit(fawe), "default");
    }

    // ------------------------------------------------------------ any thread

    /** fawe.info: FAWE's version, mode, folder and default limits. */
    public JsonObject info() throws ReflectiveOperationException {
        Plugin fawe = fawe();
        JsonObject result = new JsonObject();
        result.addProperty("version", fawe.getDescription().getVersion());
        result.addProperty("perPlayer", perPlayer(fawe));
        Path folder = folder(fawe);
        Path server = Bukkit.getWorldContainer().toPath().toAbsolutePath().normalize();
        result.addProperty("folder", (folder.startsWith(server) ? server.relativize(folder) : folder.getFileName())
                .toString().replace('\\', '/'));
        result.add("defaultLimit", json(defaultLimit(fawe)));
        result.addProperty("maxFile", SchemLibrary.MAX_FILE);
        result.add("protection", protection(fawe));
        return result;
    }

    /**
     * How FAWE itself guards edits in game (shown to OPs, read-only): region-restrictions (players edit only
     * where a protection plugin lets them build, unless they have fawe.&lt;plugin&gt; bypass permissions), the
     * mode (MEMBER / OWNER), the limit groups (fawe.limit.&lt;group&gt;) and the default group's inventory-mode
     * (0 creative, 1 inventory for removing and placing, 2 inventory for placing). Fields missing in other
     * FAWE versions are left out.
     */
    static JsonObject protection(Plugin fawe) {
        JsonObject result = new JsonObject();
        try {
            Object settings = settings(fawe);
            result.addProperty("regionRestrictions", settings.getClass().getField("REGION_RESTRICTIONS").getBoolean(settings));
            Object options = settings.getClass().getField("REGION_RESTRICTIONS_OPTIONS").get(settings);
            result.addProperty("mode", String.valueOf(options.getClass().getField("MODE").get(options)));
            Object limits = settings.getClass().getField("LIMITS").get(settings);
            JsonArray groups = new JsonArray();
            for (Object name : (Collection<?>) limits.getClass().getMethod("getSections").invoke(limits)) {
                groups.add(String.valueOf(name));
            }
            result.add("groups", groups);
            Object group = limits.getClass().getMethod("get", String.class).invoke(limits, "default");
            if (group != null) {
                result.addProperty("inventoryMode", intField(group, "INVENTORY_MODE"));
            }
        } catch (ReflectiveOperationException | RuntimeException error) {
            result.addProperty("error", String.valueOf(error.getMessage()));
        }
        return result;
    }

    /** fawe.access: the player's permissions, FAWE limit and what their library holds. */
    public JsonObject access(Target target) throws Exception {
        JsonObject result = describe(target);
        SchemLibrary.Usage usage = library().usage(target.owner());
        result.add("usage", json(usage));
        return result;
    }

    /** fawe.list: one library's files. */
    public JsonObject list(Target target) throws Exception {
        JsonObject result = describe(target);
        SchemLibrary library = library();
        JsonArray files = new JsonArray();
        for (Map<String, Object> file : library.list(target.owner())) {
            JsonObject row = new JsonObject();
            row.addProperty("name", (String) file.get("name"));
            row.addProperty("size", (Long) file.get("size"));
            row.addProperty("modified", (Long) file.get("modified"));
            files.add(row);
        }
        result.add("files", files);
        result.add("usage", json(library.usage(target.owner())));
        return result;
    }

    /** fawe.owners: every library (UUID folders) with its usage, and the shared folder's. */
    public JsonObject owners() throws Exception {
        SchemLibrary library = library();
        JsonArray owners = new JsonArray();
        for (UUID id : library.owners()) {
            JsonObject row = new JsonObject();
            row.addProperty("owner", id.toString());
            OfflinePlayer player = Bukkit.getOfflinePlayer(id);
            row.addProperty("name", player.getName() != null ? player.getName() : "");
            row.add("usage", json(library.usage(id)));
            owners.add(row);
        }
        JsonObject result = new JsonObject();
        result.add("owners", owners);
        result.add("shared", json(library.usage(null)));
        return result;
    }

    /** fawe.read {name, offset, length}: one chunk (base64). */
    public JsonObject read(Target target, JsonObject data) throws Exception {
        SchemLibrary.Chunk chunk = library().read(target.owner(), Players.string(data, "name"),
                data.has("offset") ? data.get("offset").getAsLong() : 0,
                data.has("length") ? data.get("length").getAsInt() : SchemLibrary.MAX_CHUNK);
        JsonObject result = new JsonObject();
        result.addProperty("size", chunk.size());
        result.addProperty("offset", chunk.offset());
        result.addProperty("data", Base64.getEncoder().encodeToString(chunk.data()));
        result.addProperty("eof", chunk.eof());
        result.addProperty("modified", chunk.modified());
        return result;
    }

    /** fawe.write.begin {name, size, overwrite, quota {sizeKb, files}}: the website's quota and FAWE's, stricter. */
    public JsonObject begin(Target target, JsonObject data) throws Exception {
        SchemLibrary.Quota quota = target.limit().min(quota(data));
        String token = library().begin(target.owner(), Players.string(data, "name"),
                data.has("size") ? data.get("size").getAsLong() : 0,
                data.has("overwrite") && data.get("overwrite").getAsBoolean(), quota);
        JsonObject result = new JsonObject();
        result.addProperty("token", token);
        result.addProperty("chunk", SchemLibrary.MAX_CHUNK);
        result.add("quota", json(quota));
        return result;
    }

    /** fawe.write.chunk {token, offset, data}: no player needed (the token is the upload). */
    public JsonObject chunk(JsonObject data) throws Exception {
        byte[] bytes = Base64.getDecoder().decode(Players.string(data, "data"));
        long written = library().chunk(Players.string(data, "token"),
                data.has("offset") ? data.get("offset").getAsLong() : -1, bytes);
        JsonObject result = new JsonObject();
        result.addProperty("written", written);
        return result;
    }

    /** fawe.write.end {token, sha256, quota}: checked and moved into the library. */
    public JsonObject end(Target target, JsonObject data) throws Exception {
        SchemLibrary.Quota quota = target.limit().min(quota(data));
        Path saved = library().finish(Players.string(data, "token"), Players.string(data, "sha256"), target.owner(), quota);
        JsonObject result = new JsonObject();
        result.addProperty("name", saved.getFileName().toString());
        result.add("usage", json(library().usage(target.owner())));
        return result;
    }

    public JsonObject abort(JsonObject data) throws Exception {
        library().abort(Players.string(data, "token"));
        return new JsonObject();
    }

    /** fawe.delete {name}. */
    public JsonObject delete(Target target, JsonObject data) throws Exception {
        boolean deleted = library().delete(target.owner(), Players.string(data, "name"));
        if (!deleted) {
            throw new IllegalArgumentException("没有这个文件");
        }
        JsonObject result = new JsonObject();
        result.add("usage", json(library().usage(target.owner())));
        return result;
    }

    // ------------------------------------------------------------ JSON

    private static JsonObject describe(Target target) {
        JsonObject result = new JsonObject();
        result.addProperty("owner", target.owner() != null ? target.owner().toString() : "");
        result.addProperty("name", target.name());
        result.addProperty("online", target.online());
        JsonObject permissions = new JsonObject();
        permissions.addProperty("save", target.canSave());
        permissions.addProperty("load", target.canLoad());
        permissions.addProperty("list", target.canList());
        permissions.addProperty("delete", target.canDelete());
        result.add("permissions", permissions);
        result.add("limit", json(target.limit()));
        result.addProperty("limitSource", target.limitSource());
        return result;
    }

    static SchemLibrary.Quota quota(JsonObject data) {
        JsonObject quota = data.has("quota") && data.get("quota").isJsonObject() ? data.getAsJsonObject("quota") : null;
        if (quota == null) {
            return SchemLibrary.Quota.NONE;
        }
        long size = quota.has("sizeKb") ? quota.get("sizeKb").getAsLong() : -1;
        int files = quota.has("files") ? quota.get("files").getAsInt() : -1;
        return new SchemLibrary.Quota(size, files);
    }

    static JsonObject json(SchemLibrary.Quota quota) {
        JsonObject result = new JsonObject();
        result.addProperty("sizeKb", quota.sizeKb());
        result.addProperty("files", quota.files());
        return result;
    }

    static JsonObject json(SchemLibrary.Usage usage) {
        JsonObject result = new JsonObject();
        result.addProperty("bytes", usage.bytes());
        result.addProperty("files", usage.files());
        return result;
    }
}
