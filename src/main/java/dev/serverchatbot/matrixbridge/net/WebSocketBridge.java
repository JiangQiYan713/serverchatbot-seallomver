package dev.serverchatbot.matrixbridge.net;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.config.BridgeConfig;
import dev.serverchatbot.matrixbridge.protocol.BridgeMessage;
import dev.serverchatbot.matrixbridge.protocol.MatrixInboundMessage;
import dev.serverchatbot.matrixbridge.protocol.ProtocolCodec;
import dev.serverchatbot.matrixbridge.protocol.ProtocolException;
import dev.serverchatbot.matrixbridge.protocol.RelayInboundMessage;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;

import java.net.http.HttpClient;
import java.net.http.WebSocket;
import java.nio.ByteBuffer;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionStage;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import java.util.function.Consumer;

public final class WebSocketBridge implements AutoCloseable {
    private static final int MAX_PROTOCOL_MESSAGE_LENGTH = 65_536;
    private static final int MAX_SEEN_INBOUND_IDS = 2_048;

    private final MatrixBridgePlugin plugin;
    private final BridgeConfig config;
    private final ProtocolCodec codec;
    private final Consumer<MatrixInboundMessage> inboundConsumer;
    private final Consumer<RelayInboundMessage> relayConsumer;
    private final Consumer<BridgeMessage> controlConsumer;
    private final ScheduledExecutorService executor;
    private final HttpClient httpClient;
    private final AtomicReference<WebSocket> socket = new AtomicReference<>();
    private final AtomicBoolean connecting = new AtomicBoolean();
    private final AtomicBoolean reconnectScheduled = new AtomicBoolean();
    private final Object pendingLock = new Object();
    private final LinkedHashMap<String, String> pending = new LinkedHashMap<>();
    private final Object seenLock = new Object();
    private final LinkedHashMap<String, Boolean> seenInbound = new LinkedHashMap<>();

    private volatile boolean stopping;
    private volatile long reconnectDelaySeconds;
    // Watchdog: a router reboot drops the TCP connection silently, so neither
    // side gets a close frame. The backend pings every 20 s; when nothing at
    // all arrives for idle-timeout seconds the connection is treated as dead.
    private volatile long lastReceivedNanos = System.nanoTime();
    private volatile long lastPingNanos;
    private volatile int consecutiveFailures;
    private volatile boolean slowMode;
    private final Consumer<Boolean> slowModeListener;
    private CompletableFuture<Void> sendChain = CompletableFuture.completedFuture(null);

    public WebSocketBridge(
            MatrixBridgePlugin plugin,
            BridgeConfig config,
            ProtocolCodec codec,
            Consumer<MatrixInboundMessage> inboundConsumer,
            Consumer<RelayInboundMessage> relayConsumer,
            Consumer<BridgeMessage> controlConsumer,
            Consumer<Boolean> slowModeListener
    ) {
        this.plugin = plugin;
        this.config = config;
        this.codec = codec;
        this.inboundConsumer = inboundConsumer;
        this.relayConsumer = relayConsumer;
        this.controlConsumer = controlConsumer;
        this.slowModeListener = slowModeListener;
        this.reconnectDelaySeconds = config.reconnectInitial().toSeconds();
        this.executor = Executors.newSingleThreadScheduledExecutor(runnable -> {
            Thread thread = new Thread(runnable, "matrix-chat-bridge-io");
            thread.setDaemon(true);
            return thread;
        });
        this.httpClient = HttpClient.newBuilder()
                .connectTimeout(config.connectTimeout())
                .executor(executor)
                .build();
    }

    public void start() {
        if (!stopping) {
            executor.execute(this::connect);
            BridgeConfig.WatchdogSettings watchdog = config.watchdog();
            if (watchdog.enabled()) {
                executor.scheduleWithFixedDelay(this::watchdogTick, 5, 5, TimeUnit.SECONDS);
            }
        }
    }

    private void watchdogTick() {
        WebSocket current = socket.get();
        if (stopping || current == null) {
            return;
        }
        BridgeConfig.WatchdogSettings watchdog = config.watchdog();
        long now = System.nanoTime();
        long idleSeconds = TimeUnit.NANOSECONDS.toSeconds(now - lastReceivedNanos);
        if (idleSeconds >= watchdog.idleTimeout().toSeconds()) {
            plugin.getLogger().info("已 " + idleSeconds + " 秒未收到机器人后台的任何数据（可能是网络中断），正在静默重连。");
            // Start over with the fast retries; this was not a failed attempt.
            reconnectDelaySeconds = config.reconnectInitial().toSeconds();
            disconnected(current, null);
            return;
        }
        // Our own ping makes the backend answer even if its pings are off.
        if (TimeUnit.NANOSECONDS.toSeconds(now - lastReceivedNanos) >= watchdog.pingInterval().toSeconds()
                && TimeUnit.NANOSECONDS.toSeconds(now - lastPingNanos) >= watchdog.pingInterval().toSeconds()) {
            lastPingNanos = now;
            current.sendPing(ByteBuffer.allocate(0));
        }
    }

    private void markReceived() {
        lastReceivedNanos = System.nanoTime();
    }

    /** True after several failed reconnects, while retrying slowly. */
    public boolean isInSlowRetry() {
        return slowMode;
    }

    public int consecutiveFailures() {
        return consecutiveFailures;
    }

    public void publish(String type, JsonObject payload) {
        if (stopping) {
            return;
        }
        BridgeMessage message = codec.create(type, config.serverId(), payload);
        String json = codec.encode(message);
        synchronized (pendingLock) {
            if (pending.size() >= config.maxPendingEvents()) {
                String oldestId = pending.keySet().iterator().next();
                pending.remove(oldestId);
                plugin.getLogger().warning("待确认事件队列已满，已丢弃最旧事件 " + oldestId);
            }
            pending.put(message.id(), json);
        }
        transmitIfConnected(json);
    }

    /**
     * Sends a control-plane response that the current bot implementation does
     * not acknowledge. It is intentionally not added to the reliable event
     * queue, otherwise query and binding responses would remain pending forever.
     */
    public String sendControl(String type, JsonObject payload) {
        if (stopping) {
            return null;
        }
        WebSocket current = socket.get();
        if (current == null) {
            return null;
        }
        BridgeMessage message = codec.create(type, config.serverId(), payload);
        transmit(current, codec.encode(message));
        return message.id();
    }

    public boolean isConnected() {
        return socket.get() != null;
    }

    public int pendingCount() {
        synchronized (pendingLock) {
            return pending.size();
        }
    }

    public void reconnectNow() {
        if (stopping) {
            return;
        }
        reconnectDelaySeconds = config.reconnectInitial().toSeconds();
        WebSocket current = socket.getAndSet(null);
        if (current != null) {
            current.abort();
        }
        reconnectScheduled.set(false);
        consecutiveFailures = 0;
        executor.execute(this::connect);
    }

    private void connect() {
        if (stopping || socket.get() != null || !connecting.compareAndSet(false, true)) {
            return;
        }

        WebSocket.Builder builder = httpClient.newWebSocketBuilder()
                .connectTimeout(config.connectTimeout())
                .header("Authorization", "Bearer " + config.token())
                .header("X-Minecraft-Server-Id", config.serverId());

        builder.buildAsync(config.url(), new SocketListener())
                .whenComplete((ignored, error) -> {
                    connecting.set(false);
                    if (error != null && !stopping) {
                        consecutiveFailures++;
                        plugin.getLogger().warning("无法连接机器人后台（连续第 " + consecutiveFailures
                                + " 次）: " + rootMessage(error));
                        scheduleReconnect();
                    }
                });
    }

    private void connected(WebSocket webSocket) {
        if (stopping) {
            webSocket.abort();
            return;
        }
        WebSocket previous = socket.getAndSet(webSocket);
        if (previous != null && previous != webSocket) {
            previous.abort();
        }
        reconnectScheduled.set(false);
        reconnectDelaySeconds = config.reconnectInitial().toSeconds();
        markReceived();
        consecutiveFailures = 0;
        if (slowMode) {
            slowMode = false;
            slowModeListener.accept(false);
            plugin.getLogger().info("已恢复与机器人后台的连接 " + config.url());
        } else {
            plugin.getLogger().info("已连接机器人后台 " + config.url());
        }

        JsonObject hello = new JsonObject();
        hello.addProperty("pluginVersion", plugin.getDescription().getVersion());
        hello.addProperty("minecraftVersion", plugin.platform().minecraftVersion());
        hello.addProperty("serverSoftware", plugin.getServer().getName());
        hello.addProperty("platform", plugin.platform().name());
        hello.addProperty("serverName", config.serverName());
        hello.addProperty("relayGroup", config.relayGroup());
        hello.addProperty("gamePort", config.gamePort());
        hello.addProperty("serverVersion", plugin.getServer().getVersion());
        JsonObject rooms = new JsonObject();
        config.rooms().forEach(rooms::addProperty);
        hello.add("rooms", rooms);
        hello.addProperty("settingsSource",
                plugin.getConfig().getString(dev.serverchatbot.matrixbridge.config.SettingsOverlay.SOURCE_KEY, "plugin"));
        JsonObject status = new JsonObject();
        status.addProperty("placeholderApi", plugin.placeholderApiState());
        status.addProperty("pluginCount", plugin.getServer().getPluginManager().getPlugins().length);
        hello.add("pluginStatus", status);
        // True only for the first hello after the server (or plugin) started,
        // so the bot posts a startup report instead of "connection restored".
        hello.addProperty("startup", plugin.consumeStartupFlag());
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
        hello.add("features", features);
        plugin.social().reset();
        hello.add("integrations", dev.serverchatbot.matrixbridge.web.WebRequestHandler.integrations());
        transmit(webSocket, codec.encode(codec.create("hello", config.serverId(), hello)));

        List<String> toRetry;
        synchronized (pendingLock) {
            toRetry = new ArrayList<>(pending.values());
        }
        toRetry.forEach(json -> transmit(webSocket, json));
    }

    private void transmitIfConnected(String json) {
        WebSocket current = socket.get();
        if (current != null) {
            transmit(current, json);
        }
    }

    private void transmit(WebSocket expectedSocket, String json) {
        executor.execute(() -> sendChain = sendChain
                .handle((ignored, previousError) -> null)
                .thenCompose(ignored -> {
                    if (stopping || socket.get() != expectedSocket) {
                        return CompletableFuture.<Void>completedFuture(null);
                    }
                    return expectedSocket.sendText(json, true).thenApply(sent -> (Void) null);
                })
                .whenComplete((ignored, error) -> {
                    if (error != null) {
                        disconnected(expectedSocket, "发送失败: " + rootMessage(error));
                    }
                }));
    }

    private void receive(String json) {
        BridgeMessage message;
        try {
            message = codec.decode(json);
        } catch (ProtocolException | IllegalArgumentException exception) {
            plugin.getLogger().warning("忽略无效的后台消息: " + exception.getMessage());
            return;
        }

        if (!message.serverId().equals(config.serverId()) && !message.serverId().equals("*")) {
            plugin.getLogger().warning("忽略发往其他服务器的消息: " + message.serverId());
            return;
        }

        try {
            switch (message.type()) {
                case "ack" -> acknowledge(ProtocolCodec.requiredPayloadString(message.payload(), "ackFor"));
                case "ping" -> pong(message.id());
                case "matrix_message" -> receiveMatrixMessage(message);
                case "relay_message" -> receiveRelayMessage(message);
                case "query_list_request" -> controlConsumer.accept(message);
                case "bind_result", "unbind_result", "admin_bind_result", "binding_info",
                        "bridge_policy", "module_request" ->
                        controlConsumer.accept(message);
                default -> plugin.getLogger().warning("忽略未知后台消息类型: " + message.type());
            }
        } catch (ProtocolException exception) {
            plugin.getLogger().warning("忽略字段不完整的后台消息: " + exception.getMessage());
        }
    }

    private void acknowledge(String acknowledgedId) {
        synchronized (pendingLock) {
            pending.remove(acknowledgedId);
        }
    }

    private void pong(String pingId) {
        JsonObject payload = new JsonObject();
        payload.addProperty("replyTo", pingId);
        transmitIfConnected(codec.encode(codec.create("pong", config.serverId(), payload)));
    }

    private void receiveMatrixMessage(BridgeMessage message) throws ProtocolException {
        JsonObject payload = message.payload();
        String roomId = ProtocolCodec.requiredPayloadString(payload, "roomId");
        String eventId = ProtocolCodec.requiredPayloadString(payload, "eventId");
        String sender = ProtocolCodec.requiredPayloadString(payload, "sender");
        String body = ProtocolCodec.requiredPayloadString(payload, "body");
        String displayName = optionalString(payload, "senderDisplayName", sender);
        String formattedBody = optionalString(payload, "formattedBody", null);

        if (rememberInbound(message.id())) {
            inboundConsumer.accept(new MatrixInboundMessage(
                    message.id(), roomId, eventId, sender, displayName, body, formattedBody
            ));
        }
        sendAck(message.id());
    }

    private void receiveRelayMessage(BridgeMessage message) throws ProtocolException {
        JsonObject payload = message.payload();
        JsonObject source = ProtocolCodec.requiredPayloadObject(payload, "source");
        JsonObject author = ProtocolCodec.requiredPayloadObject(payload, "author");
        String sourceKind = ProtocolCodec.requiredPayloadString(source, "kind");
        String sourceServerId = ProtocolCodec.requiredPayloadString(source, "serverId");
        String sourceDisplayName = ProtocolCodec.requiredPayloadString(source, "displayName");
        String authorId = ProtocolCodec.requiredPayloadString(author, "id");
        String authorDisplayName = ProtocolCodec.requiredPayloadString(author, "displayName");
        String body = ProtocolCodec.requiredPayloadString(payload, "body");
        String route = ProtocolCodec.requiredPayloadString(payload, "route");
        int hop = ProtocolCodec.requiredPayloadInt(payload, "hop");

        if (!sourceKind.equals("minecraft") || sourceServerId.equals(config.serverId())
                || !route.equals(config.relayGroup()) || hop != 1) {
            plugin.getLogger().warning("忽略路由、来源或跳数无效的 relay_message " + message.id());
            sendAck(message.id());
            return;
        }
        if (rememberInbound(message.id())) {
            relayConsumer.accept(new RelayInboundMessage(
                    message.id(),
                    sourceServerId,
                    sourceDisplayName,
                    authorId,
                    authorDisplayName,
                    body,
                    route
            ));
        }
        sendAck(message.id());
    }

    private boolean rememberInbound(String id) {
        synchronized (seenLock) {
            if (seenInbound.containsKey(id)) {
                return false;
            }
            if (seenInbound.size() >= MAX_SEEN_INBOUND_IDS) {
                String oldest = seenInbound.keySet().iterator().next();
                seenInbound.remove(oldest);
            }
            seenInbound.put(id, Boolean.TRUE);
            return true;
        }
    }

    private void sendAck(String acknowledgedId) {
        JsonObject payload = new JsonObject();
        payload.addProperty("ackFor", acknowledgedId);
        transmitIfConnected(codec.encode(codec.create("ack", config.serverId(), payload)));
    }

    /** {@code reason} null: a silent reconnect started by the watchdog. */
    private void disconnected(WebSocket webSocket, String reason) {
        if (socket.compareAndSet(webSocket, null) && !stopping) {
            webSocket.abort();
            if (reason != null) {
                plugin.getLogger().warning("与机器人后台断开: " + reason);
            }
            scheduleReconnect();
        }
    }

    private void scheduleReconnect() {
        if (stopping || !reconnectScheduled.compareAndSet(false, true)) {
            return;
        }
        long delay = reconnectDelaySeconds;
        reconnectDelaySeconds = Math.min(
                Math.max(delay * 2, config.reconnectInitial().toSeconds()),
                config.reconnectMax().toSeconds()
        );
        BridgeConfig.WatchdogSettings watchdog = config.watchdog();
        if (watchdog.enabled() && consecutiveFailures >= watchdog.fastRetryAttempts()) {
            delay = watchdog.slowRetry().toSeconds();
            if (!slowMode) {
                slowMode = true;
                slowModeListener.accept(true);
            }
            plugin.getLogger().warning("已连续 " + consecutiveFailures + " 次无法连接机器人后台，"
                    + watchdog.slowRetry().toMinutes() + " 分钟后再试；可用 /matrixbridge reconnect 立即重试。");
        }
        executor.schedule(() -> {
            reconnectScheduled.set(false);
            connect();
        }, delay, TimeUnit.SECONDS);
    }

    private static String optionalString(JsonObject object, String name, String fallback) {
        JsonElement element = object.get(name);
        if (element == null || !element.isJsonPrimitive() || !element.getAsJsonPrimitive().isString()) {
            return fallback;
        }
        String value = element.getAsString();
        return value.isBlank() ? fallback : value;
    }

    private static String rootMessage(Throwable throwable) {
        Throwable current = throwable;
        while (current.getCause() != null) {
            current = current.getCause();
        }
        String message = current.getMessage();
        return message == null || message.isBlank() ? current.getClass().getSimpleName() : message;
    }

    @Override
    public void close() {
        close(false);
    }

    public void close(boolean serverStopping) {
        stopping = true;
        WebSocket current = socket.getAndSet(null);
        if (current != null) {
            try {
                CompletableFuture<WebSocket> closing;
                if (serverStopping) {
                    JsonObject payload = new JsonObject();
                    payload.addProperty("reason", "server_stopping");
                    payload.addProperty("minecraftVersion", plugin.platform().minecraftVersion());
                    payload.addProperty("uptimeSeconds", plugin.uptimeSeconds());
                    payload.addProperty("onlineCount", plugin.getServer().getOnlinePlayers().size());
                    String json = codec.encode(codec.create(
                            "server_stopping", config.serverId(), payload));
                    closing = current.sendText(json, true)
                            .thenCompose(ignored -> current.sendClose(
                                    WebSocket.NORMAL_CLOSURE, "server stopping"));
                } else {
                    closing = current.sendClose(
                            WebSocket.NORMAL_CLOSURE, "plugin disabled");
                }
                closing.get(1500, TimeUnit.MILLISECONDS);
            } catch (Exception error) {
                current.abort();
                plugin.getLogger().warning(
                        "关闭机器人连接时未能完成通知: " + rootMessage(error));
            }
        }
        executor.shutdownNow();
    }

    private final class SocketListener implements WebSocket.Listener {
        private final StringBuilder textBuffer = new StringBuilder();

        @Override
        public CompletionStage<?> onPong(WebSocket webSocket, ByteBuffer message) {
            markReceived();
            webSocket.request(1);
            return null;
        }

        @Override
        public CompletionStage<?> onBinary(WebSocket webSocket, ByteBuffer data, boolean last) {
            markReceived();
            webSocket.request(1);
            return null;
        }

        @Override
        public void onOpen(WebSocket webSocket) {
            connected(webSocket);
            webSocket.request(1);
        }

        @Override
        public CompletionStage<?> onText(WebSocket webSocket, CharSequence data, boolean last) {
            markReceived();
            if (textBuffer.length() + data.length() > MAX_PROTOCOL_MESSAGE_LENGTH) {
                disconnected(webSocket, "收到的消息超过 64 KiB 限制");
                return CompletableFuture.completedFuture(null);
            }
            textBuffer.append(data);
            if (last) {
                String complete = textBuffer.toString();
                textBuffer.setLength(0);
                executor.execute(() -> receive(complete));
            }
            webSocket.request(1);
            return CompletableFuture.completedFuture(null);
        }

        @Override
        public CompletionStage<?> onPing(WebSocket webSocket, ByteBuffer message) {
            markReceived();
            webSocket.request(1);
            return webSocket.sendPong(message);
        }

        @Override
        public CompletionStage<?> onClose(WebSocket webSocket, int statusCode, String reason) {
            if (statusCode == 4001 || statusCode == 4003) {
                // Rejected token / server id: retrying fast will not help.
                consecutiveFailures++;
            }
            disconnected(webSocket, "关闭码 " + statusCode + (reason.isBlank() ? "" : " (" + reason + ")"));
            return CompletableFuture.completedFuture(null);
        }

        @Override
        public void onError(WebSocket webSocket, Throwable error) {
            disconnected(webSocket, rootMessage(error));
        }
    }
}
