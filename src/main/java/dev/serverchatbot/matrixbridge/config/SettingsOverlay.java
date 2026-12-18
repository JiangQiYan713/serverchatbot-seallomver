package dev.serverchatbot.matrixbridge.config;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonPrimitive;
import org.bukkit.configuration.file.YamlConfiguration;

import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Bridging settings pushed by the backend ({@code bridge_policy.settings},
 * from {@code plugin_settings} in config_MCserver.yml), laid over this
 * server's config.yml when {@code bridge.settings-source: backend}.
 *
 * <p>Only bridging sections may be overridden; connection, token,
 * registration, website and watchdog settings always come from the file.
 * Every leaf is set on its own, so keys the backend leaves out keep the
 * file's value.
 */
public final class SettingsOverlay {
    public static final String SOURCE_KEY = "bridge.settings-source";
    public static final Set<String> SECTIONS = Set.of(
            "events", "inbound", "relay", "message-format", "placeholderapi", "formatting", "rooms", "binding");
    private static final Set<String> BINDING_KEYS = Set.of(
            "placeholder-unbound", "placeholder-loading", "unbound-chat-hint", "unbound-chat-hint-enabled");

    private SettingsOverlay() {
    }

    public static boolean followsBackend(YamlConfiguration config) {
        return "backend".equalsIgnoreCase(config.getString(SOURCE_KEY, "plugin").trim());
    }

    /** Copies the allowed settings onto {@code target}; returns how many values were set. */
    public static int apply(YamlConfiguration target, JsonObject settings) {
        int count = 0;
        for (Map.Entry<String, JsonElement> section : settings.entrySet()) {
            if (!SECTIONS.contains(section.getKey())) {
                continue;
            }
            count += set(target, section.getKey(), section.getValue(), section.getKey());
        }
        return count;
    }

    private static int set(YamlConfiguration target, String path, JsonElement value, String section) {
        if (value == null || value.isJsonNull()) {
            return 0;
        }
        if (value.isJsonObject()) {
            int count = 0;
            for (Map.Entry<String, JsonElement> entry : value.getAsJsonObject().entrySet()) {
                if (entry.getKey().contains(".")) {
                    continue;  // a dot would address another path
                }
                count += set(target, path + "." + entry.getKey(), entry.getValue(), section);
            }
            return count;
        }
        if ("binding".equals(section) && !BINDING_KEYS.contains(path.substring("binding.".length()))) {
            return 0;
        }
        target.set(path, plain(value));
        return 1;
    }

    private static Object plain(JsonElement value) {
        if (value.isJsonArray()) {
            JsonArray array = value.getAsJsonArray();
            List<Object> list = new ArrayList<>();
            array.forEach(item -> list.add(item.isJsonNull() ? null : plain(item)));
            return list;
        }
        JsonPrimitive primitive = value.getAsJsonPrimitive();
        if (primitive.isBoolean()) {
            return primitive.getAsBoolean();
        }
        if (primitive.isNumber()) {
            double number = primitive.getAsDouble();
            return number == Math.rint(number) && Math.abs(number) < Integer.MAX_VALUE
                    ? (Object) (int) number : (Object) number;
        }
        return primitive.getAsString();
    }
}
