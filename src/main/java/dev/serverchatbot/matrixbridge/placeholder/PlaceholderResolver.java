package dev.serverchatbot.matrixbridge.placeholder;

import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;

/** Resolves %placeholders% for a player. Implementations must be called on the server thread. */
public interface PlaceholderResolver {
    PlaceholderResolver NONE = new PlaceholderResolver() {
        @Override
        public String resolve(Player player, String text) {
            return text;
        }

        @Override
        public String resolveOffline(OfflinePlayer player, String text) {
            return text;
        }

        @Override
        public boolean available() {
            return false;
        }
    };

    /** Unknown or failing placeholders are returned unchanged. */
    String resolve(Player player, String text);

    /** Same for a player who may be offline (expansions decide what they support). */
    String resolveOffline(OfflinePlayer player, String text);

    boolean available();
}
