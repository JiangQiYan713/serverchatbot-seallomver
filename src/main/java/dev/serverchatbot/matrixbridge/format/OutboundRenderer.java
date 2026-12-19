package dev.serverchatbot.matrixbridge.format;

import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.config.BridgeConfig;
import dev.serverchatbot.matrixbridge.placeholder.MessageTemplate;
import dev.serverchatbot.matrixbridge.placeholder.PlaceholderResolver;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import org.bukkit.entity.Player;

/**
 * Game → Matrix rendering: chat / join / quit / death texts with the
 * placeholderapi.* templates, and the message-format layout (the whole line
 * as Matrix shows it). Must run on the server thread: many PAPI expansions
 * read world state.
 */
public final class OutboundRenderer {
    private static final PlainTextComponentSerializer PLAIN = PlainTextComponentSerializer.plainText();

    private final MatrixBridgePlugin plugin;

    public OutboundRenderer(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    /** Applies a placeholderapi.*-format template to an outbound message and renders it for Matrix. */
    public OutboundText render(Player player, String template, Component message) {
        Component rendered = message;
        PlaceholderResolver resolver = plugin.placeholders().resolver();
        BridgeConfig config = plugin.bridgeConfig();
        if (config.placeholders().enabled() && resolver.available()) {
            try {
                rendered = MessageTemplate.renderComponent(template, message,
                        text -> RichText.fromLegacy(resolver.resolve(player, text)));
            } catch (RuntimeException exception) {
                plugin.getLogger().warning("PlaceholderAPI 解析失败，已发送原始消息: " + exception);
                rendered = message;
            }
        }
        String plain = PLAIN.serialize(rendered);
        if (plain.isBlank()) {
            rendered = message;
            plain = PLAIN.serialize(message);
        }
        String html = null;
        if (config.formatting().minecraftToMatrix()) {
            try {
                html = RichText.toMatrixHtml(rendered, plugin.platform().flattener(), config.formatting().ignoredColors());
            } catch (RuntimeException exception) {
                plugin.getLogger().warning("富文本转换失败，仅发送纯文本: " + exception);
            }
        }
        return new OutboundText(plain, html);
    }

    /** Raw message (bot commands) without template. */
    public OutboundText plain(Component message) {
        return new OutboundText(PLAIN.serialize(message), null);
    }

    /**
     * Renders a message-format template into {@code message.layout}. Returns
     * null when the layout is disabled or the template is empty, so the
     * backend uses its default.
     */
    public JsonObject layout(Player player, String kind, Component message) {
        BridgeConfig config = plugin.bridgeConfig();
        if (!config.layout().enabled()) {
            return null;
        }
        String template = config.layout().template(kind);
        if (template.isBlank()) {
            return null;
        }
        PlaceholderResolver resolver = plugin.placeholders().resolver();
        boolean papi = config.placeholders().enabled() && resolver.available();
        Component safeMessage = message == null ? Component.empty() : LayoutTemplate.stripMarkers(message);
        Component rendered;
        try {
            rendered = LayoutTemplate.render(template, name -> switch (name) {
                case "avatar" -> Component.text(LayoutTemplate.AVATAR_MARKER);
                case "server" -> Component.text(LayoutTemplate.SERVER_MARKER);
                case "message" -> safeMessage;
                case "player" -> Component.text(player.getName());
                case "displayname" -> LayoutTemplate.stripMarkers(plugin.platform().displayName(player));
                case "uuid" -> Component.text(player.getUniqueId().toString());
                case "world" -> Component.text(player.getWorld().getName());
                case "online" -> Component.text(plugin.getServer().getOnlinePlayers().size());
                case "max_players" -> Component.text(plugin.getServer().getMaxPlayers());
                default -> null;
            }, token -> {
                if (!papi) {
                    return null;
                }
                String value = resolver.resolve(player, token);
                // An unknown placeholder comes back unchanged; keep it as text.
                return value == null || value.equals(token)
                        ? null
                        : LayoutTemplate.stripMarkers(RichText.fromLegacy(value));
            });
        } catch (RuntimeException exception) {
            plugin.getLogger().warning("message-format." + kind + " 渲染失败，使用后台默认格式: " + exception);
            return null;
        }
        JsonObject layout = new JsonObject();
        layout.addProperty("plain", RichText.toMarkdown(rendered, plugin.platform().flattener()));
        try {
            String html = RichText.toMatrixHtml(rendered, plugin.platform().flattener(),
                    config.formatting().ignoredColors(), config.formatting().minecraftToMatrix());
            if (html != null) {
                layout.addProperty("html", html);
            }
        } catch (RuntimeException exception) {
            plugin.getLogger().warning("富文本转换失败，仅发送纯文本: " + exception);
        }
        return layout;
    }
}
