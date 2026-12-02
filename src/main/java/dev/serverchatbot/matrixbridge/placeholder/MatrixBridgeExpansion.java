package dev.serverchatbot.matrixbridge.placeholder;

import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import me.clip.placeholderapi.expansion.PlaceholderExpansion;
import org.bukkit.OfflinePlayer;

import java.util.Optional;

/**
 * Built-in PlaceholderAPI expansion (registered only when PAPI is present):
 * <ul>
 *   <li>{@code %matrixbridge_bind_id%}: Matrix account of the player itself;</li>
 *   <li>{@code %matrixbridge_bind_id_<mcid>%}: Matrix account of another
 *       player, e.g. {@code %matrixbridge_bind_id_Steve%} (braces optional:
 *       {@code %matrixbridge_bind_id_{Steve}%}).</li>
 * </ul>
 * Values come from a cache; the first lookup of a name returns the
 * "loading" text and fills in within a second.
 */
public final class MatrixBridgeExpansion extends PlaceholderExpansion {
    private static final String BIND_ID = "bind_id";

    private final MatrixBridgePlugin plugin;

    public MatrixBridgeExpansion(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    @Override
    public String getIdentifier() {
        return "matrixbridge";
    }

    @Override
    public String getAuthor() {
        return "serverchatbot";
    }

    @Override
    public String getVersion() {
        return plugin.getDescription().getVersion();
    }

    @Override
    public boolean persist() {
        return true;
    }

    @Override
    public String onRequest(OfflinePlayer player, String params) {
        String name;
        if (params.equalsIgnoreCase(BIND_ID)) {
            if (player == null || player.getName() == null) {
                return "";
            }
            name = player.getName();
        } else if (params.regionMatches(true, 0, BIND_ID + "_", 0, BIND_ID.length() + 1)) {
            name = params.substring(BIND_ID.length() + 1).trim();
            if (name.startsWith("{") && name.endsWith("}")) {
                name = name.substring(1, name.length() - 1).trim();
            }
            if (name.isEmpty()) {
                return "";
            }
        } else {
            return null; // unknown placeholder: PAPI leaves it as text
        }
        Optional<String> binding = plugin.bindingCache().cached(name);
        if (binding == null) {
            return plugin.bridgeConfig().binding().loadingText();
        }
        return binding.orElse(plugin.bridgeConfig().binding().unboundText());
    }
}
