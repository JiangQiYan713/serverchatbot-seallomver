package dev.serverchatbot.matrixbridge.web.leaderboard;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.plugin.Plugin;

import java.lang.invoke.MethodHandle;
import java.lang.invoke.MethodHandles;
import java.lang.invoke.MethodType;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.UUID;

/**
 * The leaderboards of ajLeaderboards (web.leaderboards): every board the
 * server has created, its top entries and where the asking player stands.
 *
 * <p>By reflection (no compile dependency; works without Vault), through the plugin's
 * {@code Cache}: {@code getBoards()}, {@code getStat(position, board, type)}
 * and {@code getStatEntry(player, board, type)}. These query ajLeaderboards'
 * database, so this runs off the server thread.
 */
public final class AjLeaderboards {
    private static final String TIMED_TYPE = "us.ajg0702.leaderboards.boards.TimedType";
    private static final String CACHE = "us.ajg0702.leaderboards.cache.Cache";
    public static final List<String> TYPES = List.of("alltime", "hourly", "daily", "weekly", "monthly", "yearly");
    private static final int MAX_TOP = 20;
    private static final int MAX_BOARDS = 50;
    private static final int MAX_PAGE = 500;
    private static final int PAGE_BYTES = 40_000;

    private AjLeaderboards() {
    }

    private static Plugin plugin() {
        Plugin found = Bukkit.getPluginManager().getPlugin("ajLeaderboards");
        return found != null && found.isEnabled() ? found : null;
    }

    /** Off the server thread. {@code player} may be null (no "my rank" then). */
    public static JsonObject read(OfflinePlayer player, String typeName, int top) throws Exception {
        Plugin plugin = plugin();
        if (plugin == null) {
            throw new IllegalArgumentException("服务器没有安装 ajLeaderboards");
        }
        String lower = typeName == null || typeName.isBlank() ? "alltime" : typeName.toLowerCase(Locale.ROOT);
        if (!TYPES.contains(lower)) {
            throw new IllegalArgumentException("排行榜周期无效");
        }
        int count = Math.max(1, Math.min(MAX_TOP, top));
        ClassLoader loader = plugin.getClass().getClassLoader();
        Class<?> timedClass = Class.forName(TIMED_TYPE, true, loader);
        Object type = enumValue(timedClass, lower.toUpperCase(Locale.ROOT));
        Object cache = cache(plugin, Class.forName(CACHE, true, loader));
        Method getBoards = cache.getClass().getMethod("getBoards");
        Method getStat = cache.getClass().getMethod("getStat", int.class, String.class, timedClass);
        Method getStatEntry = cache.getClass().getMethod("getStatEntry", OfflinePlayer.class, String.class, timedClass);

        List<String> names = new ArrayList<>();
        for (Object board : (List<?>) getBoards.invoke(cache)) {
            names.add(String.valueOf(board));
        }
        names.sort(String.CASE_INSENSITIVE_ORDER);
        JsonArray boards = new JsonArray();
        for (String board : names.subList(0, Math.min(MAX_BOARDS, names.size()))) {
            JsonObject entry = new JsonObject();
            entry.addProperty("board", board);
            JsonArray rows = new JsonArray();
            try {
                for (int position = 1; position <= count; position++) {
                    Object stat = getStat.invoke(cache, position, board, type);
                    JsonObject row = stat == null ? null : row(stat);
                    if (row == null) {
                        break;
                    }
                    row.addProperty("position", position);
                    rows.add(row);
                }
                if (player != null) {
                    Object mine = getStatEntry.invoke(cache, player, board, type);
                    JsonObject row = mine == null ? null : row(mine);
                    if (row != null && row.get("position").getAsInt() > 0) {
                        entry.add("me", row);
                    }
                }
            } catch (java.lang.reflect.InvocationTargetException error) {
                Throwable cause = error.getCause() != null ? error.getCause() : error;
                entry.addProperty("error", "读取失败：" + cause);
            }
            entry.add("top", rows);
            boards.add(entry);
        }
        JsonObject result = new JsonObject();
        result.addProperty("plugin", plugin.getDescription().getVersion());
        result.addProperty("type", lower);
        result.add("boards", boards);
        result.addProperty("total", names.size());
        return result;
    }

    /** Off the server thread: positions {@code offset+1 … offset+limit} of one board (the full list, page by page). */
    public static JsonObject page(String board, String typeName, int offset, int limit) throws Exception {
        Plugin plugin = plugin();
        if (plugin == null) {
            throw new IllegalArgumentException("服务器没有安装 ajLeaderboards");
        }
        String lower = typeName == null || typeName.isBlank() ? "alltime" : typeName.toLowerCase(Locale.ROOT);
        if (!TYPES.contains(lower)) {
            throw new IllegalArgumentException("排行榜周期无效");
        }
        ClassLoader loader = plugin.getClass().getClassLoader();
        Class<?> timedClass = Class.forName(TIMED_TYPE, true, loader);
        Object type = enumValue(timedClass, lower.toUpperCase(Locale.ROOT));
        Object cache = cache(plugin, Class.forName(CACHE, true, loader));
        boolean known = false;
        for (Object name : (List<?>) cache.getClass().getMethod("getBoards").invoke(cache)) {
            known |= String.valueOf(name).equals(board);
        }
        if (!known) {
            throw new IllegalArgumentException("没有这个排行榜：" + board);
        }
        Method getStat = cache.getClass().getMethod("getStat", int.class, String.class, timedClass);
        int from = Math.max(0, offset);
        int count = Math.max(1, Math.min(MAX_PAGE, limit));   // 2.11.0: 500 for module_MCwebsite's 多服运算
        JsonArray rows = new JsonArray();
        boolean more = false;
        int bytes = 0;
        for (int position = from + 1; position <= from + count + 1; position++) {
            Object stat = getStat.invoke(cache, position, board, type);
            JsonObject row = stat == null ? null : row(stat);
            if (row == null) {
                break;
            }
            row.addProperty("position", position);
            bytes += row.toString().getBytes(StandardCharsets.UTF_8).length + 1;
            // 2.12.0-beta.2: the page also ends at PAGE_BYTES, so the reply stays under the
            // bot's 64 KB message limit; the caller goes on from where it ended (hasMore).
            if (position > from + count || (bytes > PAGE_BYTES && !rows.isEmpty())) {
                more = true;
                break;
            }
            rows.add(row);
        }
        JsonObject result = new JsonObject();
        result.addProperty("board", board);
        result.addProperty("type", lower);
        result.add("rows", rows);
        result.addProperty("hasMore", more);
        return result;
    }

    /** The player's score on one board (null when not ranked); for module_jcoin's task conditions. */
    public static Double score(OfflinePlayer player, String board, String typeName) throws Exception {
        Plugin plugin = plugin();
        if (plugin == null) {
            return null;
        }
        String lower = typeName == null || typeName.isBlank() ? "alltime" : typeName.toLowerCase(Locale.ROOT);
        if (!TYPES.contains(lower)) {
            return null;
        }
        ClassLoader loader = plugin.getClass().getClassLoader();
        Class<?> timedClass = Class.forName(TIMED_TYPE, true, loader);
        Object cache = cache(plugin, Class.forName(CACHE, true, loader));
        Object stat = cache.getClass().getMethod("getStatEntry", OfflinePlayer.class, String.class, timedClass)
                .invoke(cache, player, board, enumValue(timedClass, lower.toUpperCase(Locale.ROOT)));
        if (stat == null || !(boolean) stat.getClass().getMethod("hasPlayer").invoke(stat)) {
            return null;
        }
        return (double) stat.getClass().getMethod("getScore").invoke(stat);
    }

    /**
     * {@code plugin.getCache()}, looked up by name and type: listing the
     * plugin class's methods (Class.getMethod) fails without Vault, since
     * one of them returns a Vault class.
     */
    private static Object cache(Plugin plugin, Class<?> cacheClass) throws Exception {
        try {
            MethodHandle getter = MethodHandles.publicLookup()
                    .findVirtual(plugin.getClass(), "getCache", MethodType.methodType(cacheClass));
            return getter.invoke(plugin);
        } catch (Exception error) {
            throw error;
        } catch (Throwable error) {
            throw new IllegalStateException(error);
        }
    }

    @SuppressWarnings({"unchecked", "rawtypes"})
    private static Object enumValue(Class<?> type, String name) {
        return Enum.valueOf((Class) type, name);
    }

    /** A StatEntry as JSON, or null for an empty position. */
    private static JsonObject row(Object stat) throws Exception {
        Class<?> type = stat.getClass();
        if (!(boolean) type.getMethod("hasPlayer").invoke(stat)) {
            return null;
        }
        JsonObject row = new JsonObject();
        row.addProperty("position", (int) type.getMethod("getPosition").invoke(stat));
        row.addProperty("name", String.valueOf(type.getMethod("getPlayerName").invoke(stat)));
        Object id = type.getMethod("getPlayerID").invoke(stat);
        if (id instanceof UUID uuid) {
            row.addProperty("uuid", uuid.toString());
        }
        double score = (double) type.getMethod("getScore").invoke(stat);
        row.addProperty("score", score);
        row.addProperty("pretty", text(stat, "getScorePretty"));
        row.addProperty("formatted", text(stat, "getScoreFormatted"));
        row.addProperty("time", text(stat, "getTime"));
        return row;
    }

    private static String text(Object stat, String method) {
        try {
            Object value = stat.getClass().getMethod(method).invoke(stat);
            return value == null ? "" : String.valueOf(value);
        } catch (ReflectiveOperationException | RuntimeException error) {
            return "";
        }
    }
}
