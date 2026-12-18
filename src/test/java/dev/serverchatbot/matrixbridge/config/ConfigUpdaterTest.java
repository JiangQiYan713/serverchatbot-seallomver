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

    @Test
    void unboundHintSwitchFollowsTheOldText(@TempDir Path directory) throws Exception {
        File withText = directory.resolve("a.yml").toFile();
        Files.writeString(withText.toPath(), "config-version: 5\nbinding:\n  unbound-chat-hint: \"去绑定\"\n");
        update(withText);
        YamlConfiguration a = YamlConfiguration.loadConfiguration(withText);
        assertTrue(a.getBoolean("binding.unbound-chat-hint-enabled"));
        assertEquals("去绑定", a.getString("binding.unbound-chat-hint"));
        assertTrue(BridgeConfig.from(a).binding().unboundChatHintEnabled());

        File emptied = directory.resolve("b.yml").toFile();
        Files.writeString(emptied.toPath(), "config-version: 5\nbinding:\n  unbound-chat-hint: \"\"\n");
        update(emptied);
        YamlConfiguration b = YamlConfiguration.loadConfiguration(emptied);
        assertFalse(b.getBoolean("binding.unbound-chat-hint-enabled", true));
        assertEquals(BridgeConfig.DEFAULT_UNBOUND_HINT, b.getString("binding.unbound-chat-hint"));

        File untouched = directory.resolve("c.yml").toFile();
        Files.writeString(untouched.toPath(), "config-version: 4\nbridge:\n  token: x\n");
        update(untouched);
        assertTrue(YamlConfiguration.loadConfiguration(untouched).getBoolean("binding.unbound-chat-hint-enabled"));

        YamlConfiguration fresh = new YamlConfiguration();
        fresh.load(new InputStreamReader(Objects.requireNonNull(getClass().getResourceAsStream("/config.yml")),
                StandardCharsets.UTF_8));
        assertFalse(fresh.getBoolean("binding.unbound-chat-hint-enabled", true), "new installs: off");
    }

    private void update(File file) throws Exception {
        assertTrue(ConfigUpdater.update(file, () -> new InputStreamReader(
                Objects.requireNonNull(getClass().getResourceAsStream("/config.yml")), StandardCharsets.UTF_8))
                .updated());
    }
}
