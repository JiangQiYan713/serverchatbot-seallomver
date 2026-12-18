package dev.serverchatbot.matrixbridge.config;

import org.bukkit.configuration.ConfigurationSection;
import org.bukkit.configuration.InvalidConfigurationException;
import org.bukkit.configuration.file.YamlConfiguration;

import java.io.File;
import java.io.IOException;
import java.io.Reader;
import java.nio.file.Files;
import java.nio.file.StandardCopyOption;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;

/**
 * Brings an old config.yml up to the version shipped in the jar, so updating
 * the jar does not mean configuring everything again.
 *
 * <p>When {@code config-version} in the file is older than the bundled one,
 * the file is copied to {@code config-backups/}, then rewritten from the new
 * default (with its comments) with every value the user had set carried
 * over, including keys the new default does not know about.
 */
public final class ConfigUpdater {
    public static final String VERSION_KEY = "config-version";
    /** Old key -> new key, for renamed options. */
    private static final Map<String, String> RENAMED = Map.of();
    private static final String HINT_KEY = "binding.unbound-chat-hint";
    private static final String HINT_ENABLED_KEY = "binding.unbound-chat-hint-enabled";

    public record Result(boolean updated, int fromVersion, int toVersion, File backup, List<String> added) {
    }

    private ConfigUpdater() {
    }

    /** @param defaults opens the bundled config.yml */
    public static Result update(File file, Supplier<Reader> defaults) throws IOException {
        YamlConfiguration bundled = load(defaults);
        int latest = bundled.getInt(VERSION_KEY, 1);
        if (!file.isFile()) {
            return new Result(false, latest, latest, null, List.of());
        }
        YamlConfiguration user = new YamlConfiguration();
        try {
            user.load(file);
        } catch (InvalidConfigurationException error) {
            // Leave a broken file alone; BridgeConfig reports the error.
            return new Result(false, 0, latest, null, List.of());
        }
        int current = user.getInt(VERSION_KEY, 1);
        if (current >= latest) {
            return new Result(false, current, latest, null, List.of());
        }

        File backupDir = new File(file.getParentFile(), "config-backups");
        Files.createDirectories(backupDir.toPath());
        String stamp = LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyyMMdd-HHmmss"));
        File backup = new File(backupDir, "config-v" + current + "-" + stamp + ".yml");
        Files.copy(file.toPath(), backup.toPath(), StandardCopyOption.REPLACE_EXISTING);

        YamlConfiguration merged = load(defaults);
        List<String> added = new ArrayList<>();
        for (String key : merged.getKeys(true)) {
            if (!merged.isConfigurationSection(key) && !user.contains(key, true) && !key.equals(VERSION_KEY)) {
                added.add(key);
            }
        }
        for (String key : user.getKeys(true)) {
            if (key.equals(VERSION_KEY)) {
                continue;
            }
            Object value = user.get(key);
            if (value instanceof ConfigurationSection section) {
                if (section.getKeys(false).isEmpty()) {
                    merged.createSection(RENAMED.getOrDefault(key, key));
                }
                continue;
            }
            merged.set(RENAMED.getOrDefault(key, key), value);
        }
        migrate(user, merged, current);
        merged.set(VERSION_KEY, latest);
        merged.save(file);
        return new Result(true, current, latest, backup, List.copyOf(added));
    }

    /** Values that depend on how the old file was set, not just copied over. */
    static void migrate(YamlConfiguration user, YamlConfiguration merged, int fromVersion) {
        // 6 (2.10.0): the unbound chat hint has its own switch instead of "empty = off". An old
        // file keeps its behaviour: a hint text (or the old default) means on, an empty text off;
        // an emptied text gets the default text back so turning the switch on shows something.
        if (fromVersion < 6 && !user.contains(HINT_ENABLED_KEY, true)) {
            String hint = user.getString(HINT_KEY, null);
            boolean on = hint == null || !hint.isBlank();
            merged.set(HINT_ENABLED_KEY, on);
            if (!on) {
                merged.set(HINT_KEY, BridgeConfig.DEFAULT_UNBOUND_HINT);
            }
        }
    }

    private static YamlConfiguration load(Supplier<Reader> source) throws IOException {
        YamlConfiguration config = new YamlConfiguration();
        try (Reader reader = source.get()) {
            config.load(reader);
        } catch (InvalidConfigurationException error) {
            throw new IOException("内置 config.yml 无效", error);
        }
        return config;
    }
}
