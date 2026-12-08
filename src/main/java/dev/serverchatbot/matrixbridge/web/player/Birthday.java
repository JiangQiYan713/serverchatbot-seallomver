package dev.serverchatbot.matrixbridge.web.player;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.web.Players;
import org.bukkit.Bukkit;
import org.bukkit.ChatColor;
import org.bukkit.Location;
import org.bukkit.Particle;
import org.bukkit.entity.Player;
import org.bukkit.plugin.Plugin;

/**
 * web.birthday: greets a player on their birthday (title, chat message,
 * particles and a sound, all harmless) and may tell everyone online.
 * Then runs the birthday gift: {@code commands} [{delay (seconds), command}] as the
 * console, in order. Server thread. Answers {online, commands} so the backend
 * knows the greeting arrived.
 */
public final class Birthday {
    private static final String[] PARTICLES = {"TOTEM_OF_UNDYING", "TOTEM", "FIREWORK", "FIREWORKS_SPARK", "HAPPY_VILLAGER", "VILLAGER_HAPPY"};

    private Birthday() {
    }

    public static JsonObject greet(Plugin plugin, JsonObject data) {
        String name = Players.string(data, "player");
        Player player = name.isBlank() ? null : Bukkit.getPlayerExact(name);
        JsonObject result = new JsonObject();
        result.addProperty("online", player != null);
        if (player == null) {
            return result;
        }
        String title = colour(Players.string(data, "title"));
        String subtitle = colour(Players.string(data, "subtitle"));
        String message = colour(Players.string(data, "message"));
        String announce = colour(Players.string(data, "announce"));
        if (!title.isEmpty() || !subtitle.isEmpty()) {
            player.sendTitle(title, subtitle, 10, 80, 20);
        }
        if (!message.isEmpty()) {
            player.sendMessage(message);
        }
        if (!announce.isEmpty()) {
            for (Player other : Bukkit.getOnlinePlayers()) {
                other.sendMessage(announce);
            }
        }
        if (!title.isEmpty() || !message.isEmpty()) {
            celebrate(plugin, player);
        }
        result.addProperty("commands", runCommands(plugin, data.get("commands")));
        return result;
    }

    /** Schedules the gift's commands; returns how many. */
    private static int runCommands(Plugin plugin, JsonElement raw) {
        if (raw == null || !raw.isJsonArray()) {
            return 0;
        }
        JsonArray commands = raw.getAsJsonArray();
        int count = 0;
        for (JsonElement element : commands) {
            if (!element.isJsonObject() || count >= 50) {
                continue;
            }
            JsonObject item = element.getAsJsonObject();
            String command = Players.string(item, "command").trim();
            if (command.startsWith("/")) {
                command = command.substring(1);
            }
            if (command.isEmpty()) {
                continue;
            }
            double delay = item.has("delay") && item.get("delay").isJsonPrimitive() ? item.get("delay").getAsDouble() : 0;
            long ticks = Math.max(0L, Math.min(600L * 20L, Math.round(delay * 20)));
            String line = command;
            Runnable run = () -> {
                try {
                    if (!Bukkit.dispatchCommand(Bukkit.getConsoleSender(), line)) {
                        plugin.getLogger().warning("生日礼物命令没有执行成功：" + line);
                    }
                } catch (RuntimeException error) {
                    plugin.getLogger().warning("生日礼物命令出错：" + line + "（" + error + "）");
                }
            };
            if (ticks == 0) {
                run.run();
            } else {
                Bukkit.getScheduler().runTaskLater(plugin, run, ticks);
            }
            count++;
        }
        return count;
    }

    private static String colour(String text) {
        return ChatColor.translateAlternateColorCodes('&', text == null ? "" : text);
    }

    /** A few bursts of particles around the player and a sound; no fireworks (they hurt). */
    private static void celebrate(Plugin plugin, Player player) {
        Particle particle = particle();
        try {
            player.playSound(player.getLocation(), "minecraft:ui.toast.challenge_complete", 1f, 1f);
        } catch (RuntimeException ignored) {
            // an old server without this sound
        }
        if (particle == null) {
            return;
        }
        for (int burst = 0; burst < 5; burst++) {
            Bukkit.getScheduler().runTaskLater(plugin, () -> {
                if (!player.isOnline()) {
                    return;
                }
                Location at = player.getLocation().add(0, 1.2, 0);
                try {
                    player.getWorld().spawnParticle(particle, at, 40, 0.6, 0.8, 0.6, 0.25);
                    player.playSound(at, "minecraft:entity.firework_rocket.twinkle", 0.8f, 1f);
                } catch (RuntimeException ignored) {
                    // particles are decoration only
                }
            }, 10L + burst * 12L);
        }
    }

    private static Particle particle() {
        for (String name : PARTICLES) {
            try {
                return Particle.valueOf(name);
            } catch (IllegalArgumentException missing) {
                // renamed in this version
            }
        }
        return null;
    }
}
