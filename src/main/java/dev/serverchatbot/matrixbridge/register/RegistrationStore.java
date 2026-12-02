package dev.serverchatbot.matrixbridge.register;

import org.bukkit.configuration.ConfigurationSection;
import org.bukkit.configuration.file.YamlConfiguration;

import java.io.File;
import java.io.IOException;
import java.time.Duration;
import java.time.Instant;
import java.util.Optional;
import java.util.UUID;

/**
 * /matrixreg requests, kept in registrations.yml (one entry per request,
 * never deleted) so the weekly limit survives restarts.
 */
public final class RegistrationStore {
    private final File file;
    private final YamlConfiguration data;

    public RegistrationStore(File file) {
        this.file = file;
        this.data = YamlConfiguration.loadConfiguration(file);
    }

    /** When this player last asked, if ever. */
    public synchronized Optional<Instant> lastRequest(UUID player) {
        ConfigurationSection section = data.getConfigurationSection("players." + player);
        if (section == null) {
            return Optional.empty();
        }
        Instant latest = null;
        for (String key : section.getKeys(false)) {
            String time = section.getString(key + ".time");
            try {
                Instant instant = Instant.parse(time);
                if (latest == null || instant.isAfter(latest)) {
                    latest = instant;
                }
            } catch (RuntimeException ignored) {
                // a hand-edited entry; skip it
            }
        }
        return Optional.ofNullable(latest);
    }

    /** Remaining wait, or zero when the player may ask again. */
    public Duration remaining(UUID player, int cooldownDays, Instant now) {
        return lastRequest(player)
                .map(last -> Duration.between(now, last.plus(Duration.ofDays(cooldownDays))))
                .filter(wait -> !wait.isNegative() && !wait.isZero())
                .orElse(Duration.ZERO);
    }

    public synchronized void record(UUID player, String name, Instant now, String status) throws IOException {
        String base = "players." + player;
        ConfigurationSection section = data.getConfigurationSection(base);
        int next = section == null ? 1 : section.getKeys(false).size() + 1;
        String entry = base + "." + next;
        data.set(entry + ".name", name);
        data.set(entry + ".time", now.toString());
        data.set(entry + ".status", status);
        data.save(file);
    }
}
