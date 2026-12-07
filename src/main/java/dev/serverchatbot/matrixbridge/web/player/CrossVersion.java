package dev.serverchatbot.matrixbridge.web.player;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import org.bukkit.Bukkit;
import org.bukkit.plugin.Plugin;

import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;

/**
 * Which client versions can join besides the server's own: ViaVersion
 * (with ViaBackwards / ViaRewind) knows the range; ProtocolSupport and
 * Geyser are only listed. By reflection, so none of them is needed to build.
 */
final class CrossVersion {
    static final List<String> PLUGINS = List.of(
            "ViaVersion", "ViaBackwards", "ViaRewind", "ViaRewind-Legacy-Support", "ProtocolSupport", "Geyser-Spigot", "floodgate");

    private CrossVersion() {
    }

    /** {plugins: {name: version}, min, max} or null when none of them is installed. */
    static JsonObject read() {
        JsonObject plugins = new JsonObject();
        for (String name : PLUGINS) {
            Plugin found = Bukkit.getPluginManager().getPlugin(name);
            if (found != null && found.isEnabled()) {
                plugins.addProperty(name, found.getDescription().getVersion());
            }
        }
        if (plugins.size() == 0) {
            return null;
        }
        JsonObject result = new JsonObject();
        result.add("plugins", plugins);
        if (plugins.has("ViaVersion")) {
            try {
                List<String> names = viaVersions(Bukkit.getPluginManager().getPlugin("ViaVersion"));
                if (!names.isEmpty()) {
                    result.addProperty("min", names.get(0));
                    result.addProperty("max", names.get(names.size() - 1));
                    JsonArray all = new JsonArray();
                    names.forEach(all::add);
                    result.add("versions", all);
                }
            } catch (ReflectiveOperationException | RuntimeException | LinkageError error) {
                result.addProperty("error", String.valueOf(error));
            }
        }
        return result;
    }

    /** Every client version ViaVersion lets join, oldest first. */
    private static List<String> viaVersions(Plugin via) throws ReflectiveOperationException {
        ClassLoader loader = via.getClass().getClassLoader();
        Object api = Class.forName("com.viaversion.viaversion.api.Via", true, loader).getMethod("getAPI").invoke(null);
        List<String> names = new ArrayList<>();
        Method method;
        try {
            method = api.getClass().getMethod("getSupportedProtocolVersions");    // 4.9+ / 5.x: ProtocolVersion
            for (Object version : (Collection<?>) method.invoke(api)) {
                names.add(String.valueOf(version.getClass().getMethod("getName").invoke(version)));
            }
        } catch (NoSuchMethodException old) {                                      // older: protocol numbers
            Class<?> protocol = Class.forName("com.viaversion.viaversion.api.protocol.version.ProtocolVersion", true, loader);
            Method of = protocol.getMethod("getProtocol", int.class);
            Method name = protocol.getMethod("getName");
            for (Object number : (Collection<?>) api.getClass().getMethod("getSupportedVersions").invoke(api)) {
                names.add(String.valueOf(name.invoke(of.invoke(null, ((Number) number).intValue()))));
            }
        }
        return names;
    }
}
