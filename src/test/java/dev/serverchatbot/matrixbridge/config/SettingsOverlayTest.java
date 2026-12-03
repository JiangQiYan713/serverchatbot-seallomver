package dev.serverchatbot.matrixbridge.config;

import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import org.bukkit.configuration.file.YamlConfiguration;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class SettingsOverlayTest {
    private static YamlConfiguration file() throws Exception {
        YamlConfiguration config = new YamlConfiguration();
        config.loadFromString("""
                bridge:
                  token: secret
                  settings-source: backend
                events:
                  player-join: true
                  advancement: true
                message-format:
                  chat: "file chat"
                  join: "file join"
                binding:
                  unbound-chat-hint: "file hint"
                """);
        return config;
    }

    @Test
    void onlyBridgingLeavesAreOverridden() throws Exception {
        YamlConfiguration config = file();
        JsonObject settings = JsonParser.parseString("""
                {"events": {"advancement": false},
                 "message-format": {"chat": "backend chat"},
                 "bridge": {"token": "stolen"},
                 "website": {"enabled": false},
                 "binding": {"unbound-chat-hint": "backend hint", "other": "x"},
                 "rooms": {"death": "!deaths:example.org"}}
                """).getAsJsonObject();
        assertEquals(4, SettingsOverlay.apply(config, settings));
        assertFalse(config.getBoolean("events.advancement"));
        assertTrue(config.getBoolean("events.player-join"));
        assertEquals("backend chat", config.getString("message-format.chat"));
        assertEquals("file join", config.getString("message-format.join"));
        assertEquals("secret", config.getString("bridge.token"));
        assertEquals("backend hint", config.getString("binding.unbound-chat-hint"));
        assertEquals("!deaths:example.org", config.getString("rooms.death"));
        assertTrue(SettingsOverlay.followsBackend(config));
    }

    @Test
    void sourceDefaultsToThePlugin() {
        assertFalse(SettingsOverlay.followsBackend(new YamlConfiguration()));
    }
}
