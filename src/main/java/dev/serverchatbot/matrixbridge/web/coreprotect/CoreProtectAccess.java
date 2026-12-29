package dev.serverchatbot.matrixbridge.web.coreprotect;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.web.Players;
import org.bukkit.Bukkit;
import org.bukkit.Location;
import org.bukkit.Material;
import org.bukkit.OfflinePlayer;
import org.bukkit.World;
import org.bukkit.entity.Player;
import org.bukkit.plugin.Plugin;

import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

/**
 * coreprotect.* (2.12.0-beta.14, module_coreprotect): CoreProtect lookups, rollbacks and restores through its API
 * (the legacy calls every version since API 6 has, found by reflection so the plugin needs no CoreProtect at build
 * time and works without it).
 *
 * <p>Who may: the backend sends {@code player} (the website account) and {@code owner} (an elevated owner of the
 * website, who may do everything). Anyone else needs, on this server, coreprotect.lookup / .rollback / .restore:
 * online as Bukkit sees it, offline when they are OP (CoreProtect gives these nodes to OPs by default).
 * {@link #permissions} runs on the server thread, the CoreProtect calls off it (they query the database).
 *
 * <p>2.12.0-beta.16: a request with {@code kind} (CoreProtect's {@code a:}: block, click, kill, container, item,
 * inventory, chat, command, session, sign, username) goes through {@link CoreProtectLookup} on CoreProtect CE 23+;
 * older CoreProtect does block / click / kill, rollbacks and restores do block / kill (CoreProtect's own API has no
 * other rollbacks). A request without {@code kind} (module_coreprotect 1.0.0-beta.1) works as before.
 */
public final class CoreProtectAccess {
    public static final String PLUGIN = "CoreProtect";
    private static final Pattern USER = Pattern.compile("#?[A-Za-z0-9_]{1,16}");
    private static final int MAX_TIME = 10 * 365 * 86400;
    private static final int MAX_RADIUS = 500;
    private static final int MAX_ROWS = 20000;
    private static final int MAX_PAGE = 100;
    private static final int MAX_KNOWN = 3000;
    private static final String[] ACTIONS = {"break", "place", "interact", "kill"};

    private CoreProtectAccess() {
    }

    // ------------------------------------------------------------ server thread

    /** What the asker may do here: {lookup, rollback, restore}. */
    public static JsonObject permissions(JsonObject data) {
        return permissions(data, false);
    }

    /** {@code autoOp}: LuckPerms makes the (offline) asker an OP here (2.12.0-beta.22). */
    public static JsonObject permissions(JsonObject data, boolean autoOp) {
        JsonObject result = new JsonObject();
        boolean owner = data.has("owner") && data.get("owner").getAsBoolean();
        String name = Players.string(data, "player");
        Player online = name.isBlank() ? null : Bukkit.getPlayerExact(name);
        boolean op = false;
        if (online == null && !owner && !name.isBlank()) {
            OfflinePlayer offline = Players.find(name);
            op = autoOp || (offline != null && Players.isOp(offline));
        }
        for (String node : new String[]{"lookup", "rollback", "restore"}) {
            boolean allowed = owner || (online != null ? online.hasPermission("coreprotect." + node) : op);
            result.addProperty(node, allowed);
        }
        result.addProperty("source", owner ? "owner" : online != null ? "online" : op ? "op" : "none");
        return result;
    }

    /** The asker's position when they are online (to centre a lookup on them), else nothing. */
    public static JsonObject position(String name) {
        Player online = name.isBlank() ? null : Bukkit.getPlayerExact(name);
        if (online == null) {
            return null;
        }
        Location at = online.getLocation();
        JsonObject result = new JsonObject();
        result.addProperty("world", at.getWorld() == null ? "" : at.getWorld().getName());
        result.addProperty("x", at.getBlockX());
        result.addProperty("y", at.getBlockY());
        result.addProperty("z", at.getBlockZ());
        return result;
    }

    /** Names to suggest for the player fields: who is online now, and who played here before (latest first). */
    public static JsonObject players() {
        JsonObject result = new JsonObject();
        JsonArray online = new JsonArray();
        for (Player player : Bukkit.getOnlinePlayers()) {
            online.add(player.getName());
        }
        result.add("online", online);
        List<OfflinePlayer> known = new ArrayList<>(List.of(Bukkit.getOfflinePlayers()));
        known.sort((a, b) -> Long.compare(b.getLastPlayed(), a.getLastPlayed()));
        JsonArray names = new JsonArray();
        for (OfflinePlayer player : known) {
            if (names.size() >= MAX_KNOWN) {
                break;
            }
            if (player.getName() != null && !player.isOnline()) {
                names.add(player.getName());
            }
        }
        result.add("known", names);
        return result;
    }

    // ------------------------------------------------------------ any thread

    /** coreprotect.info: installed / enabled / versions, worlds, the asker's rights and position. */
    public static JsonObject info(JsonObject rights, JsonObject position) throws ReflectiveOperationException {
        return info(rights, position, null);
    }

    /** coreprotect.info with the names to suggest ({@link #players}) and the kinds this CoreProtect can look up. */
    public static JsonObject info(JsonObject rights, JsonObject position, JsonObject players) throws ReflectiveOperationException {
        JsonObject result = new JsonObject();
        Plugin plugin = Bukkit.getPluginManager().getPlugin(PLUGIN);
        result.addProperty("installed", plugin != null);
        if (plugin == null) {
            return result;
        }
        result.addProperty("version", plugin.getDescription().getVersion());
        Object api = api(plugin);
        result.addProperty("enabled", api != null && (Boolean) api.getClass().getMethod("isEnabled").invoke(api));
        if (api != null) {
            result.addProperty("apiVersion", (Integer) api.getClass().getMethod("APIVersion").invoke(api));
            result.addProperty("partial", partial(api) != null);
            JsonArray kinds = new JsonArray();
            if (CoreProtectLookup.options(api) != null) {
                CoreProtectLookup.KINDS.keySet().forEach(kinds::add);
            } else {
                List.of("block", "click", "kill").forEach(kinds::add);
            }
            result.add("kinds", kinds);
            JsonArray changeable = new JsonArray();
            List.of("block", "kill").forEach(changeable::add);
            result.add("changeKinds", changeable);
        }
        if (players != null) {
            result.add("players", players);
        }
        JsonArray worlds = new JsonArray();
        for (World world : Bukkit.getWorlds()) {
            worlds.add(world.getName());
        }
        result.add("worlds", worlds);
        result.add("rights", rights);
        if (position != null) {
            result.add("position", position);
        }
        return result;
    }

    /** coreprotect.lookup: one page of block changes (newest first). */
    public static JsonObject lookup(JsonObject data, JsonObject rights) throws ReflectiveOperationException {
        require(rights, "lookup");
        Object api = enabledApi();
        int page = Math.max(0, number(data, "page", 0, 0, 100000));
        int perPage = number(data, "perPage", 50, 1, MAX_PAGE);
        Class<?> options = data.has("kind") ? CoreProtectLookup.options(api) : null;
        if (options != null) {
            return CoreProtectLookup.lookup(api, options, data, MAX_TIME, MAX_RADIUS, page, perPage);
        }
        Filter filter = Filter.of(data, false);
        List<?> rows;
        boolean more;
        Method partial = partial(api);
        if (partial != null) {
            rows = (List<?>) partial.invoke(api, filter.time, filter.users, filter.excludeUsers, filter.blocks,
                    filter.excludeBlocks, filter.actions, filter.radius, filter.location, page * perPage, perPage + 1);
            more = rows != null && rows.size() > perPage;
        } else {
            List<?> all = legacy(api, "performLookup", filter);
            int from = Math.min(all.size(), page * perPage);
            rows = all.subList(from, Math.min(all.size(), Math.min(MAX_ROWS, from + perPage + 1)));
            more = rows.size() > perPage;
        }
        JsonArray list = new JsonArray();
        Method parse = api.getClass().getMethod("parseResult", String[].class);
        int count = 0;
        for (Object row : rows == null ? List.of() : rows) {
            if (count++ >= perPage) {
                break;
            }
            list.add(parsed(parse.invoke(api, (Object) row)));
        }
        JsonObject result = new JsonObject();
        result.add("rows", list);
        result.addProperty("page", page);
        result.addProperty("more", more);
        if (data.has("kind")) {
            result.addProperty("kind", Players.string(data, "kind"));
        }
        return result;
    }

    /** coreprotect.rollback / coreprotect.restore: returns how many changes CoreProtect undid / redid. */
    public static JsonObject change(JsonObject data, JsonObject rights, boolean restore) throws ReflectiveOperationException {
        require(rights, restore ? "restore" : "rollback");
        Object api = enabledApi();
        Filter filter = Filter.of(data, true);
        List<?> rows = legacy(api, restore ? "performRestore" : "performRollback", filter);
        JsonObject result = new JsonObject();
        result.addProperty("changed", rows == null ? 0 : rows.size());
        return result;
    }

    // ------------------------------------------------------------ helpers

    private static void require(JsonObject rights, String node) {
        if (rights == null || !rights.has(node) || !rights.get(node).getAsBoolean()) {
            throw new IllegalArgumentException("你在这台服务器上没有 coreprotect." + node + " 权限");
        }
    }

    private static Object api(Plugin plugin) throws ReflectiveOperationException {
        if (!plugin.isEnabled()) {
            return null;
        }
        return plugin.getClass().getMethod("getAPI").invoke(plugin);
    }

    private static Object enabledApi() throws ReflectiveOperationException {
        Plugin plugin = Bukkit.getPluginManager().getPlugin(PLUGIN);
        if (plugin == null) {
            throw new IllegalArgumentException("这台服务器没有安装 CoreProtect");
        }
        Object api = api(plugin);
        if (api == null || !(Boolean) api.getClass().getMethod("isEnabled").invoke(api)) {
            throw new IllegalArgumentException("CoreProtect 没有启用（或它的 API 被关闭：config.yml 的 api-enabled）");
        }
        return api;
    }

    private static Method partial(Object api) {
        try {
            return api.getClass().getMethod("performPartialLookup", int.class, List.class, List.class, List.class,
                    List.class, List.class, int.class, Location.class, int.class, int.class);
        } catch (NoSuchMethodException error) {
            return null;
        }
    }

    private static List<?> legacy(Object api, String name, Filter filter) throws ReflectiveOperationException {
        Method method = api.getClass().getMethod(name, int.class, List.class, List.class, List.class, List.class,
                List.class, int.class, Location.class);
        return (List<?>) method.invoke(api, filter.time, filter.users, filter.excludeUsers, filter.blocks,
                filter.excludeBlocks, filter.actions, filter.radius, filter.location);
    }

    private static JsonObject parsed(Object result) throws ReflectiveOperationException {
        Class<?> type = result.getClass();
        JsonObject row = new JsonObject();
        row.addProperty("player", String.valueOf(type.getMethod("getPlayer").invoke(result)));
        long time;
        try {
            time = (Long) type.getMethod("getTimestamp").invoke(result);
        } catch (NoSuchMethodException error) {
            time = ((Integer) type.getMethod("getTime").invoke(result)) * 1000L;
        }
        row.addProperty("time", time);
        int action = (Integer) type.getMethod("getActionId").invoke(result);
        row.addProperty("action", action >= 0 && action < ACTIONS.length ? ACTIONS[action] : String.valueOf(action));
        Object material = type.getMethod("getType").invoke(result);
        row.addProperty("block", material == null ? "" : ((Material) material).getKey().toString());
        row.addProperty("target", row.get("block").getAsString());
        row.addProperty("world", String.valueOf(type.getMethod("worldName").invoke(result)));
        row.addProperty("x", (Integer) type.getMethod("getX").invoke(result));
        row.addProperty("y", (Integer) type.getMethod("getY").invoke(result));
        row.addProperty("z", (Integer) type.getMethod("getZ").invoke(result));
        row.addProperty("rolledBack", (Boolean) type.getMethod("isRolledBack").invoke(result));
        return row;
    }

    static int number(JsonObject data, String key, int fallback, int low, int high) {
        if (!data.has(key) || data.get(key).isJsonNull()) {
            return fallback;
        }
        int value;
        try {
            value = data.get(key).getAsInt();
        } catch (RuntimeException error) {
            throw new IllegalArgumentException(key + " 必须是整数");
        }
        if (value < low || value > high) {
            throw new IllegalArgumentException(key + " 必须在 " + low + "–" + high + " 之间");
        }
        return value;
    }

    static List<String> users(JsonObject data, String key) {
        List<String> result = new ArrayList<>();
        if (data.has(key) && data.get(key).isJsonArray()) {
            for (JsonElement element : data.getAsJsonArray(key)) {
                String name = element.getAsString().strip();
                if (!USER.matcher(name).matches()) {
                    throw new IllegalArgumentException("玩家名无效：" + name);
                }
                result.add(name);
            }
        }
        if (result.size() > 20) {
            throw new IllegalArgumentException("一次最多 20 个玩家");
        }
        return result;
    }

    static String text(JsonObject data, String key, String fallback) {
        if (!data.has(key) || data.get(key).isJsonNull()) {
            return fallback;
        }
        String value = data.get(key).getAsString().strip();
        return value.isEmpty() ? fallback : value;
    }

    /** The centre of a radius: world, x, y and z are all needed (no guessed height). */
    static Location location(JsonObject data) {
        World world = Bukkit.getWorld(Players.string(data, "world"));
        if (world == null) {
            throw new IllegalArgumentException(Players.string(data, "world").isBlank()
                    ? "填了半径就必须选世界" : "没有这个世界：" + Players.string(data, "world"));
        }
        for (String axis : new String[]{"x", "y", "z"}) {
            if (!data.has(axis) || data.get(axis).isJsonNull()) {
                throw new IllegalArgumentException("填了半径就必须填坐标 " + axis);
            }
        }
        return new Location(world, number(data, "x", 0, -30000000, 30000000), number(data, "y", 64, -2048, 4096),
                number(data, "z", 0, -30000000, 30000000));
    }

    @SuppressWarnings("deprecation")
    private static List<Object> entities(JsonObject data, String key) {
        List<Object> result = new ArrayList<>();
        if (data.has(key) && data.get(key).isJsonArray()) {
            for (JsonElement element : data.getAsJsonArray(key)) {
                String name = element.getAsString().strip().toLowerCase(Locale.ROOT).replaceFirst("^minecraft:", "");
                org.bukkit.entity.EntityType type = org.bukkit.entity.EntityType.fromName(name);
                if (type == null) {
                    throw new IllegalArgumentException("没有这种实体：" + name);
                }
                result.add(type);
            }
        }
        if (result.size() > 50) {
            throw new IllegalArgumentException("一次最多 50 种实体");
        }
        return result;
    }

    private static List<Object> blocks(JsonObject data, String key) {
        List<Object> result = new ArrayList<>();
        if (data.has(key) && data.get(key).isJsonArray()) {
            for (JsonElement element : data.getAsJsonArray(key)) {
                String name = element.getAsString().strip().toLowerCase(Locale.ROOT);
                Material material = Material.matchMaterial(name);
                if (material == null) {
                    throw new IllegalArgumentException("没有这种方块：" + name);
                }
                result.add(material);
            }
        }
        if (result.size() > 50) {
            throw new IllegalArgumentException("一次最多 50 种方块");
        }
        return result;
    }

    /** One lookup / rollback filter. A rollback / restore must name players or a radius (never the whole server). */
    private record Filter(int time, List<String> users, List<String> excludeUsers, List<Object> blocks,
                          List<Object> excludeBlocks, List<Integer> actions, int radius, Location location) {
        static Filter of(JsonObject data, boolean changing) {
            int time = CoreProtectAccess.number(data, "time", 0, 0, MAX_TIME);
            if (time <= 0) {
                throw new IllegalArgumentException("请选择时间范围（必填）");
            }
            int radius = CoreProtectAccess.number(data, "radius", 0, 0, MAX_RADIUS);
            Location location = null;
            if (radius > 0) {
                location = data.has("kind") ? CoreProtectAccess.location(data) : legacyLocation(data);
            }
            if (data.has("kind")) {
                return ofKind(data, changing, time, radius, location);
            }
            List<Integer> actions = new ArrayList<>();
            if (data.has("actions") && data.get("actions").isJsonArray()) {
                for (JsonElement element : data.getAsJsonArray("actions")) {
                    int index = List.of(ACTIONS).indexOf(element.getAsString());
                    if (index < 0) {
                        throw new IllegalArgumentException("未知操作：" + element.getAsString());
                    }
                    actions.add(index);
                }
            }
            List<String> users = CoreProtectAccess.users(data, "users");
            if (changing && users.isEmpty() && radius == 0) {
                throw new IllegalArgumentException("回滚 / 恢复必须指定玩家或半径，不能对整个服务器操作");
            }
            return new Filter(time, users, CoreProtectAccess.users(data, "excludeUsers"), CoreProtectAccess.blocks(data, "blocks"),
                    CoreProtectAccess.blocks(data, "excludeBlocks"), actions, radius, location);
        }

        /** module_coreprotect 1.0.0-beta.1: y defaults to 64. */
        private static Location legacyLocation(JsonObject data) {
            World world = Bukkit.getWorld(Players.string(data, "world"));
            if (world == null) {
                throw new IllegalArgumentException("没有这个世界：" + Players.string(data, "world"));
            }
            return new Location(world, CoreProtectAccess.number(data, "x", 0, -30000000, 30000000),
                    CoreProtectAccess.number(data, "y", 64, -2048, 4096), CoreProtectAccess.number(data, "z", 0, -30000000, 30000000));
        }

        /** A 2.12.0-beta.16 request (kind + sub actions + include / exclude) for the legacy calls: block, click, kill. */
        private static Filter ofKind(JsonObject data, boolean changing, int time, int radius, Location location) {
            String kind = CoreProtectAccess.text(data, "kind", "block");
            List<String> sub = new ArrayList<>();
            if (data.has("actions") && data.get("actions").isJsonArray()) {
                data.getAsJsonArray("actions").forEach(element -> sub.add(element.getAsString()));
            }
            List<Integer> actions = new ArrayList<>();
            switch (kind) {
                case "block" -> {
                    for (String name : sub) {
                        if (!List.of("break", "place").contains(name)) {
                            throw new IllegalArgumentException("方块记录没有这个操作：" + name);
                        }
                        actions.add("break".equals(name) ? 0 : 1);
                    }
                    if (actions.isEmpty()) {
                        actions.addAll(List.of(0, 1));
                    }
                }
                case "click" -> {
                    if (changing) {
                        throw new IllegalArgumentException("交互记录不能回滚 / 恢复");
                    }
                    actions.add(2);
                }
                case "kill" -> {
                    if (sub.contains("spawn")) {
                        throw new IllegalArgumentException(changing ? "生成记录不能回滚 / 恢复" : "查生成记录需要 CoreProtect CE 23 以上");
                    }
                    actions.add(3);
                }
                default -> throw new IllegalArgumentException(changing
                        ? "网页只能回滚 / 恢复方块和击杀记录（CoreProtect 的 API 只支持这些），其它请在游戏里用 /co rollback"
                        : "查“" + kind + "”记录需要 CoreProtect CE 23 以上");
            }
            if (location == null && !CoreProtectAccess.text(data, "world", "").isEmpty()) {
                throw new IllegalArgumentException(changing ? "回滚 / 恢复不能按整个世界，请填半径"
                        : "按整个世界筛选需要 CoreProtect CE 23 以上（或填半径）");
            }
            List<String> users = CoreProtectAccess.users(data, "users");
            if (changing && users.isEmpty() && radius == 0) {
                throw new IllegalArgumentException("回滚 / 恢复必须指定玩家或半径，不能对整个服务器操作");
            }
            boolean entities = "kill".equals(kind);
            return new Filter(time, users, CoreProtectAccess.users(data, "excludeUsers"),
                    entities ? CoreProtectAccess.entities(data, "include") : CoreProtectAccess.blocks(data, "include"),
                    entities ? CoreProtectAccess.entities(data, "exclude") : CoreProtectAccess.blocks(data, "exclude"),
                    actions, radius, location);
        }
    }
}
