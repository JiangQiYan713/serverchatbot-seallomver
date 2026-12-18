package dev.serverchatbot.matrixbridge.web.leaderboard;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import org.bukkit.Bukkit;
import org.bukkit.plugin.Plugin;

import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Course leaderboards of Parkour by A5H73Y (web.parkour): the best time of each player on
 * each course, without ajLeaderboards.
 *
 * <p>By reflection (Parkour is optional): {@code Parkour.getInstance().getCourseManager().getCourseNames()}
 * and {@code getDatabaseManager().getTopBestTimes(course, limit)} → {@code TimeEntry} (every finish, fastest
 * first; one row per player is kept)
 * ({@code getPlayerName}, {@code getTime} in ms, {@code getDeaths}). The database is
 * queried, so this runs off the server thread.
 *
 * <p>Without {@code course}: every course with its first {@code top} rows (and the player's
 * place). With {@code course}: rows {@code offset+1 … offset+limit} of that course.
 */
public final class ParkourBoards {
    private static final String MAIN = "io.github.a5h73y.parkour.Parkour";
    private static final int MAX_COURSES = 50;
    private static final int MAX_TOP = 20;
    private static final int MAX_ROWS = 2000;   // how far down "my place" and pages look

    private ParkourBoards() {
    }

    private static Plugin plugin() {
        Plugin found = Bukkit.getPluginManager().getPlugin("Parkour");
        return found != null && found.isEnabled() ? found : null;
    }

    /** Off the server thread. {@code player} may be blank (no "my place" then). */
    public static JsonObject read(String player, String course, int top, int offset, int limit) throws Exception {
        Plugin plugin = plugin();
        if (plugin == null) {
            throw new IllegalArgumentException("服务器没有安装 Parkour");
        }
        Class<?> main = Class.forName(MAIN, true, plugin.getClass().getClassLoader());
        Object parkour = main.getMethod("getInstance").invoke(null);
        Object courses = main.getMethod("getCourseManager").invoke(parkour);
        Object database = main.getMethod("getDatabaseManager").invoke(parkour);
        Method best = database.getClass().getMethod("getTopBestTimes", String.class, int.class);

        JsonObject result = new JsonObject();
        result.addProperty("plugin", plugin.getDescription().getVersion());
        if (course != null && !course.isBlank()) {
            int from = Math.max(0, offset);
            int count = Math.max(1, Math.min(50, limit));
            List<JsonObject> rows;
            try {
                rows = rows(best, database, course);
            } catch (java.lang.reflect.InvocationTargetException error) {
                Throwable cause = error.getCause() != null ? error.getCause() : error;
                throw new IllegalArgumentException("读取跑酷排行失败：" + cause);
            }
            JsonArray page = new JsonArray();
            for (int i = from; i < Math.min(rows.size(), from + count); i++) {
                page.add(rows.get(i));
            }
            result.addProperty("course", course);
            result.add("rows", page);
            result.addProperty("hasMore", rows.size() > from + count);
            return result;
        }
        List<String> names = new ArrayList<>();
        for (Object name : (List<?>) courses.getClass().getMethod("getCourseNames").invoke(courses)) {
            names.add(String.valueOf(name));
        }
        names.sort(String.CASE_INSENSITIVE_ORDER);
        int count = Math.max(1, Math.min(MAX_TOP, top));
        JsonArray boards = new JsonArray();
        for (String name : names.subList(0, Math.min(MAX_COURSES, names.size()))) {
            JsonObject entry = new JsonObject();
            entry.addProperty("board", name);
            JsonArray topRows = new JsonArray();
            try {
                List<JsonObject> rows = rows(best, database, name);
                for (int i = 0; i < Math.min(count, rows.size()); i++) {
                    topRows.add(rows.get(i));
                }
                if (player != null && !player.isBlank()) {
                    String key = player.toLowerCase(Locale.ROOT);
                    for (JsonObject row : rows) {
                        if (row.get("name").getAsString().toLowerCase(Locale.ROOT).equals(key)) {
                            entry.add("me", row);
                            break;
                        }
                    }
                }
            } catch (java.lang.reflect.InvocationTargetException error) {
                Throwable cause = error.getCause() != null ? error.getCause() : error;
                entry.addProperty("error", "读取失败：" + cause);
            }
            entry.add("top", topRows);
            boards.add(entry);
        }
        result.add("boards", boards);
        result.addProperty("total", names.size());
        return result;
    }

    /**
     * Each player's best time, fastest first. Parkour's "top best times" lists every finish (a
     * player can be there several times), so only a player's first (fastest) row is kept.
     */
    private static List<JsonObject> rows(Method best, Object database, String course) throws Exception {
        List<JsonObject> rows = new ArrayList<>();
        java.util.Set<String> seen = new java.util.HashSet<>();
        int position = 0;
        for (Object entry : (List<?>) best.invoke(database, course, MAX_ROWS)) {
            Class<?> type = entry.getClass();
            long time = ((Number) type.getMethod("getTime").invoke(entry)).longValue();
            String name;
            try {
                name = String.valueOf(type.getMethod("getPlayerName").invoke(entry));
            } catch (java.lang.reflect.InvocationTargetException error) {
                continue;   // a row Parkour itself cannot resolve (bad player id) does not hide the course
            }
            if (!seen.add(name.toLowerCase(Locale.ROOT))) {
                continue;
            }
            JsonObject row = new JsonObject();
            row.addProperty("position", ++position);
            row.addProperty("name", name);
            row.addProperty("score", time);
            row.addProperty("pretty", duration(time));
            row.addProperty("deaths", ((Number) type.getMethod("getDeaths").invoke(entry)).intValue());
            rows.add(row);
        }
        return rows;
    }

    /** 1:23.456 / 1:02:03.004 */
    static String duration(long millis) {
        long ms = Math.max(0, millis);
        long hours = ms / 3_600_000, minutes = ms / 60_000 % 60, seconds = ms / 1000 % 60, rest = ms % 1000;
        return hours > 0
                ? String.format(Locale.ROOT, "%d:%02d:%02d.%03d", hours, minutes, seconds, rest)
                : String.format(Locale.ROOT, "%d:%02d.%03d", minutes, seconds, rest);
    }
}
