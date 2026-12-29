package dev.serverchatbot.matrixbridge.web.player;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class LuckPermsOpTest {
    @Test
    void readsAutoOpFromLuckPermsConfig(@TempDir Path folder) throws IOException {
        Path config = folder.resolve("config.yml");
        Files.writeString(config, "server: survival\n# If the plugin should set a player's op status\nauto-op: true\nenable-ops: true\n");
        assertTrue(LuckPermsOp.autoOpIn(folder.toFile()));
        Files.writeString(config, "server: survival\nauto-op: false\n");
        assertFalse(LuckPermsOp.autoOpIn(folder.toFile()));
        Files.writeString(config, "server: survival\n");           // LuckPerms' default is false
        assertFalse(LuckPermsOp.autoOpIn(folder.toFile()));
    }

    @Test
    void otherConfigFormatsLeaveItToTheNode(@TempDir Path folder) throws IOException {
        Files.writeString(folder.resolve("config.conf"), "auto-op = false\n");
        assertTrue(LuckPermsOp.autoOpIn(folder.toFile()));
    }

    @Test
    void invalidNamesAreNeverLookedUp() {
        assertFalse(LuckPermsOp.isAutoOp("", null));
        assertFalse(LuckPermsOp.isAutoOp("not a name", null));
        assertFalse(LuckPermsOp.isAutoOp(null, null));
    }
}
