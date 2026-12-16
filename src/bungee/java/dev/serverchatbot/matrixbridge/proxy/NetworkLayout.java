package dev.serverchatbot.matrixbridge.proxy;

import net.md_5.bungee.api.ProxyServer;
import net.md_5.bungee.api.config.ListenerInfo;
import net.md_5.bungee.config.Configuration;
import net.md_5.bungee.config.ConfigurationProvider;
import net.md_5.bungee.config.YamlConfiguration;

import java.io.File;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.logging.Level;
import java.util.logging.Logger;

/**
 * Which sub-servers players land on and which run AuthMe (2.7.0), read from the proxy's own
 * files: {@code priorities} of every listener in BungeeCord's config.yml (the order the proxy
 * tries when a player joins) and {@code authServers} / {@code allServersAreAuthServers} of
 * {@code plugins/AuthMeBungee/config.yml}. Nothing else of AuthMeBungee's config is read (its
 * proxySharedSecret stays on the proxy).
 */
final class NetworkLayout {
    private final List<String> priorities;
    private final boolean authMeBungee;
    private final boolean allAuthServers;
    private final Set<String> authServers;

    NetworkLayout(List<String> priorities, boolean authMeBungee, boolean allAuthServers, Set<String> authServers) {
        this.priorities = List.copyOf(priorities);
        this.authMeBungee = authMeBungee;
        this.allAuthServers = allAuthServers;
        Set<String> folded = new LinkedHashSet<>();
        authServers.forEach(name -> folded.add(name.toLowerCase(Locale.ROOT)));
        this.authServers = Set.copyOf(folded);
    }

    static NetworkLayout read(ProxyServer proxy, Logger logger) {
        Set<String> priorities = new LinkedHashSet<>();
        for (ListenerInfo listener : proxy.getConfig().getListeners()) {
            List<String> order = listener.getServerPriority();
            if (order != null) {
                priorities.addAll(order);
            }
        }
        boolean installed = proxy.getPluginManager().getPlugin("AuthMeBungee") != null;
        boolean all = false;
        Set<String> auth = new LinkedHashSet<>();
        File file = new File(proxy.getPluginsFolder(), "AuthMeBungee/config.yml");
        if (installed && file.isFile()) {
            try {
                Configuration config = ConfigurationProvider.getProvider(YamlConfiguration.class).load(file);
                all = config.getBoolean("allServersAreAuthServers", false);
                auth.addAll(config.getStringList("authServers"));
            } catch (Exception error) {
                logger.log(Level.WARNING, "读取 AuthMeBungee/config.yml 失败：" + error.getMessage());
            }
        }
        return new NetworkLayout(new ArrayList<>(priorities), installed, all, auth);
    }

    /** Position in the join order (0 = tried first), or -1 when the server is not listed. */
    int priority(String server) {
        for (int i = 0; i < priorities.size(); i++) {
            if (priorities.get(i).equalsIgnoreCase(server)) {
                return i;
            }
        }
        return -1;
    }

    /** True / false with AuthMeBungee on the proxy; null when it is not installed. */
    Boolean authServer(String server) {
        if (!authMeBungee) {
            return null;
        }
        return allAuthServers || authServers.contains(server.toLowerCase(Locale.ROOT));
    }

    @Override
    public boolean equals(Object other) {
        return other instanceof NetworkLayout that && priorities.equals(that.priorities)
                && authMeBungee == that.authMeBungee && allAuthServers == that.allAuthServers
                && authServers.equals(that.authServers);
    }

    @Override
    public int hashCode() {
        return priorities.hashCode() * 31 + authServers.hashCode();
    }
}
