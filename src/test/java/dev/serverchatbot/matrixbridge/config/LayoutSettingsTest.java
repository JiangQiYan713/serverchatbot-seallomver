package dev.serverchatbot.matrixbridge.config;

import org.bukkit.configuration.InvalidConfigurationException;
import org.bukkit.configuration.file.YamlConfiguration;
import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class LayoutSettingsTest {
    private static final String BASE = """
            bridge:
              server-id: survival
              token: abc
            inbound:
              format: "<message>"
            """;

    private static BridgeConfig load(String extra) throws InvalidConfigurationException {
        YamlConfiguration yaml = new YamlConfiguration();
        yaml.loadFromString(BASE + extra);
        return BridgeConfig.from(yaml);
    }

    @Test
    void oldConfigKeepsItsPlaceholderTemplates() throws Exception {
        BridgeConfig config = load("""
                placeholderapi:
                  chat-format: "[%luckperms_prefix%] {message}"
                  death-format: "{message}（%player_world%）"
                """);
        assertTrue(config.layout().enabled());
        assertEquals("{avatar}[{server}]<{player}> [%luckperms_prefix%] {message}",
                config.layout().template("chat"));
        assertEquals("{avatar}[{server}]{message}（%player_world%）", config.layout().template("death"));
        assertEquals("{avatar}[{server}]{player}上线了", config.layout().template("join"));
    }

    @Test
    void explicitTemplatesWin() throws Exception {
        BridgeConfig config = load("""
                message-format:
                  enabled: false
                  chat: "**{player}**: {message}"
                  quit: ""
                """);
        assertEquals(false, config.layout().enabled());
        assertEquals("**{player}**: {message}", config.layout().template("chat"));
        assertEquals("", config.layout().template("quit"));
    }
}
