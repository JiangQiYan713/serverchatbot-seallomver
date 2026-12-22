package dev.serverchatbot.matrixbridge.web.fawe;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import org.bukkit.Bukkit;
import org.bukkit.Keyed;
import org.bukkit.Material;
import org.bukkit.NamespacedKey;
import org.bukkit.Registry;

import java.util.Locale;

/**
 * fawe.registry / fawe.validate (2.12.0-beta.10, module_FAWE's editor): the server's block, biome and entity ids
 * (suggestions in the website's editor), each block's state property names (so "keep the state" only carries over
 * properties the new block has: oak stairs → stone keeps nothing, oak stairs → spruce stairs keeps the facing) and
 * whether block states / biomes an edited schematic introduces exist on this server, as
 * {@link Bukkit#createBlockData(String)} parses them (FAWE would paste unknown states as air).
 */
public final class FaweRegistry {
    static final int MAX_VALUES = 2000;

    private FaweRegistry() {
    }

    /** fawe.registry (server thread: block data is created for each block). */
    public static JsonObject registry() {
        JsonObject result = new JsonObject();
        JsonArray blocks = new JsonArray();
        JsonObject properties = new JsonObject();
        for (Material material : Material.values()) {
            if (!material.isBlock() || isLegacy(material)) {
                continue;
            }
            String id = material.getKey().toString();
            blocks.add(id);
            try {
                JsonArray names = propertyNames(Bukkit.createBlockData(material).getAsString());
                if (!names.isEmpty()) {
                    properties.add(id, names);
                }
            } catch (RuntimeException ignored) {
                // a block without block data on this server
            }
        }
        result.add("blocks", blocks);
        result.add("properties", properties);
        result.add("biomes", keys(Registry.BIOME));
        result.add("entities", keys(Registry.ENTITY_TYPE));
        try {
            result.addProperty("dataVersion", dataVersion());
        } catch (RuntimeException | LinkageError ignored) {
            // not on every server implementation
        }
        return result;
    }

    @SuppressWarnings("deprecation")
    private static boolean isLegacy(Material material) {
        return material.isLegacy();
    }

    @SuppressWarnings("deprecation")
    private static int dataVersion() {
        return Bukkit.getUnsafe().getDataVersion();
    }

    private static JsonArray keys(Registry<? extends Keyed> registry) {
        JsonArray out = new JsonArray();
        for (Keyed entry : registry) {
            try {
                out.add(entry.getKey().toString());
            } catch (RuntimeException ignored) {
                // a custom entry without a key
            }
        }
        return out;
    }

    /** fawe.validate {blocks: [state], biomes: [id]} → {invalid: [{value, reason}]} (server thread). */
    public static JsonObject validate(JsonObject data) {
        JsonArray invalid = new JsonArray();
        int checked = 0;
        for (String state : strings(data, "blocks")) {
            if (++checked > MAX_VALUES) {
                throw new IllegalArgumentException("一次最多检查 " + MAX_VALUES + " 个");
            }
            String reason = blockProblem(state);
            if (reason != null) {
                invalid.add(problem(state, reason));
            }
        }
        for (String biome : strings(data, "biomes")) {
            if (++checked > MAX_VALUES) {
                throw new IllegalArgumentException("一次最多检查 " + MAX_VALUES + " 个");
            }
            NamespacedKey key = NamespacedKey.fromString(biome.toLowerCase(Locale.ROOT));
            if (key == null || Registry.BIOME.get(key) == null) {
                invalid.add(problem(biome, "没有这个生物群系"));
            }
        }
        JsonObject result = new JsonObject();
        result.add("invalid", invalid);
        return result;
    }

    /** "minecraft:oak_stairs[facing=north,half=bottom]" → ["facing", "half"]. */
    static JsonArray propertyNames(String state) {
        JsonArray names = new JsonArray();
        int open = state.indexOf('[');
        if (open < 0 || !state.endsWith("]")) {
            return names;
        }
        for (String pair : state.substring(open + 1, state.length() - 1).split(",")) {
            int equals = pair.indexOf('=');
            if (equals > 0) {
                names.add(pair.substring(0, equals).trim());
            }
        }
        return names;
    }

    static String blockProblem(String state) {
        String base = state.split("\\[", 2)[0];
        NamespacedKey key = NamespacedKey.fromString(base.toLowerCase(Locale.ROOT));
        Material material = key == null ? null : Registry.MATERIAL.get(key);
        if (material == null || !material.isBlock()) {
            return "没有这个方块";
        }
        try {
            Bukkit.createBlockData(state);
            return null;
        } catch (IllegalArgumentException error) {
            return "方块状态无效";
        }
    }

    private static JsonObject problem(String value, String reason) {
        JsonObject entry = new JsonObject();
        entry.addProperty("value", value);
        entry.addProperty("reason", reason);
        return entry;
    }

    private static Iterable<String> strings(JsonObject data, String key) {
        java.util.List<String> out = new java.util.ArrayList<>();
        if (data.has(key) && data.get(key).isJsonArray()) {
            for (JsonElement element : data.getAsJsonArray(key)) {
                if (element.isJsonPrimitive()) {
                    out.add(element.getAsString());
                }
            }
        }
        return out;
    }
}
