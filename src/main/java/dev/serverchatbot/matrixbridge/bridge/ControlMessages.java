package dev.serverchatbot.matrixbridge.bridge;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.protocol.BridgeMessage;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.OfflinePlayer;
import org.bukkit.Statistic;
import org.bukkit.command.CommandSender;
import org.bukkit.entity.Player;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;

/**
 * Control messages from the backend (everything but chat): #list / #online
 * queries, binding results and info, replies to admin commands, bridge_policy
 * and module_request. Also remembers who sent a request (/matrixunbind,
 * /matrixbridge bind …) so the answer reaches them.
 */
public final class ControlMessages {
    private static final int LEADERBOARD_LIMIT = 60;

    private final MatrixBridgePlugin plugin;
    /** Bridge request id → who asked. */
    private final Map<String, CommandSender> pendingReplies = new ConcurrentHashMap<>();
    /** When each online player joined (server thread only), for #online. */
    private final Map<UUID, Long> onlineSinceNanos = new HashMap<>();

    public ControlMessages(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    /** Called on the bridge I/O thread. */
    public void accept(BridgeMessage message) {
        switch (message.type()) {
            case "query_list_request" -> answerOnlinePlayerQuery(message);
            case "bind_result" -> deliverBindResult(message);
            case "binding_info" -> acceptBindingInfo(message.payload());
            case "unbind_result", "admin_bind_result" -> deliverReply(message);
            case "bridge_policy" -> plugin.acceptPolicy(message.payload());
            case "module_request" -> plugin.webRequests().handle(message.payload());
            default -> plugin.getLogger().warning("收到未处理的控制消息: " + message.type());
        }
    }

    /** Sends a control request and remembers who to answer; false when offline. */
    public boolean sendRequest(String type, JsonObject payload, CommandSender replyTo) {
        String id = plugin.sendControl(type, payload);
        if (id == null) {
            return false;
        }
        pendingReplies.put(id, replyTo);
        plugin.getServer().getScheduler().runTaskLater(plugin, () -> {
            CommandSender sender = pendingReplies.remove(id);
            if (sender != null) {
                plugin.tell(sender, Component.text("机器人后台没有回应（可能版本低于 1.0.0），请稍后重试。",
                        NamedTextColor.RED));
            }
        }, 20L * 10);
        return true;
    }

    public void playerJoined(Player player) {
        onlineSinceNanos.put(player.getUniqueId(), System.nanoTime());
    }

    public void playerQuit(Player player) {
        onlineSinceNanos.remove(player.getUniqueId());
    }

    // ------------------------------------------------------------ #list / #online

    private void answerOnlinePlayerQuery(BridgeMessage message) {
        plugin.getServer().getScheduler().runTask(plugin, () -> {
            List<? extends Player> onlinePlayers = plugin.getServer().getOnlinePlayers().stream()
                    .sorted((left, right) -> String.CASE_INSENSITIVE_ORDER.compare(left.getName(), right.getName()))
                    .toList();
            JsonObject payload = new JsonObject();
            payload.addProperty("onlineCount", onlinePlayers.size());
            JsonArray players = new JsonArray();
            JsonArray playerDetails = new JsonArray();
            long nowNanos = System.nanoTime();
            for (Player player : onlinePlayers) {
                players.add(player.getName());
                long startedNanos = onlineSinceNanos.computeIfAbsent(player.getUniqueId(), unused -> nowNanos);
                JsonObject detail = new JsonObject();
                detail.addProperty("name", player.getName());
                detail.addProperty("onlineSeconds", Math.max(0L, TimeUnit.NANOSECONDS.toSeconds(nowNanos - startedNanos)));
                detail.addProperty("pingMs", Math.max(0, player.getPing()));
                playerDetails.add(detail);
            }
            payload.add("playerList", players);
            payload.add("playerDetails", playerDetails);
            Double tps = plugin.platform().tps();
            Double mspt = plugin.platform().mspt();
            if (tps != null) {
                payload.addProperty("tps1m", tps);
            }
            if (mspt != null) {
                payload.addProperty("mspt", mspt);
            }
            JsonElement include = message.payload().get("includeLeaderboard");
            if (include != null && include.isJsonPrimitive() && include.getAsBoolean()) {
                addPlayTimeLeaderboard(payload);
            }
            // Extra correlation data; makes logs and concurrent requests unambiguous.
            payload.addProperty("requestId", message.id());
            if (!plugin.sendControlMessage("query_list_response", payload)) {
                plugin.getLogger().warning("在线玩家查询完成时机器人后台已经断开，响应未发送。");
            }
        });
    }

    private record LeaderboardEntry(String name, long totalSeconds, boolean online) {
    }

    /** #online's PNG: every player who has played here, by total play time. */
    private void addPlayTimeLeaderboard(JsonObject payload) {
        List<LeaderboardEntry> leaderboard = new ArrayList<>();
        for (OfflinePlayer knownPlayer : plugin.getServer().getOfflinePlayers()) {
            String name = knownPlayer.getName();
            if (name == null || name.isBlank() || (!knownPlayer.hasPlayedBefore() && !knownPlayer.isOnline())) {
                continue;
            }
            long totalTicks = Math.max(0, knownPlayer.getStatistic(Statistic.PLAY_ONE_MINUTE));
            leaderboard.add(new LeaderboardEntry(name, totalTicks / 20L, knownPlayer.isOnline()));
        }
        leaderboard.sort(Comparator.comparingLong(LeaderboardEntry::totalSeconds).reversed()
                .thenComparing(LeaderboardEntry::name, String.CASE_INSENSITIVE_ORDER));
        JsonArray leaderboardPlayers = new JsonArray();
        leaderboard.stream().limit(LEADERBOARD_LIMIT).forEach(entry -> {
            JsonObject item = new JsonObject();
            item.addProperty("name", entry.name());
            item.addProperty("totalPlaySeconds", entry.totalSeconds());
            item.addProperty("online", entry.online());
            leaderboardPlayers.add(item);
        });
        payload.add("leaderboardPlayers", leaderboardPlayers);
        payload.addProperty("leaderboardTotal", leaderboard.size());
        payload.addProperty("leaderboardLimit", LEADERBOARD_LIMIT);
    }

    // ------------------------------------------------------------ bindings

    private void deliverBindResult(BridgeMessage message) {
        JsonObject payload = message.payload();
        if (!payload.has("success") || !payload.get("success").isJsonPrimitive()
                || !payload.getAsJsonPrimitive("success").isBoolean()) {
            plugin.getLogger().warning("bind_result 缺少布尔字段 success");
            return;
        }
        boolean success = payload.get("success").getAsBoolean();
        String resultText = payload.has("message") && payload.get("message").isJsonPrimitive()
                ? payload.get("message").getAsString()
                : (success ? "Matrix 账号绑定成功。" : "Matrix 账号绑定失败。");
        String playerUuid = string(payload, "playerUuid");
        String playerName = string(payload, "playerId");
        plugin.getServer().getScheduler().runTask(plugin, () -> {
            Player player = null;
            if (!playerUuid.isBlank()) {
                try {
                    player = plugin.getServer().getPlayer(UUID.fromString(playerUuid));
                } catch (IllegalArgumentException ignored) {
                    plugin.getLogger().warning("bind_result 包含无效的 playerUuid: " + playerUuid);
                }
            }
            if (player == null && !playerName.isBlank()) {
                player = plugin.getServer().getPlayerExact(playerName);
            }
            if (player != null) {
                plugin.tell(player, Component.text(resultText, success ? NamedTextColor.GREEN : NamedTextColor.RED));
            } else {
                plugin.getLogger().info("绑定结果对应的玩家已离线: " + playerName + "；结果: " + resultText);
            }
        });
    }

    private void acceptBindingInfo(JsonObject payload) {
        JsonElement raw = payload.get("bindings");
        if (raw == null || !raw.isJsonArray()) {
            return;
        }
        for (JsonElement item : raw.getAsJsonArray()) {
            if (!item.isJsonObject()) {
                continue;
            }
            JsonObject binding = item.getAsJsonObject();
            String player = string(binding, "playerId");
            if (!player.isBlank()) {
                plugin.bindingCache().update(player, string(binding, "matrixId"));
            }
        }
    }

    /** unbind_result / admin_bind_result: answer whoever asked. */
    private void deliverReply(BridgeMessage message) {
        JsonObject payload = message.payload();
        boolean success = payload.has("success") && payload.get("success").isJsonPrimitive()
                && payload.get("success").getAsBoolean();
        String text = string(payload, "message");
        CommandSender sender = pendingReplies.remove(string(payload, "requestId"));
        String player = string(payload, "playerId");
        if (success && !player.isBlank()) {
            plugin.bindingCache().update(player, string(payload, "matrixId"));
        }
        plugin.getServer().getScheduler().runTask(plugin, () -> {
            Component reply = Component.text(text.isBlank() ? (success ? "完成。" : "失败。") : text,
                    success ? NamedTextColor.GREEN : NamedTextColor.RED);
            if (sender != null) {
                plugin.tell(sender, reply);
            } else {
                plugin.getLogger().info("后台回复（请求者已离开）：" + text);
            }
        });
    }

    private static String string(JsonObject object, String key) {
        JsonElement value = object.get(key);
        return value != null && value.isJsonPrimitive() ? value.getAsString() : "";
    }
}
