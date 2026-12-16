package dev.serverchatbot.matrixbridge.proxy;

import net.md_5.bungee.config.Configuration;
import net.md_5.bungee.config.ConfigurationProvider;
import net.md_5.bungee.config.YamlConfiguration;
import org.junit.jupiter.api.Test;

import java.io.InputStream;
import java.util.List;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ProxyConfigTest {
    private static final List<String> ALL = List.of("login", "lobby", "survival", "creative", "bedwars", "skywars");

    private static ProxyConfig config(String yaml) {
        Configuration root = ConfigurationProvider.getProvider(YamlConfiguration.class).load(
                "bridge:\n  token: secret\n" + yaml);
        return ProxyConfig.from(root);
    }

    @Test
    void defaultTemplateLoads() throws Exception {
        try (InputStream in = ProxyConfig.class.getResourceAsStream("/proxy-config.yml")) {
            Configuration root = ConfigurationProvider.getProvider(YamlConfiguration.class).load(in);
            root.set("bridge.token", "secret");
            ProxyConfig config = ProxyConfig.from(root);
            assertEquals("&7{servername}-{playername}:{msg}", config.crossFormat());
            assertEquals("proxy", config.connection().serverId());
            // no groups configured: every sub-server talks to every other one
            assertEquals(Set.of("login", "survival", "creative", "bedwars", "skywars"), config.relayTargets("lobby", ALL));
        }
    }

    @Test
    void groupsAndExclusions() {
        ProxyConfig config = config("""
                cross-server-chat:
                  groups:
                    survival: [survival, creative]
                    minigames: [bedwars, skywars, lobby]
                  default-group: true
                  exclude: [login]
                server-names:
                  survival: 生存服
                """);
        assertEquals(Set.of("creative"), config.relayTargets("survival", ALL));
        assertEquals(Set.of("skywars", "lobby"), config.relayTargets("BedWars", ALL));
        assertTrue(config.relayTargets("login", ALL).isEmpty());
        assertEquals("生存服", config.displayName("Survival"));
        assertEquals("lobby", config.displayName("lobby"));
    }

    @Test
    void withoutDefaultGroupUngroupedServersStayAlone() {
        ProxyConfig config = config("""
                cross-server-chat:
                  groups:
                    survival: [survival, creative]
                  default-group: false
                """);
        assertTrue(config.relayTargets("lobby", ALL).isEmpty());
        assertEquals(Set.of("survival"), config.relayTargets("creative", ALL));
    }

    @Test
    void placeholderTokenIsRefused() {
        Configuration root = ConfigurationProvider.getProvider(YamlConfiguration.class).load("bridge:\n  token: change-me\n");
        assertThrows(IllegalArgumentException.class, () -> ProxyConfig.from(root));
    }
}
