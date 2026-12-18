package dev.serverchatbot.matrixbridge;

import dev.serverchatbot.matrixbridge.bridge.BridgePolicy;
import dev.serverchatbot.matrixbridge.command.BindCommand;
import dev.serverchatbot.matrixbridge.command.BridgeCommand;
import dev.serverchatbot.matrixbridge.command.RegisterCommand;
import dev.serverchatbot.matrixbridge.command.UnbindCommand;
import dev.serverchatbot.matrixbridge.event.ServerEventListener;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.bind.BindingCache;
import dev.serverchatbot.matrixbridge.config.ConfigUpdater;
import dev.serverchatbot.matrixbridge.platform.Platform;
import dev.serverchatbot.matrixbridge.register.RegistrationStore;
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
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.flattener.ComponentFlattener;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.minimessage.MiniMessage;
import net.kyori.adventure.text.minimessage.tag.resolver.Placeholder;
import org.bukkit.command.CommandSender;
import org.bukkit.command.PluginCommand;
import org.bukkit.entity.Player;
import org.bukkit.OfflinePlayer;
import org.bukkit.Statistic;
import org.bukkit.plugin.java.JavaPlugin;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.HashMap;
import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.util.Objects;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.HexFormat;
import java.util.Map;
import java.security.SecureRandom;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

public final class MatrixBridgePlugin extends JavaPlugin implements dev.serverchatbot.matrixbridge.net.BridgeHost {
    private static final MiniMessage MINI_MESSAGE = MiniMessage.miniMessage();
    private static final PlainTextComponentSerializer PLAIN = PlainTextComponentSerializer.plainText();
    private static final int LEADERBOARD_LIMIT = 60;

    private volatile BridgeConfig bridgeConfig;
    private volatile WebSocketBridge bridge;
    private volatile PlaceholderResolver placeholderResolver = PlaceholderResolver.NONE;
    private final AtomicBoolean startupPending = new AtomicBoolean(true);
    private final long enabledAtNanos = System.nanoTime();
    private final Map<UUID, Long> onlineSinceNanos = new HashMap<>();
    private Platform platform;
    private final BindingCache bindingCache = new BindingCache(this::queryBindings);
    private RegistrationStore registrations;
    /** Bridge request id -> who asked (admin bind / unbind replies). */
    private final Map<String, CommandSender> pendingReplies = new ConcurrentHashMap<>();
    /** Ops already told about the current outage. */
    private final Set<UUID> outageNotified = ConcurrentHashMap.newKeySet();
    private volatile boolean outage;
    /** Set by the backend after each hello (bridge_policy); everything is bridged until then. */
    private volatile BridgePolicy policy = BridgePolicy.ALLOW_ALL;
    /** Unbound players already told that their chat is not bridged (this login). */
    private final Set<UUID> unboundHinted = ConcurrentHashMap.newKeySet();
    private final dev.serverchatbot.matrixbridge.web.WebRequestHandler webRequests =
            new dev.serverchatbot.matrixbridge.web.WebRequestHandler(this);
    private final dev.serverchatbot.matrixbridge.social.Social social =
            new dev.serverchatbot.matrixbridge.social.Social(this);

    public dev.serverchatbot.matrixbridge.social.Social social() {
        return social;
    }

    @Override
    public void onEnable() {
        platform = Platform.detect(this);
        getLogger().info("服务端接口：" + platform.name() + "（" + getServer().getName() + " "
                + platform.minecraftVersion() + "）");
        updateConfigFile();
        saveDefaultConfig();
        try {
            bridgeConfig = BridgeConfig.from(getConfig());
        } catch (IllegalArgumentException exception) {
            getLogger().severe("配置无效，插件已停用: " + exception.getMessage());
            getServer().getPluginManager().disablePlugin(this);
            return;
        }
        registrations = new RegistrationStore(new File(getDataFolder(), "registrations.yml"));

        hookPlaceholderApi();
        getServer().getOnlinePlayers().forEach(this::notePlayerJoin);
        platform.registerEvents(this, new ServerEventListener(this));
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
        PluginCommand unbindCommand = getCommand("matrixunbind");
        if (unbindCommand != null) {
            UnbindCommand executor = new UnbindCommand(this);
            unbindCommand.setExecutor(executor);
            unbindCommand.setTabCompleter(executor);
        }
        PluginCommand registerCommand = getCommand("matrixreg");
        if (registerCommand != null) {
            registerCommand.setExecutor(new RegisterCommand(this));
        }
        startConfiguredBridge();
    }

    /** Merges an older config.yml into the bundled layout (with a backup). */
    private void updateConfigFile() {
        try {
            ConfigUpdater.Result result = ConfigUpdater.update(
                    new File(getDataFolder(), "config.yml"),
                    () -> new InputStreamReader(
                            Objects.requireNonNull(getResource("config.yml"), "config.yml"),
                            StandardCharsets.UTF_8));
            if (result.updated()) {
                getLogger().info("config.yml 已从版本 " + result.fromVersion() + " 升级到 " + result.toVersion()
                        + "，原有设置全部保留；旧文件备份在 " + result.backup().getPath());
                if (!result.added().isEmpty()) {
                    getLogger().info("新增配置项（使用默认值）：" + String.join(", ", result.added()));
                }
                reloadConfig();
            }
        } catch (IOException | RuntimeException error) {
            getLogger().warning("自动更新 config.yml 失败，继续使用原文件: " + error);
        }
    }

    @Override
    public void onDisable() {
        WebSocketBridge current = bridge;
        bridge = null;
        if (current != null) {
            current.close(platform != null && platform.isStopping());
        }
    }

    public Platform platform() {
        return platform;
    }

    public BindingCache bindingCache() {
        return bindingCache;
    }

    public RegistrationStore registrations() {
        return registrations;
    }

    /** Sends a component to a player or the console, on any platform. */
    public void tell(CommandSender sender, Component message) {
        platform.send(sender, message);
    }

    private boolean queryBindings(List<String> names) {
        com.google.gson.JsonArray players = new com.google.gson.JsonArray();
        names.forEach(players::add);
        JsonObject payload = new JsonObject();
        payload.add("players", players);
        return sendControlMessage("binding_query", payload);
    }

    /** Sends a control request and remembers who to answer; false when offline. */
    public boolean sendRequest(String type, JsonObject payload, CommandSender replyTo) {
        WebSocketBridge current = bridge;
        String id = current == null ? null : current.sendControl(type, payload);
        if (id == null) {
            return false;
        }
        pendingReplies.put(id, replyTo);
        getServer().getScheduler().runTaskLater(this, () -> {
            CommandSender sender = pendingReplies.remove(id);
            if (sender != null) {
                tell(sender, Component.text("机器人后台没有回应（可能版本低于 1.0.0），请稍后重试。",
                        NamedTextColor.RED));
            }
        }, 20L * 10);
        return true;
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
                case "displayname" -> LayoutTemplate.stripMarkers(platform.displayName(player));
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

    private ComponentFlattener flattener() {
        return platform.flattener();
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
                getLogger().warning("PlaceholderAPI 解析 extra." + key + " 失败，保留原文: " + exception);
                result.addProperty(key, template);
            }
        });
        return result;
    }

    /** One %placeholder% for this player; null when PAPI is unavailable. */
    public String resolvePlaceholder(Player player, String token) {
        PlaceholderResolver resolver = placeholderResolver;
        if (!resolver.available()) {
            return null;
        }
        String value = resolver.resolve(player, token);
        return value == null || value.equals(token) ? null : PLAIN.serialize(RichText.fromLegacy(value));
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
            try {
                if (new dev.serverchatbot.matrixbridge.placeholder.MatrixBridgeExpansion(this).register()) {
                    getLogger().info("已注册占位符 %matrixbridge_bind_id% 和 %matrixbridge_bind_id_<玩家名>%。");
                }
            } catch (RuntimeException | LinkageError error) {
                getLogger().warning("注册 PlaceholderAPI 扩展失败: " + error);
            }
        } else {
            placeholderResolver = PlaceholderResolver.NONE;
        }
    }

    /** True exactly once: for the first hello after this plugin instance was enabled. */
    /** hello: this server's versions, features and integrations (see WebSocketBridge). */
    @Override
    public void fillHello(com.google.gson.JsonObject hello) {
        hello.addProperty("pluginVersion", getDescription().getVersion());
        hello.addProperty("minecraftVersion", platform().minecraftVersion());
        hello.addProperty("serverSoftware", getServer().getName());
        hello.addProperty("platform", platform().name());
        hello.addProperty("serverVersion", getServer().getVersion());
        hello.addProperty("settingsSource",
                getConfig().getString(dev.serverchatbot.matrixbridge.config.SettingsOverlay.SOURCE_KEY, "plugin"));
        com.google.gson.JsonObject status = new com.google.gson.JsonObject();
        status.addProperty("placeholderApi", placeholderApiState());
        status.addProperty("pluginCount", getServer().getPluginManager().getPlugins().length);
        hello.add("pluginStatus", status);
        // True only for the first hello after the server (or plugin) started,
        // so the bot posts a startup report instead of "connection restored".
        hello.addProperty("startup", consumeStartupFlag());
        // 1.1: the backend may send bridge_policy and module_request.
        com.google.gson.JsonArray features = new com.google.gson.JsonArray();
        features.add("bridge_policy");
        features.add("module_request");
        // 2.0.0-alpha.2: answers module_jcoin's jcoin.sync / jcoin.check / jcoin.notify
        features.add("jcoin");
        // 2.1.0: answers module_social's social.enable / social.say / social.tell
        features.add("social");
        // 2.3.0: web.register (registration from the website, AuthMe's limits) and jcoin.commands
        features.add("web_register");
        features.add("jcoin_commands");
        // 2.6.0: behind a BungeeCord proxy with our proxy plugin, chat / join / quit come from the proxy
        // when the backend says so (bridge_policy proxied)
        features.add("proxied");
        // 2.10.0: behind the proxy, still sends its own chat (message-format) when bridge_policy serverChat is true
        features.add("proxied_chat");
        // 2.11.0: web.perf (服务器性能历史) and web.leaderboard.page up to 500 rows (多服运算排行)
        features.add("web_perf");
        hello.add("features", features);
        social().reset();
        hello.add("integrations", dev.serverchatbot.matrixbridge.web.WebRequestHandler.integrations());
    }

    @Override
    public void fillStopping(com.google.gson.JsonObject payload) {
        payload.addProperty("minecraftVersion", platform().minecraftVersion());
        payload.addProperty("uptimeSeconds", uptimeSeconds());
        payload.addProperty("onlineCount", getServer().getOnlinePlayers().size());
    }

    /** 2.6.0: chat / join / quit are reported by the BungeeCord proxy (see BridgePolicy). */
    public boolean proxied() {
        return policy.proxied();
    }

    /** 2.10.0: chat goes to the backend from this server (not proxied, or the backend asks for it). */
    public boolean sendsOwnChat() {
        return policy.sendsOwnChat();
    }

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
        return current != null && current.sendControl(type, payload) != null;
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
        bindingCache.cached(player.getName()); // warm %matrixbridge_bind_id%
        if (outage && player.isOp() && bridgeConfig.watchdog().notifyOps()
                && outageNotified.add(player.getUniqueId())) {
            getServer().getScheduler().runTaskLater(this, () -> {
                if (player.isOnline()) {
                    tell(player, outageNotice());
                }
            }, 40L);
        }
    }

    private Component outageNotice() {
        BridgeConfig.WatchdogSettings watchdog = bridgeConfig.watchdog();
        return Component.text("[MatrixChatBridge] 无法连接机器人后台，Matrix 消息转发已暂停；正在每 "
                + watchdog.slowRetry().toMinutes() + " 分钟重试一次。可执行 /matrixbridge reconnect 立即重试，"
                + "详情见服务器控制台。", NamedTextColor.RED);
    }

    /** Called by the bridge (I/O thread) when slow retries start or end. */
    private void onSlowRetry(boolean slow) {
        outage = slow;
        if (!slow) {
            outageNotified.clear();
            return;
        }
        if (!bridgeConfig.watchdog().notifyOps()) {
            return;
        }
        getServer().getScheduler().runTask(this, () -> {
            for (Player player : getServer().getOnlinePlayers()) {
                if (player.isOp() && outageNotified.add(player.getUniqueId())) {
                    tell(player, outageNotice());
                }
            }
        });
    }

    public void notePlayerQuit(Player player) {
        onlineSinceNanos.remove(player.getUniqueId());
        unboundHinted.remove(player.getUniqueId());
    }

    // ------------------------------------------------------- bridge policy

    private void acceptPolicy(JsonObject payload) {
        BridgePolicy next = BridgePolicy.from(payload);
        if (!next.equals(policy)) {
            getLogger().info("后台桥接范围：未绑定玩家 聊天转发=" + (next.unboundSendChat() ? "开" : "关")
                    + "，接收 Matrix 消息=" + (next.unboundReceiveMessages() ? "开" : "关"));
        }
        if (next.proxied() != policy.proxied()) {
            getLogger().info(next.proxied()
                    ? "本服在 BungeeCord 代理 " + next.proxy() + " 之后：聊天 / 上下线由代理转发，本服不再重复发送"
                    : "代理已断开：本服恢复自己转发聊天 / 上下线");
        }
        policy = next;
        JsonElement settings = payload.get("settings");
        JsonObject pushed = settings != null && settings.isJsonObject() ? settings.getAsJsonObject() : new JsonObject();
        getServer().getScheduler().runTask(this, () -> applyBackendSettings(pushed));
        if (!next.unboundSendChat() || !next.unboundReceiveMessages()) {
            getServer().getScheduler().runTask(this, () ->
                    getServer().getOnlinePlayers().forEach(player -> bindingCache.cached(player.getName())));
        }
    }

    /**
     * With {@code bridge.settings-source: backend}, the bridging sections the
     * backend sends (plugin_settings in config_MCserver.yml) are laid over
     * config.yml. Connection settings never change here, so no reconnect.
     */
    private void applyBackendSettings(JsonObject settings) {
        org.bukkit.configuration.file.YamlConfiguration merged = new org.bukkit.configuration.file.YamlConfiguration();
        try {
            merged.loadFromString(getConfig().saveToString());
        } catch (org.bukkit.configuration.InvalidConfigurationException error) {
            return;
        }
        if (!dev.serverchatbot.matrixbridge.config.SettingsOverlay.followsBackend(merged)) {
            return;
        }
        int count = dev.serverchatbot.matrixbridge.config.SettingsOverlay.apply(merged, settings);
        try {
            BridgeConfig next = BridgeConfig.from(merged);
            boolean changed = !next.equals(bridgeConfig);
            bridgeConfig = next;
            if (changed) {
                getLogger().info(count == 0
                        ? "bridge.settings-source: backend —— 后台没有为本服下发设置，使用 config.yml。"
                        : "已应用后台下发的桥接设置（" + count + " 项，覆盖 config.yml 中的同名项）。");
            }
        } catch (IllegalArgumentException error) {
            getLogger().warning("后台下发的桥接设置无效，继续使用 config.yml：" + error.getMessage());
        }
    }

    public BridgePolicy policy() {
        return policy;
    }

    /**
     * Whether this player's chat goes to the backend. Unknown binding state
     * still sends; the backend makes the final call.
     */
    public boolean shouldSendChat(Player player) {
        if (policy.unboundSendChat()) {
            return true;
        }
        java.util.Optional<String> binding = bindingCache.cached(player.getName());
        if (binding == null || binding.isPresent()) {
            return true;
        }
        String hint = bridgeConfig.binding().unboundChatHint();
        if (bridgeConfig.binding().unboundChatHintEnabled() && hint != null && !hint.isBlank()
                && unboundHinted.add(player.getUniqueId())) {
            getServer().getScheduler().runTask(this, () -> {
                if (player.isOnline()) {
                    tell(player, Component.text(hint, NamedTextColor.GRAY));
                }
            });
        }
        return false;
    }

    /** Matrix / relay messages: every player, or only bound ones when the backend says so. */
    private void broadcastBridged(Component message) {
        if (policy.unboundReceiveMessages()) {
            platform.broadcast(message);
            return;
        }
        for (Player player : getServer().getOnlinePlayers()) {
            java.util.Optional<String> binding = bindingCache.cached(player.getName());
            if (binding != null && binding.isPresent()) {
                tell(player, message);
            }
        }
        tell(getServer().getConsoleSender(), message);
    }

    // ------------------------------------------------------------- website

    public void sendModuleResponse(String requestId, JsonObject data, String error) {
        JsonObject payload = new JsonObject();
        payload.addProperty("requestId", requestId);
        payload.addProperty("ok", error == null);
        if (data != null) {
            payload.add("data", data);
        }
        if (error != null) {
            payload.addProperty("error", error);
        }
        sendControlMessage("module_response", payload);
    }

    /** Placeholders for a possibly offline player; unknown ones stay as written. */
    public String resolveOfflinePlaceholders(OfflinePlayer player, String template) {
        PlaceholderResolver resolver = placeholderResolver;
        if (!resolver.available()) {
            return template;
        }
        return PLAIN.serialize(RichText.fromLegacy(resolver.resolveOffline(player, template)));
    }

    /** Like {@link #resolveOfflinePlaceholders} for a Player object (online or loaded by OpenInv). */
    public String resolvePlayerPlaceholders(Player player, String template) {
        PlaceholderResolver resolver = placeholderResolver;
        if (!resolver.available()) {
            return template;
        }
        return PLAIN.serialize(RichText.fromLegacy(resolver.resolve(player, template)));
    }

    /** §-formatted text → plain text. */
    public String plainLegacy(String legacy) {
        return legacy == null ? "" : PLAIN.serialize(RichText.fromLegacy(legacy));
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
        updateConfigFile();
        reloadConfig();
        BridgeConfig newConfig = BridgeConfig.from(getConfig());
        outage = false;
        outageNotified.clear();
        bindingCache.clear();
        policy = BridgePolicy.ALLOW_ALL;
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
        String state = current.isConnected() ? "已连接"
                : current.isInSlowRetry()
                ? "无法连接（已连续失败 " + current.consecutiveFailures() + " 次，每 "
                        + config().watchdog().slowRetry().toMinutes() + " 分钟重试）"
                : "正在等待连接";
        return "Matrix 桥接" + state + "，待确认事件 " + current.pendingCount() + " 条。服务端接口："
                + platform.name() + "。" + placeholderSummary();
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
                config.connection(),
                new ProtocolCodec(),
                this::acceptMatrixMessage,
                this::acceptRelayMessage,
                this::acceptControlMessage,
                this::onSlowRetry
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
            broadcastBridged(rendered);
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
            broadcastBridged(rendered);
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
            case "binding_info" -> acceptBindingInfo(message.payload());
            case "unbind_result", "admin_bind_result" -> deliverReply(message);
            case "bridge_policy" -> acceptPolicy(message.payload());
            case "module_request" -> webRequests.handle(message.payload());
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
            Double tps = platform.tps();
            Double mspt = platform.mspt();
            if (tps != null) {
                payload.addProperty("tps1m", tps);
            }
            if (mspt != null) {
                payload.addProperty("mspt", mspt);
            }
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
                tell(player, Component.text(resultText,
                        success ? NamedTextColor.GREEN : NamedTextColor.RED));
            } else {
                getLogger().info("绑定结果对应的玩家已离线: " + playerName + "；结果: " + resultText);
            }
        });
    }

    private BridgeConfig config() {
        return bridgeConfig;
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
                bindingCache.update(player, string(binding, "matrixId"));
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
            bindingCache.update(player, string(payload, "matrixId"));
        }
        getServer().getScheduler().runTask(this, () -> {
            Component reply = Component.text(text.isBlank() ? (success ? "完成。" : "失败。") : text,
                    success ? NamedTextColor.GREEN : NamedTextColor.RED);
            if (sender != null) {
                tell(sender, reply);
            } else {
                getLogger().info("后台回复（请求者已离开）：" + text);
            }
        });
    }

    private static String string(JsonObject object, String key) {
        JsonElement value = object.get(key);
        return value != null && value.isJsonPrimitive() ? value.getAsString() : "";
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
