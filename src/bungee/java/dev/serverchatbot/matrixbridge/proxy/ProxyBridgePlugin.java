package dev.serverchatbot.matrixbridge.proxy;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.format.RichText;
import dev.serverchatbot.matrixbridge.net.BridgeHost;
import dev.serverchatbot.matrixbridge.net.WebSocketBridge;
import dev.serverchatbot.matrixbridge.protocol.BridgeMessage;
import dev.serverchatbot.matrixbridge.protocol.MatrixInboundMessage;
import dev.serverchatbot.matrixbridge.protocol.ProtocolCodec;
import dev.serverchatbot.matrixbridge.protocol.RelayInboundMessage;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.serializer.legacy.LegacyComponentSerializer;
import net.md_5.bungee.api.ChatColor;
import net.md_5.bungee.api.CommandSender;
import net.md_5.bungee.api.chat.BaseComponent;
import net.md_5.bungee.api.chat.TextComponent;
import net.md_5.bungee.api.config.ServerInfo;
import net.md_5.bungee.api.connection.ProxiedPlayer;
import net.md_5.bungee.api.connection.Server;
import net.md_5.bungee.api.event.ChatEvent;
import net.md_5.bungee.api.event.PlayerDisconnectEvent;
import net.md_5.bungee.api.event.ServerSwitchEvent;
import net.md_5.bungee.api.plugin.Command;
import net.md_5.bungee.api.plugin.Listener;
import net.md_5.bungee.api.plugin.Plugin;
import net.md_5.bungee.api.scheduler.ScheduledTask;
import net.md_5.bungee.config.Configuration;
import net.md_5.bungee.config.ConfigurationProvider;
import net.md_5.bungee.config.YamlConfiguration;
import net.md_5.bungee.event.EventHandler;
import net.md_5.bungee.event.EventPriority;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * MatrixChatBridge proxy edition (2.6.0) for BungeeCord / Waterfall.
 *
 * <p>Connects to the backend as its own server ({@code role: proxy}) and
 * reports the sub-servers in its config. It owns chat / join / quit for the
 * whole network, relays chat between sub-servers of the same group (the
 * original server shows the line as usual: chat is never cancelled), shows
 * Matrix / website messages to players, and answers the website's skin
 * requests through SkinsRestorer on the proxy. Per-server data (inventories,
 * PAPI, AuthMe, jcoin…) stays with the Paper plugin on each sub-server.
 */
public final class ProxyBridgePlugin extends Plugin implements BridgeHost, Listener {
    private static final LegacyComponentSerializer SECTION = LegacyComponentSerializer.builder()
            .character(LegacyComponentSerializer.SECTION_CHAR).hexColors()
            .useUnusualXRepeatedCharacterHexFormat().build();
    private static final int MAX_TEXT = 4000;

    private final AtomicBoolean startup = new AtomicBoolean(true);
    private final long startedNanos = System.nanoTime();
    /** Skin texture URL per player (SkinsRestorer), for the avatars of Matrix messages. */
    private final Map<UUID, String> skins = new ConcurrentHashMap<>();
    /** 2.6.2: can the proxy reach each sub-server (server list ping), and how fast. */
    private final Map<String, Reachability> reachability = new ConcurrentHashMap<>();
    private ScheduledTask pingTask;
    private volatile NetworkLayout layout;

    /** 2.12.0-beta.3: the sub-servers' last ping results (name → milliseconds, null when unreachable), for web.perf. */
    Map<String, Long> subServerPings() {
        Map<String, Long> result = new java.util.TreeMap<>();
        for (String name : getProxy().getServers().keySet()) {
            Reachability reach = reachability.get(name);
            result.put(name, reach != null && reach.ok() ? reach.millis() : null);
        }
        return result;
    }

    static boolean pingChanged(long before, long now) {
        long change = Math.abs(now - before);
        return change >= 50 && change * 4 >= Math.max(before, now);   // ≥ 50 ms and ≥ 25 %
    }

    private record Reachability(boolean ok, long millis, String error) {
    }
    private volatile ProxyConfig config;
    private volatile WebSocketBridge bridge;
    private volatile boolean statusDirty;
    private volatile boolean socialChat;
    private volatile boolean socialJoin;
    private ScheduledTask statusTask;
    private ProxyRequests requests;

    @Override
    public void onEnable() {
        requests = new ProxyRequests(this);
        getProxy().getPluginManager().registerListener(this, this);
        getProxy().getPluginManager().registerCommand(this, new AdminCommand());
        reload(getProxy().getConsole());
        statusTask = getProxy().getScheduler().schedule(this, this::statusTick, 2, 2, TimeUnit.SECONDS);
        layout = NetworkLayout.read(getProxy(), getLogger());
        pingTask = getProxy().getScheduler().schedule(this, this::pingServers, 1, 30, TimeUnit.SECONDS);
    }

    @Override
    public void onDisable() {
        if (statusTask != null) {
            statusTask.cancel();
        }
        if (pingTask != null) {
            pingTask.cancel();
        }
        WebSocketBridge current = bridge;
        bridge = null;
        if (current != null) {
            current.close(true);
        }
    }

    /** (Re)loads config.yml and reconnects. */
    private void reload(CommandSender sender) {
        ProxyConfig next;
        try {
            next = ProxyConfig.from(loadConfig());
        } catch (IOException | RuntimeException error) {
            message(sender, "&cMatrixChatBridge 代理版配置无效：" + error.getMessage());
            getLogger().warning("配置无效，未连接机器人后台: " + error.getMessage());
            return;
        }
        config = next;
        WebSocketBridge previous = bridge;
        if (previous != null) {
            previous.close();
        }
        WebSocketBridge replacement = new WebSocketBridge(this, next.connection(), new ProtocolCodec(),
                this::acceptMatrixMessage, this::acceptRelayMessage, this::acceptControlMessage,
                slow -> { });
        bridge = replacement;
        replacement.start();
        message(sender, "&aMatrixChatBridge 代理版已加载，正在连接 " + next.connection().url());
    }

    private Configuration loadConfig() throws IOException {
        File folder = getDataFolder();
        if (!folder.exists() && !folder.mkdirs()) {
            throw new IOException("无法创建 " + folder);
        }
        File file = new File(folder, "config.yml");
        if (!file.exists()) {
            try (InputStream in = getResourceAsStream("proxy-config.yml")) {
                Files.copy(in, file.toPath());
            }
        }
        return ConfigurationProvider.getProvider(YamlConfiguration.class).load(file);
    }

    ProxyConfig config() {
        return config;
    }

    // ---------------------------------------------------------------- BridgeHost

    @Override
    public void fillHello(JsonObject hello) {
        hello.addProperty("role", "proxy");
        hello.addProperty("pluginVersion", getDescription().getVersion());
        hello.addProperty("minecraftVersion", getProxy().getGameVersion());
        hello.addProperty("serverSoftware", getProxy().getName());
        hello.addProperty("platform", "bungeecord");
        hello.addProperty("serverVersion", getProxy().getVersion());
        hello.addProperty("settingsSource", "plugin");
        hello.addProperty("startup", startup.getAndSet(false));
        JsonObject status = new JsonObject();
        status.addProperty("pluginCount", getProxy().getPluginManager().getPlugins().size());
        hello.add("pluginStatus", status);
        JsonArray features = new JsonArray();
        features.add("bridge_policy");
        features.add("module_request");
        features.add("social");
        features.add("proxy");
        features.add("web_perf");   // 2.12.0-beta.3: the proxy's own 服务器性能历史 (players, sub-servers, ping)
        hello.add("features", features);
        hello.add("integrations", requests.integrations());
        hello.add("subServers", subServers());
        socialChat = false;
        socialJoin = false;
    }

    @Override
    public void fillStopping(JsonObject payload) {
        payload.addProperty("minecraftVersion", getProxy().getGameVersion());
        payload.addProperty("uptimeSeconds", TimeUnit.NANOSECONDS.toSeconds(System.nanoTime() - startedNanos));
        payload.addProperty("onlineCount", getProxy().getOnlineCount());
    }

    /** Every sub-server in the proxy's config with the players on it now. */
    JsonArray subServers() {
        JsonArray result = new JsonArray();
        List<ServerInfo> servers = new ArrayList<>(getProxy().getServers().values());
        servers.sort(Comparator.comparing(ServerInfo::getName, String.CASE_INSENSITIVE_ORDER));
        for (ServerInfo info : servers) {
            JsonObject entry = new JsonObject();
            entry.addProperty("name", info.getName());
            ProxyConfig current = config;
            entry.addProperty("displayName", current == null ? info.getName() : current.displayName(info.getName()));
            entry.addProperty("address", String.valueOf(info.getSocketAddress()));
            entry.addProperty("motd", ChatColor.stripColor(info.getMotd() == null ? "" : info.getMotd()));
            entry.addProperty("restricted", info.isRestricted());
            JsonArray players = new JsonArray();
            info.getPlayers().stream().map(ProxiedPlayer::getName).sorted(String.CASE_INSENSITIVE_ORDER)
                    .forEach(players::add);
            entry.add("players", players);
            NetworkLayout currentLayout = layout;
            if (currentLayout != null) {
                entry.addProperty("priority", currentLayout.priority(info.getName()));
                Boolean auth = currentLayout.authServer(info.getName());
                if (auth != null) {
                    entry.addProperty("authServer", auth);
                }
            }
            Reachability reach = reachability.get(info.getName());
            if (reach != null) {
                entry.addProperty("reachable", reach.ok());
                if (reach.ok()) {
                    entry.addProperty("pingMs", reach.millis());
                } else if (reach.error() != null) {
                    entry.addProperty("pingError", reach.error());
                }
            }
            result.add(entry);
        }
        return result;
    }

    /**
     * Pings every sub-server like a server list does (2.6.2). The backend
     * compares the result with whether the sub-server's own plugin is
     * connected: reachable without plugin = not installed; unreachable
     * without plugin = not running; unreachable with plugin = the proxy's
     * address for it or a firewall is wrong.
     */
    private void pingServers() {
        NetworkLayout read = NetworkLayout.read(getProxy(), getLogger());
        if (!read.equals(layout)) {
            layout = read;
            statusDirty = true;
        }
        for (ServerInfo info : getProxy().getServers().values()) {
            long started = System.nanoTime();
            String name = info.getName();
            try {
                info.ping((result, error) -> {
                    Reachability next = error == null
                            ? new Reachability(true, TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started), null)
                            : new Reachability(false, 0, error.getClass().getSimpleName()
                                    + (error.getMessage() == null ? "" : ": " + error.getMessage()));
                    Reachability previous = reachability.put(name, next);
                    // 2.12.0-beta.4: also when the ping changed a lot; before, the first ping (often slow while
                    // a sub-server starts) stayed in the backend's status until the sub-server went down
                    if (previous == null || previous.ok() != next.ok() || pingChanged(previous.millis(), next.millis())) {
                        statusDirty = true;
                    }
                });
            } catch (RuntimeException error) {
                reachability.put(name, new Reachability(false, 0, error.getClass().getSimpleName()));
                statusDirty = true;
            }
        }
        reachability.keySet().retainAll(getProxy().getServers().keySet());
    }

    private void statusTick() {
        WebSocketBridge current = bridge;
        if (statusDirty && current != null && current.isConnected()) {
            statusDirty = false;
            JsonObject payload = new JsonObject();
            payload.add("subServers", subServers());
            current.sendControl("proxy_status", payload);
        }
    }

    // ---------------------------------------------------------------- game → backend

    void publish(String type, JsonObject payload) {
        WebSocketBridge current = bridge;
        if (current != null) {
            current.publish(type, payload);
        }
    }

    boolean sendControl(String type, JsonObject payload) {
        WebSocketBridge current = bridge;
        return current != null && current.sendControl(type, payload) != null;
    }

    void sendModuleResponse(String requestId, JsonObject data, String error) {
        JsonObject payload = new JsonObject();
        payload.addProperty("requestId", requestId);
        payload.addProperty("ok", error == null);
        if (data != null) {
            payload.add("data", data);
        }
        if (error != null) {
            payload.addProperty("error", error);
        }
        sendControl("module_response", payload);
    }

    private JsonObject playerPayload(ProxiedPlayer player, String server) {
        JsonObject payload = new JsonObject();
        payload.addProperty("playerUuid", player.getUniqueId().toString());
        payload.addProperty("playerName", player.getName());
        payload.addProperty("playerDisplayName", ChatColor.stripColor(player.getDisplayName()));
        if (server != null) {
            payload.addProperty("server", server);
        }
        String skin = skins.get(player.getUniqueId());
        if (skin != null) {
            payload.addProperty("skinTexture", skin);
        }
        return payload;
    }

    private static String serverOf(ProxiedPlayer player) {
        Server server = player.getServer();
        return server == null ? null : server.getInfo().getName();
    }

    @EventHandler
    public void onSwitch(ServerSwitchEvent event) {
        statusDirty = true;
        if (event.getFrom() != null) {
            return;   // moving between sub-servers is not a join
        }
        ProxiedPlayer player = event.getPlayer();
        String server = serverOf(player);
        // SkinsRestorer's storage may be a file or a database: read it off the event thread.
        getProxy().getScheduler().runAsync(this, () -> {
            String skin = requests.storedSkin(player.getUniqueId());
            if (skin != null) {
                skins.put(player.getUniqueId(), skin);
            }
            ProxyConfig current = config;
            if (current != null && current.sendJoin()) {
                publish("player_join", playerPayload(player, server));
            }
            if (socialJoin) {
                sendControl("social_join", socialPayload(player, server));
            }
        });
    }

    @EventHandler
    public void onDisconnect(PlayerDisconnectEvent event) {
        statusDirty = true;
        ProxiedPlayer player = event.getPlayer();
        ProxyConfig current = config;
        if (current != null && current.sendQuit() && player.getServer() != null) {
            publish("player_quit", playerPayload(player, serverOf(player)));
        }
        skins.remove(player.getUniqueId());
    }

    /**
     * Chat is never cancelled: the sub-server shows it with its own format.
     * HIGHEST sees what other proxy plugins left (a chat filter that cancels
     * the line stops it here too).
     */
    @EventHandler(priority = EventPriority.HIGHEST)
    public void onChat(ChatEvent event) {
        if (event.isCancelled() || event.isCommand() || !(event.getSender() instanceof ProxiedPlayer player)) {
            return;
        }
        String server = serverOf(player);
        String text = event.getMessage();
        if (server == null || text.isBlank()) {
            return;
        }
        String cut = text.length() > MAX_TEXT ? text.substring(0, MAX_TEXT) : text;
        ProxyConfig current = config;
        if (current == null) {
            return;
        }
        // Bot commands such as #game go to the backend unchanged but are not relayed.
        boolean botCommand = cut.startsWith("#") || cut.startsWith("!");
        if (!botCommand) {
            relayBetweenServers(current, player, server, cut);
        }
        if (current.sendChat()) {
            JsonObject payload = playerPayload(player, server);
            JsonObject message = new JsonObject();
            message.addProperty("plain", cut);
            payload.add("message", message);
            publish("player_chat", payload);
        }
        if (socialChat && !botCommand) {
            JsonObject payload = socialPayload(player, server);
            payload.addProperty("text", cut);
            payload.addProperty("line", cut);   // like the Paper edition's default chat-format "{message}"; the website shows the name
            sendControl("social_chat", payload);
        }
    }

    private JsonObject socialPayload(ProxiedPlayer player, String server) {
        JsonObject payload = new JsonObject();
        payload.addProperty("player", player.getName());
        payload.addProperty("uuid", player.getUniqueId().toString());
        if (server != null) {
            payload.addProperty("server", server);
        }
        String skin = skins.get(player.getUniqueId());
        if (skin != null) {
            payload.addProperty("skinTexture", skin);
        }
        return payload;
    }

    /** Cross-server chat: one line for the players on the other sub-servers of the group. */
    private void relayBetweenServers(ProxyConfig current, ProxiedPlayer player, String server, String text) {
        Set<String> targets = current.relayTargets(server, getProxy().getServers().keySet());
        if (targets.isEmpty()) {
            return;
        }
        String format = current.crossFormat()
                .replace("{servername}", current.displayName(server))
                .replace("{server}", server)
                .replace("{playername}", player.getName())
                .replace("{prefix}", current.crossFormat().contains("{prefix}") ? requests.prefix(player) : "");
        BaseComponent[] line = toBungee(render(format, Component.text(text)));
        for (ProxiedPlayer other : getProxy().getPlayers()) {
            String on = serverOf(other);
            if (on != null && targets.contains(on.toLowerCase(Locale.ROOT))) {
                other.sendMessage(line);
            }
        }
    }

    // ---------------------------------------------------------------- backend → game

    /** {@code format} with & / § codes and {msg} replaced by {@code message}. */
    static Component render(String format, Component message) {
        int at = format.indexOf("{msg}");
        if (at < 0) {
            return RichText.fromLegacy(format).append(message);
        }
        return RichText.fromLegacy(format.substring(0, at)).append(message)
                .append(RichText.fromLegacy(format.substring(at + 5)));
    }

    static BaseComponent[] toBungee(Component component) {
        return TextComponent.fromLegacyText(SECTION.serialize(component));
    }

    static void message(CommandSender sender, String legacy) {
        sender.sendMessage(TextComponent.fromLegacyText(ChatColor.translateAlternateColorCodes('&', legacy)));
    }

    /** Sends a line to every player on a sub-server that receives inbound messages; returns how many. */
    int broadcast(Component line) {
        ProxyConfig current = config;
        BaseComponent[] components = toBungee(line);
        int count = 0;
        for (ProxiedPlayer player : getProxy().getPlayers()) {
            String on = serverOf(player);
            if (on != null && (current == null || current.receivesInbound(on))) {
                player.sendMessage(components);
                count++;
            }
        }
        getProxy().getConsole().sendMessage(components);
        return count;
    }

    private void acceptMatrixMessage(MatrixInboundMessage message) {
        ProxyConfig current = config;
        if (current == null) {
            return;
        }
        Component body;
        try {
            body = message.formattedBody() != null ? RichText.fromMatrixHtml(message.formattedBody())
                    : Component.text(message.body());
        } catch (RuntimeException error) {
            body = Component.text(message.body());
        }
        broadcast(render(current.matrixFormat().replace("{sender}", message.senderDisplayName()), body));
    }

    private void acceptRelayMessage(RelayInboundMessage message) {
        ProxyConfig current = config;
        if (current == null) {
            return;
        }
        String format = current.relayFormat()
                .replace("{servername}", message.sourceDisplayName())
                .replace("{server}", message.sourceServerId())
                .replace("{playername}", message.authorDisplayName());
        broadcast(render(format, Component.text(message.body())));
    }

    private void acceptControlMessage(BridgeMessage message) {
        switch (message.type()) {
            case "module_request" -> requests.handle(message.payload());
            case "query_list_request" -> answerOnlineQuery(message);
            case "bridge_policy", "binding_info" -> { }
            default -> getLogger().fine("代理版忽略控制消息: " + message.type());
        }
    }

    /** #list: players per sub-server (the backend does not ask the sub-servers behind the proxy). */
    private void answerOnlineQuery(BridgeMessage message) {
        JsonObject groups = new JsonObject();
        JsonArray names = new JsonArray();
        JsonArray details = new JsonArray();
        List<ServerInfo> servers = new ArrayList<>(getProxy().getServers().values());
        servers.sort(Comparator.comparing(ServerInfo::getName, String.CASE_INSENSITIVE_ORDER));
        for (ServerInfo info : servers) {
            JsonArray members = new JsonArray();
            info.getPlayers().stream().sorted(Comparator.comparing(ProxiedPlayer::getName, String.CASE_INSENSITIVE_ORDER))
                    .forEach(player -> {
                        members.add(player.getName());
                        names.add(player.getName());
                        JsonObject detail = new JsonObject();
                        detail.addProperty("name", player.getName());
                        detail.addProperty("pingMs", player.getPing());
                        detail.addProperty("server", info.getName());
                        details.add(detail);
                    });
            groups.add(info.getName(), members);
        }
        JsonObject payload = new JsonObject();
        payload.addProperty("onlineCount", names.size());
        payload.add("playerList", names);
        payload.add("playerDetails", details);
        payload.add("servers", groups);
        payload.addProperty("requestId", message.id());
        sendControl("query_list_response", payload);
    }

    void enableSocial(boolean chat, boolean join) {
        socialChat = chat;
        socialJoin = join;
    }

    void rememberSkin(UUID id, String url) {
        if (url == null) {
            skins.remove(id);
        } else {
            skins.put(id, url);
        }
    }

    // ---------------------------------------------------------------- /matrixproxy

    private final class AdminCommand extends Command {
        AdminCommand() {
            super("matrixproxy", "matrixbridge.admin", "mcbproxy");
        }

        @Override
        public void execute(CommandSender sender, String[] args) {
            if (args.length > 0 && args[0].equalsIgnoreCase("reload")) {
                reload(sender);
                return;
            }
            WebSocketBridge current = bridge;
            ProxyConfig settings = config;
            message(sender, "&bMatrixChatBridge 代理版 " + getDescription().getVersion());
            message(sender, "&7后台：" + (current != null && current.isConnected() ? "&a已连接" : "&c未连接")
                    + (settings != null ? " &7(" + settings.connection().url() + ", server-id "
                    + settings.connection().serverId() + ")" : ""));
            for (ServerInfo info : getProxy().getServers().values()) {
                message(sender, "&7- " + info.getName() + (settings != null ? " (" + settings.displayName(info.getName()) + ")" : "")
                        + "：" + info.getPlayers().size() + " 人");
            }
            if (settings != null) {
                message(sender, "&7跨服聊天：" + (settings.crossChat() ? "开" : "关"));
                settings.describeGroups().forEach(line -> message(sender, "&7  " + line));
            }
            message(sender, "&7/matrixproxy reload 重新加载配置并重连");
        }
    }
}
