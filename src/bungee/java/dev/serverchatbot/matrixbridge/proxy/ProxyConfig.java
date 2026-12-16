package dev.serverchatbot.matrixbridge.proxy;

import dev.serverchatbot.matrixbridge.net.ConnectionSettings;
import net.md_5.bungee.config.Configuration;

import java.net.URI;
import java.time.Duration;
import java.util.ArrayList;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;

/** The proxy edition's config.yml (see proxy-config.yml). */
public record ProxyConfig(
        ConnectionSettings connection,
        boolean sendJoin,
        boolean sendQuit,
        boolean sendChat,
        Map<String, String> serverNames,
        boolean crossChat,
        String crossFormat,
        Map<String, Set<String>> groups,
        boolean defaultGroup,
        Set<String> excluded,
        String matrixFormat,
        String relayFormat,
        Set<String> inboundServers,
        boolean skinLibrary
) {
    private static final Pattern SERVER_ID = Pattern.compile("[A-Za-z0-9_.-]{1,64}");

    public static ProxyConfig from(Configuration root) {
        Configuration bridge = root.getSection("bridge");
        String url = bridge.getString("url", "ws://127.0.0.1:8765/minecraft");
        String serverId = bridge.getString("server-id", "proxy").trim();
        if (!SERVER_ID.matcher(serverId).matches()) {
            throw new IllegalArgumentException("bridge.server-id 只能包含字母、数字、点、下划线或连字符");
        }
        String token = bridge.getString("token", "");
        if (token.isBlank() || token.equals("change-me")) {
            throw new IllegalArgumentException("请先在 config.yml 的 bridge.token 填写后台为代理登记的 token");
        }
        URI uri = URI.create(url.trim());
        if (!"ws".equals(uri.getScheme()) && !"wss".equals(uri.getScheme())) {
            throw new IllegalArgumentException("bridge.url 必须以 ws:// 或 wss:// 开头");
        }
        Configuration watchdog = bridge.getSection("watchdog");
        ConnectionSettings connection = new ConnectionSettings(
                uri, serverId, bridge.getString("server-name", serverId), bridge.getString("relay-group", "main"),
                0, token,
                seconds(bridge, "connect-timeout-seconds", 10), seconds(bridge, "reconnect-initial-seconds", 2),
                seconds(bridge, "reconnect-max-seconds", 60), Math.max(10, bridge.getInt("max-pending-events", 500)),
                Map.of(),
                new ConnectionSettings.Watchdog(watchdog.getBoolean("enabled", true),
                        seconds(watchdog, "idle-timeout-seconds", 90), seconds(watchdog, "ping-interval-seconds", 30),
                        Math.max(1, watchdog.getInt("fast-retry-attempts", 5)),
                        seconds(watchdog, "slow-retry-seconds", 300)));

        Configuration events = root.getSection("events");
        Map<String, String> names = new LinkedHashMap<>();
        Configuration nameSection = root.getSection("server-names");
        for (String key : nameSection.getKeys()) {
            String value = nameSection.getString(key, "");
            if (!value.isBlank()) {
                names.put(key.toLowerCase(Locale.ROOT), value);
            }
        }
        Configuration cross = root.getSection("cross-server-chat");
        Map<String, Set<String>> groups = new LinkedHashMap<>();
        Configuration groupSection = cross.getSection("groups");
        for (String key : groupSection.getKeys()) {
            groups.put(key, lower(groupSection.getStringList(key)));
        }
        Configuration inbound = root.getSection("inbound");
        return new ProxyConfig(connection,
                events.getBoolean("player-join", true), events.getBoolean("player-quit", true),
                events.getBoolean("player-chat", true),
                names,
                cross.getBoolean("enabled", true), cross.getString("format", "&7{servername}-{playername}:{msg}"),
                groups, cross.getBoolean("default-group", true), lower(cross.getStringList("exclude")),
                inbound.getString("matrix-format", "&b[Matrix] &f{sender}&7: &r{msg}"),
                inbound.getString("relay-format", "&7{servername}-{playername}:{msg}"),
                lower(inbound.getStringList("servers")),
                root.getSection("website").getBoolean("skin-library", true));
    }

    private static Duration seconds(Configuration section, String key, int fallback) {
        return Duration.ofSeconds(Math.max(1, section.getInt(key, fallback)));
    }

    private static Set<String> lower(Collection<String> values) {
        Set<String> result = new LinkedHashSet<>();
        for (String value : values) {
            if (value != null && !value.isBlank()) {
                result.add(value.trim().toLowerCase(Locale.ROOT));
            }
        }
        return result;
    }

    /** The name messages show for a sub-server (server-names, else its name). */
    public String displayName(String server) {
        return serverNames.getOrDefault(server.toLowerCase(Locale.ROOT), server);
    }

    /**
     * The sub-servers a chat line on {@code server} is relayed to (without
     * {@code server} itself): every group it is in, or the default group of
     * ungrouped servers. {@code all}: every sub-server name of the proxy.
     */
    public Set<String> relayTargets(String server, Collection<String> all) {
        String self = server.toLowerCase(Locale.ROOT);
        Set<String> targets = new LinkedHashSet<>();
        if (!crossChat || excluded.contains(self)) {
            return targets;
        }
        boolean grouped = false;
        for (Set<String> members : groups.values()) {
            if (members.contains(self)) {
                grouped = true;
                targets.addAll(members);
            }
        }
        if (!grouped && defaultGroup) {
            Set<String> inGroups = new LinkedHashSet<>();
            groups.values().forEach(inGroups::addAll);
            for (String name : all) {
                String lowered = name.toLowerCase(Locale.ROOT);
                if (!inGroups.contains(lowered)) {
                    targets.add(lowered);
                }
            }
        }
        targets.remove(self);
        targets.removeAll(excluded);
        return targets;
    }

    /** True when players on {@code server} see messages from Matrix / the website. */
    public boolean receivesInbound(String server) {
        return inboundServers.isEmpty() || inboundServers.contains(server.toLowerCase(Locale.ROOT));
    }

    /** Copy of the groups for the status command. */
    public List<String> describeGroups() {
        List<String> lines = new ArrayList<>();
        groups.forEach((name, members) -> lines.add(name + ": " + String.join(", ", members)));
        if (defaultGroup) {
            lines.add("（未分组的子服互通）");
        }
        return lines;
    }
}
