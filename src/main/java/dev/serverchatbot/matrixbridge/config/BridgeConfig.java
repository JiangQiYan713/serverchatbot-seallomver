package dev.serverchatbot.matrixbridge.config;

import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.format.TextColor;
import org.bukkit.configuration.ConfigurationSection;
import org.bukkit.configuration.file.FileConfiguration;

import java.net.URI;
import java.time.Duration;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

public record BridgeConfig(
        boolean enabled,
        URI url,
        String serverId,
        String serverName,
        String relayGroup,
        int gamePort,
        String token,
        Duration connectTimeout,
        Duration reconnectInitial,
        Duration reconnectMax,
        int maxPendingEvents,
        int maxInboundMessageLength,
        EventSettings events,
        String inboundFormat,
        boolean logInboundToConsole,
        String relayFormat,
        boolean logRelayToConsole,
        PlaceholderSettings placeholders,
        FormattingSettings formatting,
        Map<String, String> rooms,
        LayoutSettings layout,
        WatchdogSettings watchdog,
        BindingSettings binding,
        RegistrationSettings registration,
        WebsiteSettings website
) {
    static final String DEFAULT_UNBOUND_HINT =
            "你还没有绑定 Matrix 账号，聊天不会同步到 Matrix 房间。在 Matrix 房间发送 #bind 获取验证码，再输入 /matrixbind <验证码> 绑定。";
    private static final Pattern EXTRA_KEY = Pattern.compile("[A-Za-z0-9_-]{1,32}");
    // Internal room ID (!opaque:server) or alias (#name:server); the bot resolves aliases.
    private static final Pattern ROOM_ID = Pattern.compile("[!#][^\\s:]+:\\S+");
    private static final Pattern HEX_COLOR = Pattern.compile("#[0-9a-fA-F]{6}");
    /** Plugin config key -> protocol key sent in hello.rooms. */
    private static final Map<String, String> ROOM_KEYS = Map.of(
            "chat", "chat",
            "join-quit", "join_quit",
            "death", "death",
            "advancement", "advancement",
            "server-status", "server_status"
    );

    public static BridgeConfig from(FileConfiguration config) {
        URI url = parseWebSocketUri(config.getString("bridge.url", "ws://127.0.0.1:8766/minecraft"));
        String serverId = requireText(config.getString("bridge.server-id"), "bridge.server-id");
        String serverName = requireText(config.getString("bridge.server-name", serverId), "bridge.server-name");
        String relayGroup = requireText(config.getString("bridge.relay-group", "main"), "bridge.relay-group");
        int gamePort = port(config.getInt("bridge.game-port", 25565), "bridge.game-port");
        String token = requireText(config.getString("bridge.token"), "bridge.token");

        int connectTimeout = positive(config.getInt("bridge.connect-timeout-seconds", 10),
                "bridge.connect-timeout-seconds");
        int reconnectInitial = positive(config.getInt("bridge.reconnect-initial-seconds", 1),
                "bridge.reconnect-initial-seconds");
        int reconnectMax = positive(config.getInt("bridge.reconnect-max-seconds", 30),
                "bridge.reconnect-max-seconds");
        if (reconnectMax < reconnectInitial) {
            throw new IllegalArgumentException("bridge.reconnect-max-seconds must be >= reconnect-initial-seconds");
        }

        EventSettings eventSettings = new EventSettings(
                config.getBoolean("events.player-join", true),
                config.getBoolean("events.player-quit", true),
                config.getBoolean("events.player-chat", true),
                config.getBoolean("events.player-death", true),
                config.getBoolean("events.advancement", true)
        );

        return new BridgeConfig(
                config.getBoolean("bridge.enabled", true),
                url,
                serverId,
                serverName,
                relayGroup,
                gamePort,
                token,
                Duration.ofSeconds(connectTimeout),
                Duration.ofSeconds(reconnectInitial),
                Duration.ofSeconds(reconnectMax),
                positive(config.getInt("bridge.max-pending-events", 1000), "bridge.max-pending-events"),
                positive(config.getInt("bridge.max-inbound-message-length", 500),
                        "bridge.max-inbound-message-length"),
                eventSettings,
                requireText(config.getString("inbound.format"), "inbound.format"),
                config.getBoolean("inbound.log-to-console", true),
                requireText(config.getString("relay.format",
                        "<gold>[<server>]</gold><aqua>\\<<author>></aqua><white><message></white>"),
                        "relay.format"),
                config.getBoolean("relay.log-to-console", true),
                placeholderSettings(config),
                formattingSettings(config),
                rooms(config),
                layoutSettings(config),
                new WatchdogSettings(
                        config.getBoolean("bridge.watchdog.enabled", true),
                        Duration.ofSeconds(atLeast(config.getInt("bridge.watchdog.idle-timeout-seconds", 60), 15,
                                "bridge.watchdog.idle-timeout-seconds")),
                        Duration.ofSeconds(atLeast(config.getInt("bridge.watchdog.ping-interval-seconds", 20), 5,
                                "bridge.watchdog.ping-interval-seconds")),
                        positive(config.getInt("bridge.watchdog.fast-retry-attempts", 3),
                                "bridge.watchdog.fast-retry-attempts"),
                        Duration.ofMinutes(positive(config.getInt("bridge.watchdog.slow-retry-minutes", 10),
                                "bridge.watchdog.slow-retry-minutes")),
                        config.getBoolean("bridge.watchdog.notify-ops", true)
                ),
                new BindingSettings(
                        config.getString("binding.placeholder-unbound", "未绑定"),
                        config.getString("binding.placeholder-loading", ""),
                        config.getString("binding.unbound-chat-hint", DEFAULT_UNBOUND_HINT),
                        config.getBoolean("binding.unbound-chat-hint-enabled", false)
                ),
                registrationSettings(config),
                new WebsiteSettings(config.getBoolean("website.enabled", true),
                        List.copyOf(config.getStringList("website.resource-packs")),
                        config.getBoolean("website.skin-library", true))
        );
    }

    private static RegistrationSettings registrationSettings(FileConfiguration config) {
        String condition = config.getString("registration.condition", "");
        try {
            dev.serverchatbot.matrixbridge.register.Condition.parse(condition == null ? "" : condition);
        } catch (IllegalArgumentException error) {
            throw new IllegalArgumentException("registration.condition 有误: " + error.getMessage());
        }
        return new RegistrationSettings(
                config.getBoolean("registration.enabled", false),
                condition == null ? "" : condition.trim(),
                positive(config.getInt("registration.cooldown-days", 7), "registration.cooldown-days"),
                config.getString("registration.deny-message", "你暂时不满足申请条件。"),
                config.getString("registration.pending-message",
                        "已记录你的申请。自动发放邀请码的功能尚未开放，请联系服务器 owner 获取 Matrix 邀请码。")
        );
    }

    private static int atLeast(int value, int minimum, String path) {
        if (value < minimum) {
            throw new IllegalArgumentException(path + " must be at least " + minimum);
        }
        return value;
    }

    /** Silent reconnect after idle-timeout; slow retries after repeated failures. */
    /** The part {@link dev.serverchatbot.matrixbridge.net.WebSocketBridge} needs (shared with the proxy plugin). */
    public dev.serverchatbot.matrixbridge.net.ConnectionSettings connection() {
        return new dev.serverchatbot.matrixbridge.net.ConnectionSettings(url, serverId, serverName, relayGroup, gamePort,
                token, connectTimeout, reconnectInitial, reconnectMax, maxPendingEvents, rooms,
                new dev.serverchatbot.matrixbridge.net.ConnectionSettings.Watchdog(watchdog.enabled(),
                        watchdog.idleTimeout(), watchdog.pingInterval(), watchdog.fastRetryAttempts(), watchdog.slowRetry()));
    }

    public record WatchdogSettings(
            boolean enabled,
            Duration idleTimeout,
            Duration pingInterval,
            int fastRetryAttempts,
            Duration slowRetry,
            boolean notifyOps
    ) {
    }

    /** Text for %matrixbridge_bind_id…% when unbound / not yet known. */
    public record BindingSettings(String unboundText, String loadingText, String unboundChatHint,
                                  boolean unboundChatHintEnabled) {
    }

    /**
     * Requests from the backend's module_MCwebsite (AuthMe login, player info).
     * {@code resourcePacks}: extra resource pack zips (paths below the server
     * folder) the website may read to draw items; {@code skinLibrary}: whether
     * the website may add / delete SkinsRestorer custom skins.
     */
    public record WebsiteSettings(boolean enabled, List<String> resourcePacks, boolean skinLibrary) {
    }

    /** /matrixreg: who may ask for a Matrix invite, and how often. */
    public record RegistrationSettings(
            boolean enabled,
            String condition,
            int cooldownDays,
            String denyMessage,
            String pendingMessage
    ) {
    }

    /** Event kinds with a message-format template. */
    public static final List<String> LAYOUT_KINDS = List.of("chat", "join", "quit", "death", "advancement");

    private static LayoutSettings layoutSettings(FileConfiguration config) {
        // A config written before message-format existed keeps its
        // placeholderapi.*-format templates, wrapped in the old prefix.
        Map<String, String> fallback = Map.of(
                "chat", "{avatar}[{server}]<{player}> " + config.getString("placeholderapi.chat-format", "{message}"),
                "join", "{avatar}[{server}]{player}上线了",
                "quit", "{avatar}[{server}]{player}下线了",
                "death", "{avatar}[{server}]" + config.getString("placeholderapi.death-format", "{message}"),
                "advancement", "{avatar}[{server}]"
                        + config.getString("placeholderapi.advancement-format", "{message}")
        );
        Map<String, String> templates = new LinkedHashMap<>();
        for (String kind : LAYOUT_KINDS) {
            String path = "message-format." + kind;
            String value = config.isSet(path) ? config.getString(path) : fallback.get(kind);
            templates.put(kind, value == null ? "" : value);
        }
        return new LayoutSettings(config.getBoolean("message-format.enabled", true), Map.copyOf(templates));
    }

    private static FormattingSettings formattingSettings(FileConfiguration config) {
        List<TextColor> ignored = new ArrayList<>();
        List<String> raw = config.isList("formatting.ignored-colors")
                ? config.getStringList("formatting.ignored-colors")
                : List.of("#FFFFFF");
        for (String value : raw) {
            String text = value == null ? "" : value.trim();
            TextColor color = HEX_COLOR.matcher(text).matches()
                    ? TextColor.fromHexString(text)
                    : NamedTextColor.NAMES.value(text.toLowerCase(Locale.ROOT));
            if (color == null) {
                throw new IllegalArgumentException("formatting.ignored-colors 包含无效颜色: " + value);
            }
            ignored.add(TextColor.color(color.value()));
        }
        return new FormattingSettings(
                config.getBoolean("formatting.minecraft-to-matrix", true),
                config.getBoolean("formatting.matrix-to-minecraft", true),
                Set.copyOf(ignored)
        );
    }

    private static Map<String, String> rooms(FileConfiguration config) {
        Map<String, String> rooms = new LinkedHashMap<>();
        ROOM_KEYS.forEach((key, protocolKey) -> {
            String value = config.getString("rooms." + key, "");
            if (value == null || value.isBlank()) {
                return;
            }
            String roomId = value.trim();
            if (!ROOM_ID.matcher(roomId).matches()) {
                throw new IllegalArgumentException(
                        "rooms." + key + " 必须是 ! 开头的房间 ID 或 # 开头的房间别名: " + roomId);
            }
            rooms.put(protocolKey, roomId);
        });
        return Map.copyOf(rooms);
    }

    private static PlaceholderSettings placeholderSettings(FileConfiguration config) {
        Map<String, String> extra = new LinkedHashMap<>();
        ConfigurationSection section = config.getConfigurationSection("placeholderapi.extra");
        if (section != null) {
            for (String key : section.getKeys(false)) {
                if (!EXTRA_KEY.matcher(key).matches()) {
                    throw new IllegalArgumentException(
                            "placeholderapi.extra key must match [A-Za-z0-9_-]{1,32}: " + key);
                }
                String value = section.getString(key);
                if (value != null) {
                    extra.put(key, value);
                }
            }
        }
        return new PlaceholderSettings(
                config.getBoolean("placeholderapi.enabled", true),
                config.getString("placeholderapi.chat-format", "{message}"),
                config.getString("placeholderapi.death-format", "{message}"),
                config.getString("placeholderapi.advancement-format", "{message}"),
                Map.copyOf(extra)
        );
    }

    /**
     * message-format: templates for the whole line shown in Matrix.
     * An empty template means "send nothing special" (backend default layout).
     */
    public record LayoutSettings(boolean enabled, Map<String, String> templates) {
        public String template(String kind) {
            return templates.getOrDefault(kind, "");
        }
    }

    public boolean hasPlaceholderToken() {
        return token.equals("CHANGE_ME");
    }

    private static URI parseWebSocketUri(String value) {
        String text = requireText(value, "bridge.url");
        URI uri;
        try {
            uri = URI.create(text);
        } catch (IllegalArgumentException exception) {
            throw new IllegalArgumentException("bridge.url is not a valid URI", exception);
        }
        if (!"ws".equalsIgnoreCase(uri.getScheme()) && !"wss".equalsIgnoreCase(uri.getScheme())) {
            throw new IllegalArgumentException("bridge.url must use ws:// or wss://");
        }
        if (uri.getHost() == null) {
            throw new IllegalArgumentException("bridge.url must include a host");
        }
        return uri;
    }

    private static int positive(int value, String path) {
        if (value <= 0) {
            throw new IllegalArgumentException(path + " must be greater than zero");
        }
        return value;
    }

    private static int port(int value, String path) {
        if (value < 1 || value > 65535) {
            throw new IllegalArgumentException(path + " must be between 1 and 65535");
        }
        return value;
    }

    private static String requireText(String value, String path) {
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException(path + " must not be blank");
        }
        return value.trim();
    }

    public record EventSettings(
            boolean playerJoin,
            boolean playerQuit,
            boolean playerChat,
            boolean playerDeath,
            boolean advancement
    ) {
    }

    /**
     * PlaceholderAPI integration for messages forwarded to Matrix. Formats are
     * plain text templates: %placeholders% are resolved for the event's player
     * and {message} is replaced by the original, unparsed message.
     */
    public record PlaceholderSettings(
            boolean enabled,
            String chatFormat,
            String deathFormat,
            String advancementFormat,
            Map<String, String> extra
    ) {
    }

    /** Rich text conversion in both directions. */
    public record FormattingSettings(
            boolean minecraftToMatrix,
            boolean matrixToMinecraft,
            Set<TextColor> ignoredColors
    ) {
    }
}
