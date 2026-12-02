package dev.serverchatbot.matrixbridge.config;

import org.bukkit.configuration.file.YamlConfiguration;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.File;
import java.io.InputStreamReader;
import java.io.StringReader;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Objects;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ConfigUpdaterTest {
    @Test
    void oldConfigIsBackedUpAndMergedIntoTheNewLayout(@TempDir Path directory) throws Exception {
        File file = directory.resolve("config.yml").toFile();
        Files.writeString(file.toPath(), """
                bridge:
                  server-id: "creative"
                  token: "abc"
                  relay-group: "lobby"
                message-format:
                  chat: |-
                    {avatar}line one
                    line two
                placeholderapi:
                  extra:
                    rank: "%luckperms_prefix%"
                custom-thing: 5
                """);
        ConfigUpdater.Result result = ConfigUpdater.update(file, () -> new InputStreamReader(
                Objects.requireNonNull(getClass().getResourceAsStream("/config.yml")), StandardCharsets.UTF_8));
        assertTrue(result.updated());
        assertEquals(1, result.fromVersion());
        assertTrue(result.backup().isFile());
        assertTrue(result.added().contains("bridge.watchdog.idle-timeout-seconds"));

        YamlConfiguration merged = YamlConfiguration.loadConfiguration(file);
        assertEquals(result.toVersion(), merged.getInt("config-version"));
        assertEquals("creative", merged.getString("bridge.server-id"));
        assertEquals("lobby", merged.getString("bridge.relay-group"));
        assertEquals("{avatar}line one\nline two", merged.getString("message-format.chat"));
        assertEquals("%luckperms_prefix%", merged.getString("placeholderapi.extra.rank"));
        assertEquals(5, merged.getInt("custom-thing"));
        assertEquals(60, merged.getInt("bridge.watchdog.idle-timeout-seconds"));
        assertTrue(Files.readString(file.toPath()).contains("连接看门狗"), "new comments are kept");
        // The result still parses as a valid bridge configuration.
        BridgeConfig.from(merged);

        assertFalse(ConfigUpdater.update(file, () -> new InputStreamReader(
                Objects.requireNonNull(getClass().getResourceAsStream("/config.yml")),
                StandardCharsets.UTF_8)).updated());
    }

    @Test
    void currentOrBrokenFilesAreLeftAlone(@TempDir Path directory) throws Exception {
        File file = directory.resolve("config.yml").toFile();
        Files.writeString(file.toPath(), "bridge: [broken");
        assertFalse(ConfigUpdater.update(file, () -> new StringReader("config-version: 9\n")).updated());
        assertEquals("bridge: [broken", Files.readString(file.toPath()));
    }
}
