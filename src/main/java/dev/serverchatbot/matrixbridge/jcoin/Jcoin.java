package dev.serverchatbot.matrixbridge.jcoin;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.placeholder.PlaceholderApiResolver;
import dev.serverchatbot.matrixbridge.web.Players;
import dev.serverchatbot.matrixbridge.web.leaderboard.AjLeaderboards;
import org.bukkit.Bukkit;
import org.bukkit.ChatColor;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;
import org.bukkit.event.Event;
import org.bukkit.event.EventPriority;
import org.bukkit.event.Listener;
import org.bukkit.plugin.Plugin;

import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ConcurrentLinkedQueue;

/**
 * The backend's module_jcoin (a currency bound to Minecraft names, and tasks):
 * <ul>
 *   <li>{@code jcoin.sync} {coin, players {name_key: [name, balance, rank]}, top [[name, balance]]}:
 *       fills the cache behind %jcoin_value%, %jcoin_top%, %jcoin_name%, %jcoin_top_N_name|value%
 *       (the expansion is registered on the first sync); answers the server's operators;</li>
 *   <li>{@code jcoin.check} {placeholders [..], boards [{board, type}]}: for every online player
 *       the placeholder values and ajLeaderboards scores, plus the Parkour finishes since the last
 *       check (ParkourFinishEvent of Parkour by A5H73Y, kept in memory until then);</li>
 *   <li>{@code jcoin.notify} {player, message}: a chat line (&amp; colours) for an online player;</li>
 *   <li>{@code jcoin.commands} {player, online, commands [{delay, command}]}: a task's reward commands,
 *       run by the console after the player's PlaceholderAPI placeholders are filled in. With
 *       {@code online} true nothing runs while the player is offline (answer {online: false}: the
 *       backend keeps them until the player joins).</li>
 * </ul>
 */
public final class Jcoin {
    private static final String PARKOUR_FINISH = "io.github.a5h73y.parkour.event.ParkourFinishEvent";
    private static final int MAX_EVENTS = 2000;

    private final Plugin plugin;
    private final Map<String, Entry> players = new ConcurrentHashMap<>();
    private volatile List<Entry> top = List.of();
    private volatile String coin = "";
    private volatile boolean synced;
    private boolean expansionTried;
    private boolean parkourHooked;
    private final ConcurrentLinkedQueue<JsonObject> events = new ConcurrentLinkedQueue<>();

    public record Entry(String name, long balance, int rank) {
    }

    public Jcoin(Plugin plugin) {
        this.plugin = plugin;
    }

    // ------------------------------------------------------------ cache (for PlaceholderAPI)

    public boolean synced() {
        return synced;
    }

    public String coin() {
        return coin;
    }

    public Entry entry(String name) {
        return name == null ? null : players.get(name.toLowerCase(Locale.ROOT));
    }

    public List<Entry> top() {
        return top;
    }

    /** Server thread. */
    public JsonObject sync(JsonObject data) {
        coin = Players.string(data, "coin");
        Map<String, Entry> fresh = new java.util.HashMap<>();
        JsonElement raw = data.get("players");
        if (raw != null && raw.isJsonObject()) {
            for (Map.Entry<String, JsonElement> item : raw.getAsJsonObject().entrySet()) {
                if (item.getValue().isJsonArray() && item.getValue().getAsJsonArray().size() >= 3) {
                    JsonArray row = item.getValue().getAsJsonArray();
                    fresh.put(item.getKey().toLowerCase(Locale.ROOT),
                            new Entry(row.get(0).getAsString(), row.get(1).getAsLong(), row.get(2).getAsInt()));
                }
            }
        }
        List<Entry> leaders = new ArrayList<>();
        JsonElement rawTop = data.get("top");
        if (rawTop != null && rawTop.isJsonArray()) {
            int rank = 0;
            for (JsonElement element : rawTop.getAsJsonArray()) {
                JsonArray row = element.getAsJsonArray();
                leaders.add(new Entry(row.get(0).getAsString(), row.get(1).getAsLong(), ++rank));
            }
        }
        players.keySet().retainAll(fresh.keySet());
        players.putAll(fresh);
        top = List.copyOf(leaders);
        synced = true;
        registerExpansion();
        JsonObject result = new JsonObject();
        result.add("operators", operators());
        result.addProperty("players", players.size());
        return result;
    }

    private void registerExpansion() {
        if (expansionTried || !Bukkit.getPluginManager().isPluginEnabled("PlaceholderAPI")) {
            return;
        }
        expansionTried = true;
        try {
            if (new JcoinExpansion(plugin, this).register()) {
                plugin.getLogger().info("已注册占位符 %jcoin_value%、%jcoin_top%、%jcoin_name%、%jcoin_top_<1-10>_name|value%。");
            }
        } catch (RuntimeException | LinkageError error) {
            plugin.getLogger().warning("注册 jcoin 占位符失败: " + error);
        }
    }

    private static JsonArray operators() {
        JsonArray names = new JsonArray();
        for (OfflinePlayer op : Bukkit.getOperators()) {
            if (op.getName() != null) {
                names.add(op.getName());
            }
        }
        return names;
    }

    // ------------------------------------------------------------ task checks

    /** Server thread. */
    public JsonObject check(JsonObject data) {
        hookParkour();
        List<String> placeholders = strings(data.get("placeholders"), 200);
        boolean papi = Bukkit.getPluginManager().isPluginEnabled("PlaceholderAPI");
        PlaceholderApiResolver resolver = papi && !placeholders.isEmpty() ? new PlaceholderApiResolver() : null;
        List<String[]> boards = new ArrayList<>();
        JsonElement rawBoards = data.get("boards");
        if (rawBoards != null && rawBoards.isJsonArray()) {
            for (JsonElement element : rawBoards.getAsJsonArray()) {
                if (element.isJsonObject() && boards.size() < 50) {
                    boards.add(new String[]{Players.string(element.getAsJsonObject(), "board"),
                            Players.string(element.getAsJsonObject(), "type")});
                }
            }
        }
        JsonArray online = new JsonArray();
        for (Player player : Bukkit.getOnlinePlayers()) {
            JsonObject row = new JsonObject();
            row.addProperty("name", player.getName());
            JsonObject values = new JsonObject();
            if (resolver != null) {
                for (String placeholder : placeholders) {
                    try {
                        values.addProperty(placeholder, resolver.resolve(player, placeholder));
                    } catch (RuntimeException | LinkageError error) {
                        values.addProperty(placeholder, placeholder);
                    }
                }
            }
            row.add("placeholders", values);
            JsonObject scores = new JsonObject();
            for (String[] board : boards) {
                try {
                    Double score = AjLeaderboards.score(player, board[0], board[1]);
                    if (score != null) {
                        scores.addProperty(board[0] + "|" + board[1], score);
                    }
                } catch (Exception | LinkageError error) {
                    // board missing or ajLeaderboards not installed: the condition stays unmet
                }
            }
            row.add("boards", scores);
            online.add(row);
        }
        JsonArray drained = new JsonArray();
        for (JsonObject event; (event = events.poll()) != null; ) {
            drained.add(event);
        }
        JsonObject result = new JsonObject();
        result.add("players", online);
        result.add("events", drained);
        result.add("operators", operators());
        result.addProperty("papi", papi);
        result.addProperty("parkour", parkourHooked);
        return result;
    }

    public JsonObject notify(JsonObject data) {
        Player player = Bukkit.getPlayerExact(Players.string(data, "player"));
        JsonObject result = new JsonObject();
        result.addProperty("online", player != null);
        if (player != null) {
            player.sendMessage(ChatColor.translateAlternateColorCodes('&', Players.string(data, "message")));
        }
        return result;
    }

    public JsonObject commands(JsonObject data) {
        String name = Players.string(data, "player");
        Player player = Bukkit.getPlayerExact(name);
        boolean needOnline = data.has("online") && data.get("online").getAsBoolean();
        JsonObject result = new JsonObject();
        result.addProperty("online", player != null);
        if (player == null && needOnline) {
            result.addProperty("ran", 0);
            return result;
        }
        OfflinePlayer target = player != null ? player : Players.find(name);
        PlaceholderApiResolver resolver = Bukkit.getPluginManager().isPluginEnabled("PlaceholderAPI")
                ? new PlaceholderApiResolver() : null;
        int ran = 0;
        JsonElement raw = data.get("commands");
        if (raw != null && raw.isJsonArray()) {
            for (JsonElement element : raw.getAsJsonArray()) {
                if (!element.isJsonObject() || ran >= 50) {
                    continue;
                }
                String command = Players.string(element.getAsJsonObject(), "command").trim();
                if (command.startsWith("/")) {
                    command = command.substring(1);
                }
                if (command.isEmpty()) {
                    continue;
                }
                if (resolver != null && target != null && command.indexOf('%') >= 0) {
                    try {
                        command = resolver.resolveOffline(target, command);
                    } catch (RuntimeException | LinkageError error) {
                        plugin.getLogger().fine("任务奖励命令的变量没有替换: " + error);
                    }
                }
                JsonElement rawDelay = element.getAsJsonObject().get("delay");
                double delay = rawDelay != null && rawDelay.isJsonPrimitive() ? rawDelay.getAsDouble() : 0;
                long ticks = Math.max(0L, Math.min(600L * 20L, Math.round(delay * 20)));
                String line = command;
                Runnable run = () -> {
                    try {
                        if (!Bukkit.dispatchCommand(Bukkit.getConsoleSender(), line)) {
                            plugin.getLogger().warning("任务奖励命令没有执行成功：" + line);
                        }
                    } catch (RuntimeException error) {
                        plugin.getLogger().warning("任务奖励命令出错：" + line + "（" + error + "）");
                    }
                };
                if (ticks == 0) {
                    run.run();
                } else {
                    Bukkit.getScheduler().runTaskLater(plugin, run, ticks);
                }
                ran++;
            }
        }
        result.addProperty("ran", ran);
        return result;
    }

    private static List<String> strings(JsonElement raw, int limit) {
        List<String> result = new ArrayList<>();
        if (raw != null && raw.isJsonArray()) {
            for (JsonElement element : raw.getAsJsonArray()) {
                if (element.isJsonPrimitive() && result.size() < limit) {
                    result.add(element.getAsString());
                }
            }
        }
        return result;
    }

    /** Counts ParkourFinishEvent (looked up by name: Parkour is optional). */
    @SuppressWarnings("unchecked")
    private void hookParkour() {
        if (parkourHooked) {
            return;
        }
        Plugin parkour = Bukkit.getPluginManager().getPlugin("Parkour");
        if (parkour == null || !parkour.isEnabled()) {
            return;
        }
        try {
            Class<? extends Event> type = (Class<? extends Event>) Class.forName(PARKOUR_FINISH, true,
                    parkour.getClass().getClassLoader());
            Method getPlayer = type.getMethod("getPlayer");
            Method getCourse = type.getMethod("getCourseName");
            Method getSession = type.getMethod("getSession");
            Bukkit.getPluginManager().registerEvent(type, new Listener() { }, EventPriority.MONITOR, (listener, event) -> {
                if (!type.isInstance(event) || (event instanceof org.bukkit.event.Cancellable c && c.isCancelled())) {
                    return;
                }
                try {
                    Player player = (Player) getPlayer.invoke(event);
                    JsonObject row = new JsonObject();
                    row.addProperty("player", player.getName());
                    row.addProperty("course", String.valueOf(getCourse.invoke(event)));
                    row.addProperty("at", System.currentTimeMillis());
                    Object session = getSession.invoke(event);
                    if (session != null) {
                        Object finished = session.getClass().getMethod("getTimeFinished").invoke(session);
                        if (finished instanceof Number number) {
                            row.addProperty("timeMs", number.longValue());
                        }
                    }
                    if (events.size() < MAX_EVENTS) {
                        events.add(row);
                    }
                } catch (ReflectiveOperationException | RuntimeException error) {
                    plugin.getLogger().fine("读取跑酷完成事件失败: " + error);
                }
            }, plugin, false);
            parkourHooked = true;
            plugin.getLogger().info("已接入 Parkour：完成跑酷会计入代币任务。");
        } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
            parkourHooked = true; // do not try every minute
            plugin.getLogger().warning("接入 Parkour 失败（版本不兼容？）: " + error);
        }
    }
}
