package dev.serverchatbot.matrixbridge;

import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.config.BridgeConfig;
import dev.serverchatbot.matrixbridge.format.LayoutTemplate;
import dev.serverchatbot.matrixbridge.format.RichText;
import dev.serverchatbot.matrixbridge.net.WebSocketBridge;
import dev.serverchatbot.matrixbridge.placeholder.MessageTemplate;
import dev.serverchatbot.matrixbridge.placeholder.PlaceholderApiResolver;
import dev.serverchatbot.matrixbridge.placeholder.PlaceholderResolver;
import dev.serverchatbot.matrixbridge.protocol.MatrixInboundMessage;
import dev.serverchatbot.matrixbridge.protocol.BridgeMessage;
import dev.serverchatbot.matrixbridge.protocol.ProtocolCodec;
import dev.serverchatbot.matrixbridge.protocol.RelayInboundMessage;
import io.papermc.paper.text.PaperComponents;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.flattener.ComponentFlattener;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.minimessage.MiniMessage;
import net.kyori.adventure.text.minimessage.tag.resolver.Placeholder;
import org.bukkit.command.PluginCommand;
import org.bukkit.entity.Player;
import org.bukkit.OfflinePlayer;
import org.bukkit.Statistic;
import org.bukkit.plugin.java.JavaPlugin;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.Map;
import java.security.SecureRandom;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

public final class MatrixBridgePlugin extends JavaPlugin {
    private static final MiniMessage MINI_MESSAGE = MiniMessage.miniMessage();
    private static final PlainTextComponentSerializer PLAIN = PlainTextComponentSerializer.plainText();
    private static final int LEADERBOARD_LIMIT = 60;

    private volatile BridgeConfig bridgeConfig;
    private volatile WebSocketBridge bridge;
    private volatile PlaceholderResolver placeholderResolver = PlaceholderResolver.NONE;
    private final AtomicBoolean startupPending = new AtomicBoolean(true);
    private final long enabledAtNanos = System.nanoTime();
    private final Map<UUID, Long> onlineSinceNanos = new HashMap<>();

    @Override
    public void onEnable() {
        saveDefaultConfig();
        try {
            bridgeConfig = BridgeConfig.from(getConfig());
        } catch (IllegalArgumentException exception) {
            getLogger().severe("配置无效，插件已停用: " + exception.getMessage());
            getServer().getPluginManager().disablePlugin(this);
            return;
        }

        hookPlaceholderApi();
        getServer().getOnlinePlayers().forEach(this::notePlayerJoin);
        getServer().getPluginManager().registerEvents(new ServerEventListener(this), this);
        BridgeCommand bridgeCommand = new BridgeCommand(this);
        PluginCommand command = getCommand("matrixbridge");
        if (command != null) {
            command.setExecutor(bridgeCommand);
            command.setTabCompleter(bridgeCommand);
        }
        PluginCommand bindCommand = getCommand("matrixbind");
        if (bindCommand != null) {
            bindCommand.setExecutor(new BindCommand(this));
        }
        startConfiguredBridge();
    }

    @Override
    public void onDisable() {
        WebSocketBridge current = bridge;
        bridge = null;
        if (current != null) {
            current.close(getServer().isStopping());
        }
    }

    public BridgeConfig bridgeConfig() {
        return bridgeConfig;
    }

    /** Text forwarded to Matrix: always a clean plain fallback, plus optional Matrix HTML. */
    public record OutboundText(String plain, String html) {
    }

    /**
     * Applies a placeholderapi.*-format template to an outbound message and
     * renders it for Matrix. Must run on the server thread because many PAPI
     * expansions read world state.
     */
    public OutboundText renderOutbound(Player player, String template, Component message) {
        Component rendered = message;
        PlaceholderResolver resolver = placeholderResolver;
        BridgeConfig config = bridgeConfig;
        if (config.placeholders().enabled() && resolver.available()) {
            try {
                rendered = MessageTemplate.renderComponent(template, message,
                        text -> RichText.fromLegacy(resolver.resolve(player, text)));
            } catch (RuntimeException exception) {
                getLogger().warning("PlaceholderAPI 解析失败，已发送原始消息: " + exception);
                rendered = message;
            }
        }
        String plain = PLAIN.serialize(rendered);
        if (plain.isBlank()) {
            rendered = message;
            plain = PLAIN.serialize(message);
        }
        String html = null;
        if (config.formatting().minecraftToMatrix()) {
            try {
                html = RichText.toMatrixHtml(rendered, flattener(), config.formatting().ignoredColors());
            } catch (RuntimeException exception) {
                getLogger().warning("富文本转换失败，仅发送纯文本: " + exception);
            }
        }
        return new OutboundText(plain, html);
    }

    /**
     * Renders a message-format template into {@code message.layout}: the
     * whole line as Matrix should show it. Returns null when the layout is
     * disabled or the template is empty, so the backend uses its default.
     */
    public JsonObject renderLayout(Player player, String kind, Component message) {
        BridgeConfig config = bridgeConfig;
        if (!config.layout().enabled()) {
            return null;
        }
        String template = config.layout().template(kind);
        if (template.isBlank()) {
            return null;
        }
        PlaceholderResolver resolver = placeholderResolver;
        boolean papi = config.placeholders().enabled() && resolver.available();
        Component safeMessage = message == null ? Component.empty() : LayoutTemplate.stripMarkers(message);
        Component rendered;
        try {
            rendered = LayoutTemplate.render(template, name -> switch (name) {
                case "avatar" -> Component.text(LayoutTemplate.AVATAR_MARKER);
                case "server" -> Component.text(LayoutTemplate.SERVER_MARKER);
                case "message" -> safeMessage;
                case "player" -> Component.text(player.getName());
                case "displayname" -> LayoutTemplate.stripMarkers(player.displayName());
                case "uuid" -> Component.text(player.getUniqueId().toString());
                case "world" -> Component.text(player.getWorld().getName());
                case "online" -> Component.text(getServer().getOnlinePlayers().size());
                case "max_players" -> Component.text(getServer().getMaxPlayers());
                default -> null;
            }, token -> {
                if (!papi) {
                    return null;
                }
                String value = resolver.resolve(player, token);
                // An unknown placeholder comes back unchanged; keep it as text.
                return value == null || value.equals(token)
                        ? null
                        : LayoutTemplate.stripMarkers(RichText.fromLegacy(value));
            });
        } catch (RuntimeException exception) {
            getLogger().warning("message-format." + kind + " 渲染失败，使用后台默认格式: " + exception);
            return null;
        }
        JsonObject layout = new JsonObject();
        layout.addProperty("plain", RichText.toMarkdown(rendered, flattener()));
        try {
            String html = RichText.toMatrixHtml(rendered, flattener(),
                    config.formatting().ignoredColors(), config.formatting().minecraftToMatrix());
            if (html != null) {
                layout.addProperty("html", html);
            }
        } catch (RuntimeException exception) {
            getLogger().warning("富文本转换失败，仅发送纯文本: " + exception);
        }
        return layout;
    }

    /** Raw message (bot commands) without template, still with styling. */
    public OutboundText plainOutbound(Component message) {
        return new OutboundText(PLAIN.serialize(message), null);
    }

    private static ComponentFlattener flattener() {
        try {
            // Paper's flattener renders translatable death/advancement text.
            return PaperComponents.flattener();
        } catch (LinkageError | RuntimeException unavailable) {
            return ComponentFlattener.basic();
        }
    }

    /** Resolves placeholderapi.extra into an object, or null when there is nothing to send. */
    public JsonObject resolveExtraPlaceholders(Player player) {
        PlaceholderResolver resolver = placeholderResolver;
        BridgeConfig.PlaceholderSettings settings = bridgeConfig.placeholders();
        if (!settings.enabled() || !resolver.available() || settings.extra().isEmpty()) {
            return null;
        }
        JsonObject result = new JsonObject();
        settings.extra().forEach((key, template) -> {
            try {
                result.addProperty(key, PLAIN.serialize(RichText.fromLegacy(resolver.resolve(player, template))));
            } catch (RuntimeException exception) {
                getLogger().warning("PlaceholderAPI 解析 extra." + key + " 失败: " + exception);
            }
        });
        return result;
    }

    public String placeholderApiState() {
        if (!bridgeConfig.placeholders().enabled()) {
            return "已关闭";
        }
        return placeholderResolver.available() ? "已启用" : "未安装";
    }

    private void hookPlaceholderApi() {
        if (getServer().getPluginManager().isPluginEnabled("PlaceholderAPI")) {
            placeholderResolver = new PlaceholderApiResolver();
            getLogger().info("已检测到 PlaceholderAPI，转发到 Matrix 的消息支持占位符。");
        } else {
            placeholderResolver = PlaceholderResolver.NONE;
        }
    }

    /** True exactly once: for the first hello after this plugin instance was enabled. */
    public boolean consumeStartupFlag() {
        return startupPending.getAndSet(false);
    }

    public long uptimeSeconds() {
        return TimeUnit.NANOSECONDS.toSeconds(System.nanoTime() - enabledAtNanos);
    }

    public void publish(String type, JsonObject payload) {
        WebSocketBridge current = bridge;
        if (current != null) {
            current.publish(type, payload);
        }
    }

    public boolean sendControlMessage(String type, JsonObject payload) {
        WebSocketBridge current = bridge;
        return current != null && current.sendControl(type, payload);
    }

    public boolean reconnect() {
        WebSocketBridge current = bridge;
        if (current == null) {
            return false;
        }
        current.reconnectNow();
        return true;
    }

    public void notePlayerJoin(Player player) {
        onlineSinceNanos.put(player.getUniqueId(), System.nanoTime());
    }

    public void notePlayerQuit(Player player) {
        onlineSinceNanos.remove(player.getUniqueId());
    }

    public String generateAndInstallToken() {
        byte[] bytes = new byte[32];
        new SecureRandom().nextBytes(bytes);
        String token = HexFormat.of().formatHex(bytes);
        getConfig().set("bridge.token", token);
        saveConfig();
        reloadBridge();
        return token;
    }

    public void reloadBridge() {
        reloadConfig();
        BridgeConfig newConfig = BridgeConfig.from(getConfig());
        WebSocketBridge previous = bridge;
        bridge = null;
        bridgeConfig = newConfig;
        if (previous != null) {
            previous.close(false);
        }
        startConfiguredBridge();
    }

    public String connectionSummary() {
        WebSocketBridge current = bridge;
        if (!bridgeConfig.enabled()) {
            return "Matrix 桥接已在配置中关闭。";
        }
        if (current == null) {
            return "Matrix 桥接未运行；请检查 token 和配置。";
        }
        String state = current.isConnected() ? "已连接" : "正在等待连接";
        return "Matrix 桥接" + state + "，待确认事件 " + current.pendingCount() + " 条。"
                + placeholderSummary();
    }

    private String placeholderSummary() {
        return " PlaceholderAPI 联动：" + placeholderApiState() + "。";
    }

    private void startConfiguredBridge() {
        BridgeConfig config = bridgeConfig;
        if (!config.enabled()) {
            getLogger().info("Matrix 桥接已在配置中关闭。");
            return;
        }
        if (config.hasPlaceholderToken()) {
            getLogger().severe("bridge.token 仍为 CHANGE_ME；为避免未认证连接，桥接不会启动。修改后执行 /matrixbridge reload。");
            return;
        }
        warnAboutRemotePlaintext(config);
        WebSocketBridge replacement = new WebSocketBridge(
                this,
                config,
                new ProtocolCodec(),
                this::acceptMatrixMessage,
                this::acceptRelayMessage,
                this::acceptControlMessage
        );
        bridge = replacement;
        replacement.start();
    }

    private void acceptMatrixMessage(MatrixInboundMessage message) {
        BridgeConfig config = bridgeConfig;
        String body = truncate(message.body(), config.maxInboundMessageLength());
        // Styled text only when it fits; an over-long message falls back to the
        // truncated plain body.
        Component styledBody = null;
        if (config.formatting().matrixToMinecraft() && message.formattedBody() != null
                && body.equals(message.body())) {
            try {
                styledBody = RichText.fromMatrixHtml(message.formattedBody());
                String styledPlain = PLAIN.serialize(styledBody);
                if (styledPlain.codePointCount(0, styledPlain.length()) > config.maxInboundMessageLength()) {
                    styledBody = null;
                }
            } catch (RuntimeException exception) {
                getLogger().warning("Matrix 富文本解析失败，改用纯文本: " + exception);
                styledBody = null;
            }
        }
        Component rendered;
        try {
            rendered = MINI_MESSAGE.deserialize(
                    config.inboundFormat(),
                    Placeholder.unparsed("sender", message.senderDisplayName()),
                    styledBody != null
                            ? Placeholder.component("message", styledBody)
                            : Placeholder.unparsed("message", body),
                    Placeholder.unparsed("room", message.roomId())
            );
        } catch (RuntimeException exception) {
            getLogger().warning("inbound.format 无法解析，消息未广播: " + exception.getMessage());
            return;
        }

        getServer().getScheduler().runTask(this, () -> {
            getServer().broadcast(rendered);
            if (config.logInboundToConsole()) {
                getLogger().info("[Matrix] " + message.senderDisplayName() + ": " + body);
            }
        });
    }

    private void acceptRelayMessage(RelayInboundMessage message) {
        BridgeConfig config = bridgeConfig;
        String body = truncate(message.body(), config.maxInboundMessageLength());
        Component rendered;
        try {
            rendered = MINI_MESSAGE.deserialize(
                    config.relayFormat(),
                    Placeholder.unparsed("server", message.sourceDisplayName()),
                    Placeholder.unparsed("server-id", message.sourceServerId()),
                    Placeholder.unparsed("author", message.authorDisplayName()),
                    Placeholder.unparsed("author-id", message.authorId()),
                    Placeholder.unparsed("message", body),
                    Placeholder.unparsed("route", message.route())
            );
        } catch (RuntimeException exception) {
            getLogger().warning("relay.format 无法解析，消息未广播: " + exception.getMessage());
            return;
        }

        getServer().getScheduler().runTask(this, () -> {
            getServer().broadcast(rendered);
            if (config.logRelayToConsole()) {
                getLogger().info("[" + message.sourceDisplayName() + "]<"
                        + message.authorDisplayName() + "> " + body);
            }
        });
    }

    private void acceptControlMessage(BridgeMessage message) {
        switch (message.type()) {
            case "query_list_request" -> answerOnlinePlayerQuery(message);
            case "bind_result" -> deliverBindResult(message);
            default -> getLogger().warning("收到未处理的控制消息: " + message.type());
        }
    }

    private void answerOnlinePlayerQuery(BridgeMessage message) {
        getServer().getScheduler().runTask(this, () -> {
            List<? extends Player> onlinePlayers = getServer().getOnlinePlayers().stream()
                    .sorted((left, right) -> String.CASE_INSENSITIVE_ORDER.compare(
                            left.getName(), right.getName()))
                    .toList();

            JsonObject payload = new JsonObject();
            payload.addProperty("onlineCount", onlinePlayers.size());
            com.google.gson.JsonArray players = new com.google.gson.JsonArray();
            com.google.gson.JsonArray playerDetails = new com.google.gson.JsonArray();
            long nowNanos = System.nanoTime();
            for (Player player : onlinePlayers) {
                players.add(player.getName());
                long startedNanos = onlineSinceNanos.computeIfAbsent(
                        player.getUniqueId(), unused -> nowNanos);
                JsonObject detail = new JsonObject();
                detail.addProperty("name", player.getName());
                detail.addProperty("onlineSeconds", Math.max(0L,
                        TimeUnit.NANOSECONDS.toSeconds(nowNanos - startedNanos)));
                detail.addProperty("pingMs", Math.max(0, player.getPing()));
                playerDetails.add(detail);
            }
            payload.add("playerList", players);
            payload.add("playerDetails", playerDetails);
            payload.addProperty("tps1m", getServer().getTPS()[0]);
            payload.addProperty("mspt", getServer().getAverageTickTime());
            boolean includeLeaderboard = message.payload().has("includeLeaderboard")
                    && message.payload().get("includeLeaderboard").isJsonPrimitive()
                    && message.payload().get("includeLeaderboard").getAsBoolean();
            if (includeLeaderboard) {
                List<LeaderboardEntry> leaderboard = new ArrayList<>();
                for (OfflinePlayer knownPlayer : getServer().getOfflinePlayers()) {
                    String name = knownPlayer.getName();
                    if (name == null || name.isBlank()
                            || (!knownPlayer.hasPlayedBefore() && !knownPlayer.isOnline())) {
                        continue;
                    }
                    long totalTicks = Math.max(0, knownPlayer.getStatistic(Statistic.PLAY_ONE_MINUTE));
                    leaderboard.add(new LeaderboardEntry(
                            name, totalTicks / 20L, knownPlayer.isOnline()));
                }
                leaderboard.sort(Comparator
                        .comparingLong(LeaderboardEntry::totalSeconds).reversed()
                        .thenComparing(LeaderboardEntry::name, String.CASE_INSENSITIVE_ORDER));
                com.google.gson.JsonArray leaderboardPlayers = new com.google.gson.JsonArray();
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
            // Extra correlation data is ignored by the current bot.py but makes
            // logs and future concurrent request handling unambiguous.
            payload.addProperty("requestId", message.id());

            if (!sendControlMessage("query_list_response", payload)) {
                getLogger().warning("在线玩家查询完成时机器人后台已经断开，响应未发送。");
            }
        });
    }

    private record LeaderboardEntry(String name, long totalSeconds, boolean online) {
    }

    private void deliverBindResult(BridgeMessage message) {
        JsonObject payload = message.payload();
        if (!payload.has("success") || !payload.get("success").isJsonPrimitive()
                || !payload.getAsJsonPrimitive("success").isBoolean()) {
            getLogger().warning("bind_result 缺少布尔字段 success");
            return;
        }
        boolean success = payload.get("success").getAsBoolean();
        String resultText = payload.has("message") && payload.get("message").isJsonPrimitive()
                ? payload.get("message").getAsString()
                : (success ? "Matrix 账号绑定成功。" : "Matrix 账号绑定失败。");
        String playerUuid = payload.has("playerUuid") && payload.get("playerUuid").isJsonPrimitive()
                ? payload.get("playerUuid").getAsString()
                : "";
        String playerName = payload.has("playerId") && payload.get("playerId").isJsonPrimitive()
                ? payload.get("playerId").getAsString()
                : "";

        getServer().getScheduler().runTask(this, () -> {
            Player player = null;
            if (!playerUuid.isBlank()) {
                try {
                    player = getServer().getPlayer(UUID.fromString(playerUuid));
                } catch (IllegalArgumentException ignored) {
                    getLogger().warning("bind_result 包含无效的 playerUuid: " + playerUuid);
                }
            }
            if (player == null && !playerName.isBlank()) {
                player = getServer().getPlayerExact(playerName);
            }
            if (player != null) {
                player.sendMessage(Component.text(resultText,
                        success ? NamedTextColor.GREEN : NamedTextColor.RED));
            } else {
                getLogger().info("绑定结果对应的玩家已离线: " + playerName + "；结果: " + resultText);
            }
        });
    }

    private void warnAboutRemotePlaintext(BridgeConfig config) {
        if (!"ws".equalsIgnoreCase(config.url().getScheme())) {
            return;
        }
        String host = config.url().getHost();
        boolean obviousLoopback = host.equalsIgnoreCase("localhost")
                || host.equals("127.0.0.1")
                || host.equals("0:0:0:0:0:0:0:1")
                || host.equals("::1");
        if (!obviousLoopback) {
            getLogger().warning("bridge.url 使用非本机明文 ws://；远程部署时请改用 wss://。");
        }
    }

    private static String truncate(String value, int maxCodePoints) {
        if (value.codePointCount(0, value.length()) <= maxCodePoints) {
            return value;
        }
        int end = value.offsetByCodePoints(0, maxCodePoints);
        return value.substring(0, end) + "…";
    }
}
