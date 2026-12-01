package dev.serverchatbot.matrixbridge;

import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.config.BridgeConfig;
import dev.serverchatbot.matrixbridge.skin.SkinTextures;
import io.papermc.paper.event.player.AsyncChatEvent;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.serializer.gson.GsonComponentSerializer;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.EventPriority;
import org.bukkit.event.Listener;
import org.bukkit.event.entity.PlayerDeathEvent;
import org.bukkit.event.player.PlayerAdvancementDoneEvent;
import org.bukkit.event.player.PlayerJoinEvent;
import org.bukkit.event.player.PlayerQuitEvent;

public final class ServerEventListener implements Listener {
    private static final PlainTextComponentSerializer PLAIN = PlainTextComponentSerializer.plainText();
    private static final GsonComponentSerializer COMPONENT_JSON = GsonComponentSerializer.gson();

    private static final long SKIN_WAIT_TICKS = 20L;

    private final MatrixBridgePlugin plugin;

    public ServerEventListener(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    @EventHandler(priority = EventPriority.MONITOR)
    public void onPlayerJoin(PlayerJoinEvent event) {
        plugin.notePlayerJoin(event.getPlayer());
        if (!plugin.bridgeConfig().events().playerJoin()) {
            return;
        }
        Player player = event.getPlayer();
        Component joinMessage = event.joinMessage();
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
        if (SkinTextures.skinUrl(player) == null
                && plugin.getServer().getPluginManager().isPluginEnabled("SkinsRestorer")) {
            plugin.getServer().getScheduler().runTaskLater(plugin, publish, SKIN_WAIT_TICKS);
        } else {
            publish.run();
        }
    }

    @EventHandler(priority = EventPriority.MONITOR)
    public void onPlayerQuit(PlayerQuitEvent event) {
        plugin.notePlayerQuit(event.getPlayer());
        if (!plugin.bridgeConfig().events().playerQuit()) {
            return;
        }
        JsonObject payload = playerPayload(event.getPlayer());
        addMessage(payload, event.quitMessage());
        addLayout(payload, event.getPlayer(), "quit", event.quitMessage());
        plugin.publish("player_quit", payload);
    }

    @EventHandler(priority = EventPriority.MONITOR, ignoreCancelled = true)
    public void onPlayerChat(AsyncChatEvent event) {
        if (!plugin.bridgeConfig().events().playerChat()) {
            return;
        }
        String plainMessage = PLAIN.serialize(event.message());
        // Commands have their own preprocess event and do not normally reach
        // AsyncChatEvent. Keep this guard for plugins that synthesize chat events.
        if (plainMessage.stripLeading().startsWith("/")) {
            return;
        }
        Player player = event.getPlayer();
        Component message = event.message();
        Runnable publish = () -> {
            if (!plugin.isEnabled()) {
                return;
            }
            JsonObject payload = playerPayload(player);
            String plain = PLAIN.serialize(message);
            // Bot commands such as #game must reach the backend unchanged.
            String trimmed = plain.stripLeading();
            MatrixBridgePlugin.OutboundText outbound = trimmed.startsWith("#") || trimmed.startsWith("!")
                    ? plugin.plainOutbound(message)
                    : plugin.renderOutbound(player, placeholders().chatFormat(), message);
            addMessage(payload, message, outbound);
            addLayout(payload, player, "chat", message);
            addExtraPlaceholders(payload, player);
            plugin.publish("player_chat", payload);
        };
        if (event.isAsynchronous()) {
            // Player/world/display-name reads stay on the server thread. The
            // WebSocket send itself remains asynchronous inside WebSocketBridge.
            plugin.getServer().getScheduler().runTask(plugin, publish);
        } else {
            publish.run();
        }
    }

    @EventHandler(priority = EventPriority.MONITOR)
    public void onPlayerDeath(PlayerDeathEvent event) {
        if (!plugin.bridgeConfig().events().playerDeath()) {
            return;
        }
        Player player = event.getEntity();
        JsonObject payload = playerPayload(player);
        addRenderedMessage(payload, player, event.deathMessage(), placeholders().deathFormat());
        if (event.deathMessage() != null) {
            addLayout(payload, player, "death", event.deathMessage());
        }
        addExtraPlaceholders(payload, player);
        plugin.publish("player_death", payload);
    }

    @EventHandler(priority = EventPriority.MONITOR)
    public void onAdvancement(PlayerAdvancementDoneEvent event) {
        if (!plugin.bridgeConfig().events().advancement()) {
            return;
        }
        Component announcement = event.message();
        // Null covers recipes, hidden advancements, and advancements configured
        // not to announce in chat.
        if (announcement == null) {
            return;
        }
        JsonObject payload = playerPayload(event.getPlayer());
        payload.addProperty("advancementKey", event.getAdvancement().getKey().asString());
        addRenderedMessage(payload, event.getPlayer(), announcement, placeholders().advancementFormat());
        addLayout(payload, event.getPlayer(), "advancement", announcement);
        addExtraPlaceholders(payload, event.getPlayer());
        plugin.publish("player_advancement", payload);
    }

    private static JsonObject playerPayload(Player player) {
        JsonObject payload = new JsonObject();
        payload.addProperty("playerUuid", player.getUniqueId().toString());
        payload.addProperty("playerName", player.getName());
        payload.addProperty("playerDisplayName", PLAIN.serialize(player.displayName()));
        payload.addProperty("world", player.getWorld().getName());
        // The skin shown on this server (SkinsRestorer or online-mode profile);
        // the backend falls back to a Mojang lookup by name without it.
        String skin = SkinTextures.skinUrl(player);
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
        addMessage(payload, message, plugin.renderOutbound(player, template, message));
    }

    /**
     * message.layout = the whole line for Matrix (message-format). Older
     * backends ignore it and keep using message.plain with their own prefix.
     */
    private void addLayout(JsonObject payload, Player player, String kind, Component message) {
        JsonObject layout = plugin.renderLayout(player, kind, message);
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
        JsonObject extra = plugin.resolveExtraPlaceholders(player);
        if (extra != null) {
            payload.add("placeholders", extra);
        }
    }

    private static void addMessage(JsonObject payload, Component message) {
        if (message != null) {
            addMessage(payload, message, new MatrixBridgePlugin.OutboundText(PLAIN.serialize(message), null));
        }
    }

    // "plain" is what the backend forwards to Matrix; "componentJson" keeps the
    // original game component untouched.
    private static void addMessage(JsonObject payload, Component message, MatrixBridgePlugin.OutboundText text) {
        JsonObject serialized = new JsonObject();
        serialized.addProperty("plain", text.plain());
        if (text.html() != null) {
            serialized.addProperty("html", text.html());
        }
        serialized.addProperty("componentJson", COMPONENT_JSON.serialize(message));
        payload.add("message", serialized);
    }
}
