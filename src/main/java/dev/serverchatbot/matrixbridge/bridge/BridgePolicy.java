package dev.serverchatbot.matrixbridge.bridge;

import com.google.gson.JsonElement;
import com.google.gson.JsonObject;

/**
 * Bridging scope for players without a Matrix binding, decided by the
 * backend (config_MCserver.yml unbound_players) and sent after hello.
 * Backends older than 1.1 send nothing, so everything is bridged.
 */
public record BridgePolicy(boolean unboundSendChat, boolean unboundReceiveMessages) {
    public static final BridgePolicy ALLOW_ALL = new BridgePolicy(true, true);

    public static BridgePolicy from(JsonObject payload) {
        JsonElement raw = payload.get("unboundPlayers");
        if (raw == null || !raw.isJsonObject()) {
            return ALLOW_ALL;
        }
        JsonObject unbound = raw.getAsJsonObject();
        return new BridgePolicy(flag(unbound, "sendChat"), flag(unbound, "receiveMessages"));
    }

    private static boolean flag(JsonObject object, String key) {
        JsonElement value = object.get(key);
        return value == null || !value.isJsonPrimitive() || value.getAsBoolean();
    }
}
