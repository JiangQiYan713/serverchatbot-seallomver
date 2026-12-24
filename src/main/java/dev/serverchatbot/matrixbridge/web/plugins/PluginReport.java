package dev.serverchatbot.matrixbridge.web.plugins;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import org.bukkit.Bukkit;
import org.bukkit.plugin.Plugin;
import org.bukkit.plugin.PluginDescriptionFile;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;

/**
 * web.plugins: every plugin on this server with its version, whether it is
 * enabled, and what plugin.yml says about it (website, authors,
 * dependencies). The website uses the dependencies to find dynmap add-ons
 * and the website / authors to look up the newest release. Server thread.
 */
public final class PluginReport {
    private static final int MAX_TEXT = 300;

    private PluginReport() {
    }

    public static JsonObject report() {
        JsonArray list = new JsonArray();
        Plugin[] plugins = Bukkit.getPluginManager().getPlugins();
        Arrays.sort(plugins, Comparator.comparing(p -> p.getName().toLowerCase()));
        for (Plugin plugin : plugins) {
            PluginDescriptionFile description = plugin.getDescription();
            JsonObject entry = new JsonObject();
            entry.addProperty("name", plugin.getName());
            entry.addProperty("version", clip(description.getVersion()));
            entry.addProperty("enabled", plugin.isEnabled());
            entry.addProperty("description", clip(description.getDescription()));
            entry.addProperty("website", clip(description.getWebsite()));
            entry.addProperty("main", clip(description.getMain()));
            entry.addProperty("apiVersion", clip(description.getAPIVersion()));
            entry.add("authors", strings(description.getAuthors()));
            entry.add("depend", strings(description.getDepend()));
            entry.add("softDepend", strings(description.getSoftDepend()));
            // 2.12.0-beta.14: a plugin that provides another (FastAsyncWorldEdit → WorldEdit) satisfies depends on it
            entry.add("provides", strings(description.getProvides()));
            list.add(entry);
        }
        JsonObject result = new JsonObject();
        result.addProperty("server", Bukkit.getName() + " " + Bukkit.getVersion());
        result.addProperty("minecraftVersion", Bukkit.getBukkitVersion().split("-")[0]);
        result.add("plugins", list);
        JsonObject dynmap = dynmap();
        if (dynmap != null) {
            result.add("dynmap", dynmap);
        }
        return result;
    }

    /** dynmap's built-in web server, from plugins/dynmap/configuration.txt. */
    private static JsonObject dynmap() {
        Plugin dynmap = Bukkit.getPluginManager().getPlugin("dynmap");
        if (dynmap == null) {
            return null;
        }
        JsonObject result = new JsonObject();
        result.addProperty("enabled", dynmap.isEnabled());
        Path config = dynmap.getDataFolder().toPath().resolve("configuration.txt");
        int port = 8123;
        String bind = "0.0.0.0";
        boolean webServer = true;
        try {
            for (String line : Files.readAllLines(config, StandardCharsets.UTF_8)) {
                String trimmed = line.strip();
                if (trimmed.startsWith("#") || !trimmed.contains(":")) {
                    continue;
                }
                String key = trimmed.substring(0, trimmed.indexOf(':')).strip();
                String value = trimmed.substring(trimmed.indexOf(':') + 1).strip().replace("\"", "").replace("'", "");
                switch (key) {
                    case "webserver-port" -> port = parse(value, port);
                    case "webserver-bindaddress" -> bind = value;
                    case "disable-webserver" -> webServer = !"true".equalsIgnoreCase(value);
                    default -> {
                    }
                }
            }
            result.addProperty("configRead", true);
        } catch (IOException missing) {
            result.addProperty("configRead", false);
        }
        result.addProperty("webServer", webServer);
        result.addProperty("port", port);
        result.addProperty("bind", bind);
        return result;
    }

    private static int parse(String value, int fallback) {
        try {
            return Integer.parseInt(value);
        } catch (NumberFormatException bad) {
            return fallback;
        }
    }

    private static JsonArray strings(List<String> values) {
        JsonArray array = new JsonArray();
        if (values != null) {
            values.stream().limit(32).forEach(value -> array.add(clip(value)));
        }
        return array;
    }

    private static String clip(String text) {
        if (text == null) {
            return "";
        }
        return text.length() > MAX_TEXT ? text.substring(0, MAX_TEXT) : text;
    }
}
