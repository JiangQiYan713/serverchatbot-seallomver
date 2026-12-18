package dev.serverchatbot.matrixbridge.bridge;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

/**
 * Bridging scope for players without a Matrix binding, decided by the
 * backend (config_MCserver.yml unbound_players) and sent after hello.
 * Backends older than 1.1 send nothing, so everything is bridged.
 */
public record BridgePolicy(boolean unboundSendChat, boolean unboundReceiveMessages, String proxy, boolean serverChat) {
    public static final BridgePolicy ALLOW_ALL = new BridgePolicy(true, true, null, false);

    public BridgePolicy(boolean unboundSendChat, boolean unboundReceiveMessages, String proxy) {
        this(unboundSendChat, unboundReceiveMessages, proxy, false);
    }

    /** 2.6.0: behind a connected BungeeCord proxy with the proxy edition, which reports chat / join / quit. */
    public boolean proxied() {
        return proxy != null;
    }

    /**
     * 2.10.0: whether this server still sends its own chat to the backend (with its message-format
     * layout). Behind the proxy only when the backend says so ({@code serverChat}); older backends
     * leave chat to the proxy.
     */
    public boolean sendsOwnChat() {
        return proxy == null || serverChat;
    }

    public static BridgePolicy from(JsonObject payload) {
        String proxy = null;
        JsonElement proxied = payload.get("proxied");
        if (proxied != null && proxied.isJsonPrimitive() && proxied.getAsBoolean()) {
            JsonElement name = payload.get("proxy");
            proxy = name != null && name.isJsonPrimitive() ? name.getAsString() : "proxy";
        }
        JsonElement own = payload.get("serverChat");
        boolean serverChat = own != null && own.isJsonPrimitive() && own.getAsBoolean();
        JsonElement raw = payload.get("unboundPlayers");
        if (raw == null || !raw.isJsonObject()) {
            return new BridgePolicy(true, true, proxy, serverChat);
        }
        JsonObject unbound = raw.getAsJsonObject();
        return new BridgePolicy(flag(unbound, "sendChat"), flag(unbound, "receiveMessages"), proxy, serverChat);
    }

    private static boolean flag(JsonObject object, String key) {
        JsonElement value = object.get(key);
        return value == null || !value.isJsonPrimitive() || value.getAsBoolean();
    }
}
