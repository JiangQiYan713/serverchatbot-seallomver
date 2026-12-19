package dev.serverchatbot.matrixbridge.net;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.protocol.BridgeMessage;
import dev.serverchatbot.matrixbridge.protocol.ProtocolCodec;
import java.util.ArrayList;
import java.util.List;
import org.junit.jupiter.api.Test;

/** 2.12.0-beta.2: nothing over the bot's 64 KB message limit is sent (it would close the connection, 1009). */
class MessageSizeTest {
    private final ProtocolCodec codec = new ProtocolCodec();

    private static JsonObject reply(String text) {
        JsonObject data = new JsonObject();
        data.addProperty("rows", text);
        JsonObject payload = new JsonObject();
        payload.addProperty("requestId", "r1");
        payload.addProperty("ok", true);
        payload.add("data", data);
        return payload;
    }

    @Test
    void smallMessagesAreSentAsTheyAre() {
        List<String> warnings = new ArrayList<>();
        JsonObject payload = reply("x".repeat(1000));
        BridgeMessage message = WebSocketBridge.fitted(codec, "survival", "module_response", payload, warnings::add);
        assertSame(payload, message.payload());
        assertTrue(warnings.isEmpty());
    }

    @Test
    void aTooBigReplyBecomesAnErrorReply() {
        // 30 000 Chinese characters: 30 000 Java chars but 90 000 UTF-8 bytes
        BridgeMessage message = WebSocketBridge.fitted(codec, "survival", "module_response", reply("排".repeat(30_000)), w -> { });
        JsonObject payload = message.payload();
        assertEquals("r1", payload.get("requestId").getAsString());
        assertFalse(payload.get("ok").getAsBoolean());
        assertTrue(payload.get("error").getAsString().contains("64 KB"), payload.toString());
        assertFalse(payload.has("data"));
        assertTrue(WebSocketBridge.utf8Length(codec.encode(message)) < 1024);
    }

    @Test
    void anyOtherTooBigMessageIsDroppedWithAWarning() {
        List<String> warnings = new ArrayList<>();
        JsonObject payload = new JsonObject();
        payload.addProperty("text", "x".repeat(70_000));
        assertNull(WebSocketBridge.fitted(codec, "survival", "player_list", payload, warnings::add));
        assertEquals(1, warnings.size());
        assertTrue(warnings.get(0).contains("player_list"));
    }
}
