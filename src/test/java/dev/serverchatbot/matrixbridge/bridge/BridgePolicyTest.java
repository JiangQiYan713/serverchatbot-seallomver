package dev.serverchatbot.matrixbridge.bridge;

import com.google.gson.JsonParser;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;

class BridgePolicyTest {
    @Test
    void readsBackendPolicy() {
        assertEquals(new BridgePolicy(false, true, null), BridgePolicy.from(JsonParser.parseString(
                "{\"unboundPlayers\":{\"sendChat\":false,\"receiveMessages\":true}}").getAsJsonObject()));
    }

    @Test
    void missingPolicyBridgesEverything() {
        assertEquals(BridgePolicy.ALLOW_ALL, BridgePolicy.from(JsonParser.parseString("{}").getAsJsonObject()));
    }

    @Test
    void proxiedSubServer() {
        BridgePolicy policy = BridgePolicy.from(JsonParser.parseString(
                "{\"proxied\":true,\"proxy\":\"群组服\"}").getAsJsonObject());
        assertEquals(true, policy.proxied());
        assertEquals("群组服", policy.proxy());
        assertEquals(false, BridgePolicy.from(JsonParser.parseString(
                "{\"proxied\":false,\"proxy\":\"x\"}").getAsJsonObject()).proxied());
    }

    @Test
    void serverChatBehindTheProxy() {
        BridgePolicy old = BridgePolicy.from(JsonParser.parseString(
                "{\"proxied\":true,\"proxy\":\"p\"}").getAsJsonObject());
        assertEquals(false, old.sendsOwnChat());
        BridgePolicy own = BridgePolicy.from(JsonParser.parseString(
                "{\"proxied\":true,\"proxy\":\"p\",\"serverChat\":true}").getAsJsonObject());
        assertEquals(true, own.sendsOwnChat());
        assertEquals(true, BridgePolicy.ALLOW_ALL.sendsOwnChat());
    }
}
