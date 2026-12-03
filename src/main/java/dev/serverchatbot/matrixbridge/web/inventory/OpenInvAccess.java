package dev.serverchatbot.matrixbridge.web.inventory;

import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;
import org.bukkit.plugin.Plugin;

import java.lang.reflect.Method;
import java.util.UUID;
import java.util.function.Function;

/**
 * Offline player data through OpenInv ({@code com.lishid.openinv.IOpenInv}).
 *
 * <p>{@code loadPlayer} gives a {@link Player} object backed by the saved
 * player file without the player joining: no join event, no AuthMe, nothing
 * other players can see. That makes it the safe way to read an offline
 * player's inventory and to resolve PlaceholderAPI variables that need a
 * {@link Player}. A player this class loaded is unloaded again right after.
 * Server thread only.
 */
public final class OpenInvAccess {
    private OpenInvAccess() {
    }

    public static Plugin plugin() {
        Plugin openInv = Bukkit.getPluginManager().getPlugin("OpenInv");
        return openInv != null && openInv.isEnabled() ? openInv : null;
    }

    public static boolean available() {
        return plugin() != null;
    }

    /**
     * Runs {@code action} with the player online or loaded by OpenInv.
     * Returns null when the player is offline and OpenInv cannot load them.
     */
    public static <T> T withPlayer(OfflinePlayer target, Function<Player, T> action) throws ReflectiveOperationException {
        Player online = target.getPlayer();
        if (online != null) {
            return action.apply(online);
        }
        Plugin openInv = plugin();
        if (openInv == null) {
            return null;
        }
        Class<?> api = Class.forName("com.lishid.openinv.IOpenInv", true, openInv.getClass().getClassLoader());
        if (!api.isInstance(openInv)) {
            return null;
        }
        if ((boolean) api.getMethod("disableOfflineAccess").invoke(openInv)) {
            return null;
        }
        UUID id = target.getUniqueId();
        boolean wasLoaded = (boolean) api.getMethod("isPlayerLoaded", UUID.class).invoke(openInv, id);
        Player loaded = (Player) api.getMethod("loadPlayer", OfflinePlayer.class).invoke(openInv, target);
        if (loaded == null) {
            return null;
        }
        try {
            return action.apply(loaded);
        } finally {
            if (!wasLoaded) {
                Method unload = api.getMethod("unload", OfflinePlayer.class);
                unload.invoke(openInv, target);
            }
        }
    }
}
