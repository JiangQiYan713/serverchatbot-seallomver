package dev.serverchatbot.matrixbridge;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.bind.BindingCache;
import dev.serverchatbot.matrixbridge.bridge.BridgePolicy;
import dev.serverchatbot.matrixbridge.bridge.ControlMessages;
import dev.serverchatbot.matrixbridge.bridge.Features;
import dev.serverchatbot.matrixbridge.bridge.InboundMessages;
import dev.serverchatbot.matrixbridge.bridge.OutageNotices;
import dev.serverchatbot.matrixbridge.command.BindCommand;
import dev.serverchatbot.matrixbridge.command.BridgeCommand;
import dev.serverchatbot.matrixbridge.command.RegisterCommand;
import dev.serverchatbot.matrixbridge.command.UnbindCommand;
import dev.serverchatbot.matrixbridge.config.BridgeConfig;
import dev.serverchatbot.matrixbridge.config.ConfigUpdater;
import dev.serverchatbot.matrixbridge.config.SettingsOverlay;
import dev.serverchatbot.matrixbridge.event.ServerEventListener;
import dev.serverchatbot.matrixbridge.format.OutboundRenderer;
import dev.serverchatbot.matrixbridge.net.BridgeHost;
import dev.serverchatbot.matrixbridge.net.WebSocketBridge;
import dev.serverchatbot.matrixbridge.placeholder.Placeholders;
import dev.serverchatbot.matrixbridge.platform.Platform;
import dev.serverchatbot.matrixbridge.protocol.ProtocolCodec;
import dev.serverchatbot.matrixbridge.register.RegistrationStore;
import dev.serverchatbot.matrixbridge.social.Social;
import dev.serverchatbot.matrixbridge.web.WebRequestHandler;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.command.CommandSender;
import org.bukkit.command.PluginCommand;
import org.bukkit.configuration.InvalidConfigurationException;
import org.bukkit.configuration.file.YamlConfiguration;
import org.bukkit.entity.Player;
import org.bukkit.plugin.java.JavaPlugin;

import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.HexFormat;
import java.util.List;
import java.util.Objects;
import java.util.Optional;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * The Paper edition's entry point: loads config.yml, wires the parts together
 * and owns the connection to the backend and the bridge policy it sends.
 *
 * <ul>
 *   <li>{@link Placeholders}: PlaceholderAPI;</li>
 *   <li>{@link OutboundRenderer}: game → Matrix texts and layouts;</li>
 *   <li>{@link InboundMessages}: Matrix / other servers → game;</li>
 *   <li>{@link ControlMessages}: #list / #online, bindings, admin replies, module requests;</li>
 *   <li>{@link OutageNotices}: telling OPs when the backend is unreachable;</li>
 *   <li>{@link WebRequestHandler}: module_request from the website and other modules;</li>
 *   <li>{@link Features}: hello.features.</li>
 * </ul>
 */
public final class MatrixBridgePlugin extends JavaPlugin implements BridgeHost {
    private volatile BridgeConfig bridgeConfig;
    private volatile WebSocketBridge bridge;
    private final AtomicBoolean startupPending = new AtomicBoolean(true);
    private final long enabledAtNanos = System.nanoTime();
    private Platform platform;
    private final BindingCache bindingCache = new BindingCache(this::queryBindings);
    private RegistrationStore registrations;
    /** Set by the backend after each hello (bridge_policy); everything is bridged until then. */
    private volatile BridgePolicy policy = BridgePolicy.ALLOW_ALL;
    /** Unbound players already told that their chat is not bridged (this login). */
    private final Set<UUID> unboundHinted = ConcurrentHashMap.newKeySet();

    private final Placeholders placeholders = new Placeholders(this);
    private final OutboundRenderer outbound = new OutboundRenderer(this);
    private final InboundMessages inbound = new InboundMessages(this);
    private final ControlMessages control = new ControlMessages(this);
    private final OutageNotices outages = new OutageNotices(this);
    private final WebRequestHandler webRequests = new WebRequestHandler(this);
    private final Social social = new Social(this);

    // ------------------------------------------------------------ lifecycle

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
        placeholders.hook();
        getServer().getOnlinePlayers().forEach(this::notePlayerJoin);
        platform.registerEvents(this, new ServerEventListener(this));
        registerCommands();
        startConfiguredBridge();
    }

    private void registerCommands() {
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

    // ------------------------------------------------------------ parts

    public Platform platform() {
        return platform;
    }

    public BridgeConfig bridgeConfig() {
        return bridgeConfig;
    }

    public BindingCache bindingCache() {
        return bindingCache;
    }

    public RegistrationStore registrations() {
        return registrations;
    }

    public Placeholders placeholders() {
        return placeholders;
    }

    public OutboundRenderer outbound() {
        return outbound;
    }

    public WebRequestHandler webRequests() {
        return webRequests;
    }

    public Social social() {
        return social;
    }

    /** Sends a component to a player or the console, on any platform. */
    public void tell(CommandSender sender, Component message) {
        platform.send(sender, message);
    }

    // ------------------------------------------------------------ hello / stopping

    /** hello: this server's versions, features and integrations (see WebSocketBridge). */
    @Override
    public void fillHello(JsonObject hello) {
        hello.addProperty("pluginVersion", getDescription().getVersion());
        hello.addProperty("minecraftVersion", platform().minecraftVersion());
        hello.addProperty("serverSoftware", getServer().getName());
        hello.addProperty("platform", platform().name());
        hello.addProperty("serverVersion", getServer().getVersion());
        hello.addProperty("settingsSource", getConfig().getString(SettingsOverlay.SOURCE_KEY, "plugin"));
        JsonObject status = new JsonObject();
        status.addProperty("placeholderApi", placeholders.state());
        status.addProperty("pluginCount", getServer().getPluginManager().getPlugins().length);
        hello.add("pluginStatus", status);
        // True only for the first hello after the server (or plugin) started,
        // so the bot posts a startup report instead of "connection restored".
        hello.addProperty("startup", consumeStartupFlag());
        hello.add("features", Features.list());
        social.reset();
        hello.add("integrations", WebRequestHandler.integrations());
    }

    @Override
    public void fillStopping(JsonObject payload) {
        payload.addProperty("minecraftVersion", platform().minecraftVersion());
        payload.addProperty("uptimeSeconds", uptimeSeconds());
        payload.addProperty("onlineCount", getServer().getOnlinePlayers().size());
    }

    public boolean consumeStartupFlag() {
        return startupPending.getAndSet(false);
    }

    public long uptimeSeconds() {
        return TimeUnit.NANOSECONDS.toSeconds(System.nanoTime() - enabledAtNanos);
    }

    // ------------------------------------------------------------ sending

    public void publish(String type, JsonObject payload) {
        WebSocketBridge current = bridge;
        if (current != null) {
            current.publish(type, payload);
        }
    }

    /** Sends a control message; its id, or null when not connected. */
    public String sendControl(String type, JsonObject payload) {
        WebSocketBridge current = bridge;
        return current == null ? null : current.sendControl(type, payload);
    }

    public boolean sendControlMessage(String type, JsonObject payload) {
        return sendControl(type, payload) != null;
    }

    /** Sends a control request and remembers who to answer; false when offline. */
    public boolean sendRequest(String type, JsonObject payload, CommandSender replyTo) {
        return control.sendRequest(type, payload, replyTo);
    }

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

    private boolean queryBindings(List<String> names) {
        com.google.gson.JsonArray players = new com.google.gson.JsonArray();
        names.forEach(players::add);
        JsonObject payload = new JsonObject();
        payload.add("players", players);
        return sendControlMessage("binding_query", payload);
    }

    // ------------------------------------------------------------ players

    public void notePlayerJoin(Player player) {
        control.playerJoined(player);
        bindingCache.cached(player.getName()); // warm %matrixbridge_bind_id%
        outages.playerJoined(player);
    }

    public void notePlayerQuit(Player player) {
        control.playerQuit(player);
        unboundHinted.remove(player.getUniqueId());
    }

    // ------------------------------------------------------------ bridge policy

    public BridgePolicy policy() {
        return policy;
    }

    /** 2.6.0: chat / join / quit are reported by the BungeeCord proxy (see BridgePolicy). */
    public boolean proxied() {
        return policy.proxied();
    }

    /** 2.10.0: chat goes to the backend from this server (not proxied, or the backend asks for it). */
    public boolean sendsOwnChat() {
        return policy.sendsOwnChat();
    }

    /** bridge_policy from the backend (bridge I/O thread). */
    public void acceptPolicy(JsonObject payload) {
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
        YamlConfiguration merged = new YamlConfiguration();
        try {
            merged.loadFromString(getConfig().saveToString());
        } catch (InvalidConfigurationException error) {
            return;
        }
        if (!SettingsOverlay.followsBackend(merged)) {
            return;
        }
        int count = SettingsOverlay.apply(merged, settings);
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

    /**
     * Whether this player's chat goes to the backend. Unknown binding state
     * still sends; the backend makes the final call.
     */
    public boolean shouldSendChat(Player player) {
        if (policy.unboundSendChat()) {
            return true;
        }
        Optional<String> binding = bindingCache.cached(player.getName());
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

    // ------------------------------------------------------------ connection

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
        outages.reset();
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

    public boolean reconnect() {
        WebSocketBridge current = bridge;
        if (current == null) {
            return false;
        }
        current.reconnectNow();
        return true;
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
                        + bridgeConfig.watchdog().slowRetry().toMinutes() + " 分钟重试）"
                : "正在等待连接";
        return "Matrix 桥接" + state + "，待确认事件 " + current.pendingCount() + " 条。服务端接口："
                + platform.name() + "。 PlaceholderAPI 联动：" + placeholders.state() + "。";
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
                inbound::acceptMatrix,
                inbound::acceptRelay,
                control::accept,
                outages::onSlowRetry
        );
        bridge = replacement;
        replacement.start();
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
}
