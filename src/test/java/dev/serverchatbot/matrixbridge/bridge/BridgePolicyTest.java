package dev.serverchatbot.matrixbridge.bridge;

import com.google.gson.JsonParser;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;

class BridgePolicyTest {
    @Test
    void readsBackendPolicy() {
        assertEquals(new BridgePolicy(false, true), BridgePolicy.from(JsonParser.parseString(
                "{\"unboundPlayers\":{\"sendChat\":false,\"receiveMessages\":true}}").getAsJsonObject()));
    }

    @Test
    void missingPolicyBridgesEverything() {
        assertEquals(BridgePolicy.ALLOW_ALL, BridgePolicy.from(JsonParser.parseString("{}").getAsJsonObject()));
    }
}
