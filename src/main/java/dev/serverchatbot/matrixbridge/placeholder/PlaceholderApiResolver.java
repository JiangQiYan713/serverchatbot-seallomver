package dev.serverchatbot.matrixbridge.placeholder;

import me.clip.placeholderapi.PlaceholderAPI;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;

/**
 * The only class that references PlaceholderAPI. It is loaded solely after the
 * plugin is confirmed present, so servers without PAPI never hit
 * NoClassDefFoundError.
 *
 * <p>Each placeholder is resolved separately, so one broken or unknown
 * placeholder stays as its original text instead of spoiling the line.</p>
 */
public final class PlaceholderApiResolver implements PlaceholderResolver {
    @Override
    public String resolve(Player player, String text) {
        return resolveOffline(player, text);
    }

    @Override
    public String resolveOffline(OfflinePlayer player, String text) {
        return PlaceholderTokens.resolveEach(text, token -> PlaceholderAPI.setPlaceholders(player, token));
    }

    @Override
    public boolean available() {
        return true;
    }
}
