package dev.serverchatbot.matrixbridge.event;

import dev.serverchatbot.matrixbridge.format.OutboundText;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.net.WebSocketBridge;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.config.BridgeConfig;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.serializer.gson.GsonComponentSerializer;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import org.bukkit.entity.Player;

/**
 * Turns server events into bridge messages. The platform (Paper or Spigot)
 * listens to the actual Bukkit events and calls these methods with the
 * message already converted to an Adventure component.
 */
public final class ServerEventListener {
    private static final PlainTextComponentSerializer PLAIN = PlainTextComponentSerializer.plainText();
    private static final GsonComponentSerializer COMPONENT_JSON = GsonComponentSerializer.gson();

    private static final long SKIN_WAIT_TICKS = 20L;

    private final MatrixBridgePlugin plugin;

    public ServerEventListener(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    public void join(Player player, Component joinMessage) {
        plugin.notePlayerJoin(player);
        // 2.6.0: behind the proxy edition, the proxy reports joins, quits and chat for the whole network
        if (plugin.proxied()) {
            return;
        }
        plugin.social().joined(player);
        if (!plugin.bridgeConfig().events().playerJoin()) {
            return;
        }
        Runnable publish = () -> {
            if (!plugin.isEnabled()) {
                return;
            }
            JsonObject payload = playerPayload(player);
            addMessage(payload, joinMessage);
            addLayout(payload, player, "join", joinMessage);
            addExtraPlaceholders(payload, player);
            plugin.publish("player_join", payload);
        };
        // SkinsRestorer applies the skin shortly after join; wait a moment so
        // the join message already carries the right avatar.
        if (plugin.platform().skinUrl(player) == null
                && plugin.getServer().getPluginManager().isPluginEnabled("SkinsRestorer")) {
            plugin.getServer().getScheduler().runTaskLater(plugin, publish, SKIN_WAIT_TICKS);
        } else {
            publish.run();
        }
    }

    public void quit(Player player, Component quitMessage) {
        plugin.notePlayerQuit(player);
        if (plugin.proxied() || !plugin.bridgeConfig().events().playerQuit()) {
            return;
        }
        JsonObject payload = playerPayload(player);
        addMessage(payload, quitMessage);
        addLayout(payload, player, "quit", quitMessage);
        plugin.publish("player_quit", payload);
    }

    /** {@code async}: called from the async chat thread. */
    public void chat(Player player, Component message, boolean async) {
        // 2.10.0: behind the proxy, this server still sends chat to Matrix with its own
        // message-format when the backend asks for it; the website's public channel stays the proxy's.
        if (!plugin.sendsOwnChat()) {
            return;
        }
        if (!plugin.proxied()) {
            socialChat(player, message, async);
        }
        if (!plugin.bridgeConfig().events().playerChat()) {
            return;
        }
        if (!plugin.shouldSendChat(player)) {
            return;
        }
        String plainMessage = PLAIN.serialize(message);
        // Commands have their own preprocess event and do not normally reach
        // the chat event. Keep this guard for plugins that synthesize chat.
        if (plainMessage.stripLeading().startsWith("/")) {
            return;
        }
        Runnable publish = () -> {
            if (!plugin.isEnabled()) {
                return;
            }
            JsonObject payload = playerPayload(player);
            String trimmed = plainMessage.stripLeading();
            // Bot commands such as #game must reach the backend unchanged.
            OutboundText outbound = trimmed.startsWith("#") || trimmed.startsWith("!")
                    ? plugin.outbound().plain(message)
                    : plugin.outbound().render(player, placeholders().chatFormat(), message);
            addMessage(payload, message, outbound);
            addLayout(payload, player, "chat", message);
            addExtraPlaceholders(payload, player);
            plugin.publish("player_chat", payload);
        };
        if (async) {
            // Player/world/display-name reads stay on the server thread. The
            // WebSocket send itself remains asynchronous inside WebSocketBridge.
            plugin.getServer().getScheduler().runTask(plugin, publish);
        } else {
            publish.run();
        }
    }

    /** module_social's public channel shows every chat line (not limited by the Matrix bridge settings). */
    private void socialChat(Player player, Component message, boolean async) {
        if (!plugin.social().wantsChat() || PLAIN.serialize(message).stripLeading().startsWith("/")) {
            return;
        }
        Runnable send = () -> {
            if (plugin.isEnabled()) {
                plugin.social().chat(player, message, plugin.outbound().render(player, placeholders().chatFormat(), message));
            }
        };
        if (async) {
            plugin.getServer().getScheduler().runTask(plugin, send);
        } else {
            send.run();
        }
    }

    public void death(Player player, Component deathMessage) {
        if (!plugin.bridgeConfig().events().playerDeath()) {
            return;
        }
        JsonObject payload = playerPayload(player);
        addRenderedMessage(payload, player, deathMessage, placeholders().deathFormat());
        if (deathMessage != null) {
            addLayout(payload, player, "death", deathMessage);
        }
        addExtraPlaceholders(payload, player);
        plugin.publish("player_death", payload);
    }

    /** {@code announcement}: null for recipes / hidden / silent advancements. */
    public void advancement(Player player, String key, Component announcement) {
        if (!plugin.bridgeConfig().events().advancement() || announcement == null) {
            return;
        }
        JsonObject payload = playerPayload(player);
        payload.addProperty("advancementKey", key);
        addRenderedMessage(payload, player, announcement, placeholders().advancementFormat());
        addLayout(payload, player, "advancement", announcement);
        addExtraPlaceholders(payload, player);
        plugin.publish("player_advancement", payload);
    }

    private JsonObject playerPayload(Player player) {
        JsonObject payload = new JsonObject();
        payload.addProperty("playerUuid", player.getUniqueId().toString());
        payload.addProperty("playerName", player.getName());
        payload.addProperty("playerDisplayName", PLAIN.serialize(plugin.platform().displayName(player)));
        payload.addProperty("world", player.getWorld().getName());
        // The skin shown on this server (SkinsRestorer or online-mode profile);
        // the backend falls back to a Mojang lookup by name without it.
        String skin = plugin.platform().skinUrl(player);
        if (skin != null) {
            payload.addProperty("skinTexture", skin);
        }
        return payload;
    }

    private BridgeConfig.PlaceholderSettings placeholders() {
        return plugin.bridgeConfig().placeholders();
    }

    private void addRenderedMessage(JsonObject payload, Player player, Component message, String template) {
        if (message == null) {
            return;
        }
        addMessage(payload, message, plugin.outbound().render(player, template, message));
    }

    /**
     * message.layout = the whole line for Matrix (message-format). Older
     * backends ignore it and keep using message.plain with their own prefix.
     */
    private void addLayout(JsonObject payload, Player player, String kind, Component message) {
        JsonObject layout = plugin.outbound().layout(player, kind, message);
        if (layout == null) {
            return;
        }
        JsonObject serialized = payload.has("message") && payload.get("message").isJsonObject()
                ? payload.getAsJsonObject("message")
                : new JsonObject();
        serialized.add("layout", layout);
        payload.add("message", serialized);
    }

    private void addExtraPlaceholders(JsonObject payload, Player player) {
        JsonObject extra = plugin.placeholders().resolveExtra(player);
        if (extra != null) {
            payload.add("placeholders", extra);
        }
    }

    private static void addMessage(JsonObject payload, Component message) {
        if (message != null) {
            addMessage(payload, message, new OutboundText(PLAIN.serialize(message), null));
        }
    }

    // "plain" is what the backend forwards to Matrix; "componentJson" keeps the
    // original game component untouched.
    private static void addMessage(JsonObject payload, Component message, OutboundText text) {
        JsonObject serialized = new JsonObject();
        serialized.addProperty("plain", text.plain());
        if (text.html() != null) {
            serialized.addProperty("html", text.html());
        }
        serialized.addProperty("componentJson", COMPONENT_JSON.serialize(message));
        payload.add("message", serialized);
    }
}
