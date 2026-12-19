package dev.serverchatbot.matrixbridge.social;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.format.RichText;
import dev.serverchatbot.matrixbridge.web.Players;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import org.bukkit.Bukkit;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.EventPriority;
import org.bukkit.event.Listener;
import org.bukkit.event.player.PlayerCommandPreprocessEvent;

import java.util.Locale;
import java.util.Set;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * module_social (backend) ⇄ this server, 2.1.0+:
 * <ul>
 *   <li>{@code social.enable {chat, whisper, join}}: from then on (until the
 *       connection drops) chat lines, whispers between players and joins are
 *       sent as {@code social_chat}, {@code social_whisper}, {@code social_join}
 *       (best effort, independent of the Matrix bridge settings);</li>
 *   <li>{@code social.say {format, name, html|text}}: a public-channel line from
 *       the website for everyone on this server ({@code format} like
 *       {@code &8[web]{player_name}: &r{msg}}; older backends send {@code prefix});</li>
 *   <li>{@code social.tell {to, from, text, prefix}}: a private message from the
 *       website to an online player ({@code delivered}).</li>
 * </ul>
 */
public final class Social implements Listener {
    private static final PlainTextComponentSerializer PLAIN = PlainTextComponentSerializer.plainText();
    /** Whisper commands of vanilla, EssentialsX, CMI and similar plugins. */
    private static final Set<String> WHISPER = Set.of(
            "msg", "tell", "w", "whisper", "m", "t", "pm", "dm", "emsg", "etell", "ewhisper", "epm", "cmi:msg");
    private static final int MAX_TEXT = 1000;

    private final MatrixBridgePlugin plugin;
    private final AtomicBoolean registered = new AtomicBoolean();
    private volatile boolean chat;
    private volatile boolean whisper;
    private volatile boolean join;

    public Social(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    /** The bridge reconnected: the backend asks again with social.enable. */
    public void reset() {
        chat = false;
        whisper = false;
        join = false;
    }

    public JsonObject enable(JsonObject data) {
        chat = flag(data, "chat");
        whisper = flag(data, "whisper");
        join = flag(data, "join");
        if (whisper && registered.compareAndSet(false, true)) {
            Bukkit.getPluginManager().registerEvents(this, plugin);
        }
        JsonObject result = new JsonObject();
        JsonArray online = new JsonArray();
        for (Player player : Bukkit.getOnlinePlayers()) {
            online.add(player.getName());
        }
        result.add("online", online);
        return result;
    }

    private static boolean flag(JsonObject data, String key) {
        return data.has(key) && data.get(key).isJsonPrimitive() && data.get(key).getAsBoolean();
    }

    // ---------------------------------------------------------------- server → backend

    public boolean wantsChat() {
        return chat;
    }

    /** Server thread. {@code line}: the chat line as rendered by the bridge's chat format. */
    public void chat(Player player, Component message, dev.serverchatbot.matrixbridge.format.OutboundText line) {
        if (!chat) {
            return;
        }
        JsonObject payload = player(player);
        payload.addProperty("text", cut(PLAIN.serialize(message)));
        payload.addProperty("line", cut(line.plain()));
        if (line.html() != null) {
            payload.addProperty("html", cut(line.html()));
        }
        plugin.sendControlMessage("social_chat", payload);
    }

    public void joined(Player player) {
        if (!join) {
            return;
        }
        plugin.sendControlMessage("social_join", player(player));
    }

    @EventHandler(priority = EventPriority.MONITOR, ignoreCancelled = true)
    public void onCommand(PlayerCommandPreprocessEvent event) {
        if (!whisper) {
            return;
        }
        String[] words = event.getMessage().substring(1).split("\\s+", 3);
        if (words.length < 3 || !WHISPER.contains(words[0].toLowerCase(Locale.ROOT).replace("minecraft:", "").replace("essentials:", ""))) {
            return;
        }
        Player target = Bukkit.getPlayerExact(words[1]);
        if (target == null || target.equals(event.getPlayer())) {
            return;
        }
        JsonObject payload = player(event.getPlayer());
        payload.addProperty("to", target.getName());
        payload.addProperty("text", cut(words[2]));
        plugin.sendControlMessage("social_whisper", payload);
    }

    private JsonObject player(Player player) {
        JsonObject payload = new JsonObject();
        payload.addProperty("player", player.getName());
        payload.addProperty("uuid", player.getUniqueId().toString());
        String skin = plugin.platform().skinUrl(player);
        if (skin != null) {
            payload.addProperty("skinTexture", skin);
        }
        return payload;
    }

    private static String cut(String text) {
        return text == null ? "" : text.length() > MAX_TEXT * 4 ? text.substring(0, MAX_TEXT * 4) : text;
    }

    // ---------------------------------------------------------------- backend → server

    /**
     * Server thread. {@code format} (2.2.0): e.g. {@code &8[web]{player_name}: &r{msg}} with & or § codes;
     * the message (rich text from the website) replaces {msg}. Without it: prefix + name + ": " + message.
     */
    public JsonObject say(JsonObject data) {
        String format = Players.string(data, "format");
        String name = Players.string(data, "name");
        Component line;
        int at = format.indexOf("{msg}");
        if (at >= 0) {
            line = RichText.fromLegacy(format.substring(0, at).replace("{player_name}", name))
                    .append(body(data))
                    .append(RichText.fromLegacy(format.substring(at + 5).replace("{player_name}", name)));
        } else {
            line = RichText.fromLegacy(Players.string(data, "prefix"))
                    .append(Component.text(name, NamedTextColor.AQUA))
                    .append(Component.text(": ", NamedTextColor.GRAY))
                    .append(body(data));
        }
        int count = 0;
        for (Player player : Bukkit.getOnlinePlayers()) {
            plugin.platform().send(player, line);
            count++;
        }
        plugin.platform().send(Bukkit.getConsoleSender(), line);
        JsonObject result = new JsonObject();
        result.addProperty("players", count);
        return result;
    }

    /** Server thread. */
    public JsonObject tell(JsonObject data) {
        Player target = Bukkit.getPlayerExact(Players.string(data, "to"));
        JsonObject result = new JsonObject();
        result.addProperty("delivered", target != null);
        if (target != null) {
            Component line = RichText.fromLegacy(Players.string(data, "prefix"))
                    .append(Component.text(Players.string(data, "from"), NamedTextColor.LIGHT_PURPLE))
                    .append(Component.text(" → 你: ", NamedTextColor.GRAY))
                    .append(body(data));
            plugin.platform().send(target, line);
        }
        return result;
    }

    private static Component body(JsonObject data) {
        String html = Players.string(data, "html");
        if (!html.isBlank()) {
            return RichText.fromMatrixHtml(html);
        }
        return Component.text(Players.string(data, "text"), NamedTextColor.WHITE);
    }
}
