package dev.serverchatbot.matrixbridge.bridge;

import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.config.BridgeConfig;
import dev.serverchatbot.matrixbridge.format.RichText;
import dev.serverchatbot.matrixbridge.protocol.MatrixInboundMessage;
import dev.serverchatbot.matrixbridge.protocol.RelayInboundMessage;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.minimessage.MiniMessage;
import net.kyori.adventure.text.minimessage.tag.resolver.Placeholder;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import org.bukkit.entity.Player;

/**
 * Matrix → game and other server → game: renders inbound.format / relay.format
 * and shows the line to every player (or only bound ones, see BridgePolicy).
 * Called on the bridge I/O thread; broadcasting happens on the server thread.
 */
public final class InboundMessages {
    private static final MiniMessage MINI_MESSAGE = MiniMessage.miniMessage();
    private static final PlainTextComponentSerializer PLAIN = PlainTextComponentSerializer.plainText();

    private final MatrixBridgePlugin plugin;

    public InboundMessages(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    public void acceptMatrix(MatrixInboundMessage message) {
        BridgeConfig config = plugin.bridgeConfig();
        String body = truncate(message.body(), config.maxInboundMessageLength());
        // Styled text only when it fits; an over-long message falls back to the truncated plain body.
        Component styledBody = null;
        if (config.formatting().matrixToMinecraft() && message.formattedBody() != null
                && body.equals(message.body())) {
            try {
                styledBody = RichText.fromMatrixHtml(message.formattedBody());
                String styledPlain = PLAIN.serialize(styledBody);
                if (styledPlain.codePointCount(0, styledPlain.length()) > config.maxInboundMessageLength()) {
                    styledBody = null;
                }
            } catch (RuntimeException exception) {
                plugin.getLogger().warning("Matrix 富文本解析失败，改用纯文本: " + exception);
                styledBody = null;
            }
        }
        Component rendered;
        try {
            rendered = MINI_MESSAGE.deserialize(
                    config.inboundFormat(),
                    Placeholder.unparsed("sender", message.senderDisplayName()),
                    styledBody != null
                            ? Placeholder.component("message", styledBody)
                            : Placeholder.unparsed("message", body),
                    Placeholder.unparsed("room", message.roomId())
            );
        } catch (RuntimeException exception) {
            plugin.getLogger().warning("inbound.format 无法解析，消息未广播: " + exception.getMessage());
            return;
        }
        plugin.getServer().getScheduler().runTask(plugin, () -> {
            broadcast(rendered);
            if (config.logInboundToConsole()) {
                plugin.getLogger().info("[Matrix] " + message.senderDisplayName() + ": " + body);
            }
        });
    }

    public void acceptRelay(RelayInboundMessage message) {
        BridgeConfig config = plugin.bridgeConfig();
        String body = truncate(message.body(), config.maxInboundMessageLength());
        Component rendered;
        try {
            rendered = MINI_MESSAGE.deserialize(
                    config.relayFormat(),
                    Placeholder.unparsed("server", message.sourceDisplayName()),
                    Placeholder.unparsed("server-id", message.sourceServerId()),
                    Placeholder.unparsed("author", message.authorDisplayName()),
                    Placeholder.unparsed("author-id", message.authorId()),
                    Placeholder.unparsed("message", body),
                    Placeholder.unparsed("route", message.route())
            );
        } catch (RuntimeException exception) {
            plugin.getLogger().warning("relay.format 无法解析，消息未广播: " + exception.getMessage());
            return;
        }
        plugin.getServer().getScheduler().runTask(plugin, () -> {
            broadcast(rendered);
            if (config.logRelayToConsole()) {
                plugin.getLogger().info("[" + message.sourceDisplayName() + "]<"
                        + message.authorDisplayName() + "> " + body);
            }
        });
    }

    /** Every player, or only bound ones when the backend says so; always the console. */
    private void broadcast(Component message) {
        if (plugin.policy().unboundReceiveMessages()) {
            plugin.platform().broadcast(message);
            return;
        }
        for (Player player : plugin.getServer().getOnlinePlayers()) {
            java.util.Optional<String> binding = plugin.bindingCache().cached(player.getName());
            if (binding != null && binding.isPresent()) {
                plugin.tell(player, message);
            }
        }
        plugin.tell(plugin.getServer().getConsoleSender(), message);
    }

    static String truncate(String value, int maxCodePoints) {
        if (value.codePointCount(0, value.length()) <= maxCodePoints) {
            return value;
        }
        int end = value.offsetByCodePoints(0, maxCodePoints);
        return value.substring(0, end) + "…";
    }
}
