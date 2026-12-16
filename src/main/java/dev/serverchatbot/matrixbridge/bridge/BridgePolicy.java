package dev.serverchatbot.matrixbridge.bridge;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

/**
 * Bridging scope for players without a Matrix binding, decided by the
 * backend (config_MCserver.yml unbound_players) and sent after hello.
 * Backends older than 1.1 send nothing, so everything is bridged.
 */
public record BridgePolicy(boolean unboundSendChat, boolean unboundReceiveMessages, String proxy) {
    public static final BridgePolicy ALLOW_ALL = new BridgePolicy(true, true, null);

    /** 2.6.0: behind a connected BungeeCord proxy with the proxy edition, which reports chat / join / quit. */
    public boolean proxied() {
        return proxy != null;
    }

    public static BridgePolicy from(JsonObject payload) {
        String proxy = null;
        JsonElement proxied = payload.get("proxied");
        if (proxied != null && proxied.isJsonPrimitive() && proxied.getAsBoolean()) {
            JsonElement name = payload.get("proxy");
            proxy = name != null && name.isJsonPrimitive() ? name.getAsString() : "proxy";
        }
        JsonElement raw = payload.get("unboundPlayers");
        if (raw == null || !raw.isJsonObject()) {
            return new BridgePolicy(true, true, proxy);
        }
        JsonObject unbound = raw.getAsJsonObject();
        return new BridgePolicy(flag(unbound, "sendChat"), flag(unbound, "receiveMessages"), proxy);
    }

    private static boolean flag(JsonObject object, String key) {
        JsonElement value = object.get(key);
        return value == null || !value.isJsonPrimitive() || value.getAsBoolean();
    }
}
