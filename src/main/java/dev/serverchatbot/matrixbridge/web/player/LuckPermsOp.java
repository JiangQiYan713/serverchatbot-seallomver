package dev.serverchatbot.matrixbridge.web.player;

import org.bukkit.Bukkit;
import org.bukkit.configuration.file.YamlConfiguration;
import org.bukkit.plugin.Plugin;

import java.io.File;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.logging.Logger;
import java.util.regex.Pattern;

/**
 * LuckPerms auto-op (2.12.0-beta.22). With {@code auto-op: true} in LuckPerms' config, LuckPerms
 * makes a player OP while online when their permissions on this server hold
 * {@code luckperms.autoop}, and takes OP away again when they quit; the vanilla op list
 * (ops.json) then never lists them while they are offline. This tells whether such a player is
 * an OP here, the way LuckPerms decides it (the node in the user's cached permission data, exact
 * key, this server's static contexts: per-world grants are not seen).
 *
 * <p>Off the server thread: an offline player is loaded from LuckPerms' storage. Only touches
 * LuckPerms classes when it is installed.</p>
 */
public final class LuckPermsOp {
    public static final String NODE = "luckperms.autoop";
    private static final Pattern PLAYER = Pattern.compile("[A-Za-z0-9_]{1,16}");
    private static final long WAIT_SECONDS = 5;
    private static volatile Boolean autoOpConfig;

    private LuckPermsOp() {
    }

    /** LuckPerms is installed and its auto-op is on (read once: LuckPerms does not reload it either). */
    public static boolean enabled() {
        Plugin luckPerms = Bukkit.getPluginManager().getPlugin("LuckPerms");
        if (luckPerms == null || !luckPerms.isEnabled()) {
            return false;
        }
        Boolean known = autoOpConfig;
        if (known == null) {
            known = autoOpIn(luckPerms.getDataFolder());
            autoOpConfig = known;
        }
        return known;
    }

    /**
     * auto-op from LuckPerms' config.yml. Other config formats (config.conf / .json / .toml) are
     * not read: then the node alone decides (nobody holds luckperms.autoop without auto-op).
     */
    static boolean autoOpIn(File folder) {
        File file = new File(folder, "config.yml");
        if (!file.isFile()) {
            return true;
        }
        return YamlConfiguration.loadConfiguration(file).getBoolean("auto-op", false);
    }

    /** Whether LuckPerms makes this player OP here when they are online. False when it does not apply. */
    public static boolean isAutoOp(String name, Logger log) {
        if (name == null || !PLAYER.matcher(name).matches() || !enabled()) {
            return false;
        }
        try {
            return Lookup.autoOp(name);
        } catch (Exception | LinkageError error) {
            log.fine("LuckPerms auto-op lookup failed for " + name + ": " + error);
            return false;
        }
    }

    /** Kept apart so the outer class loads without LuckPerms. */
    private static final class Lookup {
        static boolean autoOp(String name) throws Exception {
            net.luckperms.api.LuckPerms api = net.luckperms.api.LuckPermsProvider.get();
            UUID id = api.getUserManager().lookupUniqueId(name).get(WAIT_SECONDS, TimeUnit.SECONDS);
            if (id == null) {
                return false;
            }
            net.luckperms.api.model.user.User user = api.getUserManager().getUser(id);
            if (user == null) {
                user = api.getUserManager().loadUser(id).get(WAIT_SECONDS, TimeUnit.SECONDS);
            }
            if (user == null) {
                return false;
            }
            net.luckperms.api.query.QueryOptions options = api.getContextManager().getStaticQueryOptions();
            return Boolean.TRUE.equals(user.getCachedData().getPermissionData(options).getPermissionMap().get(NODE));
        }
    }
}
