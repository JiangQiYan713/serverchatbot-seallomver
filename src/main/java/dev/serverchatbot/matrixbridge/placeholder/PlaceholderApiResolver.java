package dev.serverchatbot.matrixbridge.placeholder;

import me.clip.placeholderapi.PlaceholderAPI;
import org.bukkit.entity.Player;

/**
 * The only class that references PlaceholderAPI. It is loaded solely after the
 * plugin is confirmed present, so servers without PAPI never hit
 * NoClassDefFoundError.
 */
public final class PlaceholderApiResolver implements PlaceholderResolver {
    @Override
    public String resolve(Player player, String text) {
        if (text == null || text.indexOf('%') < 0) {
            return text;
        }
        return PlaceholderAPI.setPlaceholders(player, text);
    }

    @Override
    public boolean available() {
        return true;
    }
}
