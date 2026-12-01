package dev.serverchatbot.matrixbridge.placeholder;

import org.bukkit.entity.Player;

/** Resolves %placeholders% for a player. Implementations must be called on the server thread. */
public interface PlaceholderResolver {
    PlaceholderResolver NONE = new PlaceholderResolver() {
        @Override
        public String resolve(Player player, String text) {
            return text;
        }

        @Override
        public boolean available() {
            return false;
        }
    };

    String resolve(Player player, String text);

    boolean available();
}
