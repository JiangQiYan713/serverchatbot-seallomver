package dev.serverchatbot.matrixbridge.web.player;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;

import java.util.Comparator;
import java.util.UUID;
import java.util.concurrent.TimeUnit;
import java.util.regex.Pattern;

/**
 * web.groups (2.7.2): a player's LuckPerms groups on this server or proxy, for the website's
 * account widget. Runs off the server thread (an offline player is loaded from LuckPerms' storage).
 * Only touches LuckPerms classes when it is installed.
 */
public final class LuckPermsGroups {
    private static final Pattern PLAYER = Pattern.compile("[A-Za-z0-9_]{1,16}");
    private static final long WAIT_SECONDS = 5;

    private LuckPermsGroups() {
    }

    public static JsonObject of(boolean installed, JsonObject data) throws Exception {
        JsonObject result = new JsonObject();
        result.addProperty("installed", installed);
        if (!installed) {
            return result;
        }
        String name = data.has("player") ? data.get("player").getAsString() : "";
        if (!PLAYER.matcher(name).matches()) {
            throw new IllegalArgumentException("玩家名无效");
        }
        return Lookup.groups(name, result);
    }

    /** Kept apart so the outer class loads without LuckPerms. */
    private static final class Lookup {
        static JsonObject groups(String name, JsonObject result) throws Exception {
            net.luckperms.api.LuckPerms api = net.luckperms.api.LuckPermsProvider.get();
            UUID id = api.getUserManager().lookupUniqueId(name).get(WAIT_SECONDS, TimeUnit.SECONDS);
            if (id == null) {
                result.addProperty("found", false);
                return result;
            }
            net.luckperms.api.model.user.User user = api.getUserManager().getUser(id);
            if (user == null) {
                user = api.getUserManager().loadUser(id).get(WAIT_SECONDS, TimeUnit.SECONDS);
            }
            result.addProperty("found", user != null);
            if (user == null) {
                return result;
            }
            result.addProperty("primary", user.getPrimaryGroup());
            String prefix = user.getCachedData().getMetaData().getPrefix();
            result.addProperty("prefix", prefix == null ? "" : prefix);
            JsonArray groups = new JsonArray();
            user.getNodes(net.luckperms.api.node.NodeType.INHERITANCE).stream()
                    .filter(node -> !node.hasExpired() && node.getValue())
                    .map(net.luckperms.api.node.types.InheritanceNode::getGroupName)
                    .distinct()
                    .sorted(Comparator.naturalOrder())
                    .forEach(groupName -> {
                        JsonObject entry = new JsonObject();
                        entry.addProperty("name", groupName);
                        net.luckperms.api.model.group.Group group = api.getGroupManager().getGroup(groupName);
                        String display = group == null ? null : group.getDisplayName();
                        entry.addProperty("displayName", display == null ? groupName : display);
                        groups.add(entry);
                    });
            result.add("groups", groups);
            return result;
        }
    }
}
