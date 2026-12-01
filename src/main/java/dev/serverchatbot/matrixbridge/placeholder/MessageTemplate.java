package dev.serverchatbot.matrixbridge.placeholder;

import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.TextComponent;

import java.util.function.Function;
import java.util.function.UnaryOperator;
import java.util.regex.Pattern;

/**
 * Renders admin-controlled outbound templates.
 *
 * <p>Only the template text is passed through the placeholder resolver. The
 * player's own text is inserted afterwards, so a player typing
 * {@code %server_ip%} in chat cannot make the server expand it.</p>
 */
public final class MessageTemplate {
    public static final String MESSAGE_TOKEN = "{message}";

    // §x§R§R§G§G§B§B (Bukkit hex), &#RRGGBB / §#RRGGBB, then single legacy codes.
    private static final Pattern LEGACY_COLOR = Pattern.compile(
            "(?i)[§&]x(?:[§&][0-9a-f]){6}|[§&]#[0-9a-f]{6}|[§&][0-9a-fk-or]");

    private MessageTemplate() {
    }

    public static String render(String template, String message, UnaryOperator<String> resolver) {
        String original = message == null ? "" : message;
        if (template == null || template.isEmpty() || template.equals(MESSAGE_TOKEN)) {
            return original;
        }
        StringBuilder result = new StringBuilder();
        int start = 0;
        while (true) {
            int index = template.indexOf(MESSAGE_TOKEN, start);
            String literal = template.substring(start, index < 0 ? template.length() : index);
            if (!literal.isEmpty()) {
                result.append(resolver.apply(literal));
            }
            if (index < 0) {
                break;
            }
            result.append(original);
            start = index + MESSAGE_TOKEN.length();
        }
        return result.toString();
    }

    /**
     * Component version of {@link #render}: literal template parts are
     * resolved and parsed (so PAPI colors survive), the message component is
     * inserted untouched.
     */
    public static Component renderComponent(String template, Component message,
                                            Function<String, Component> resolver) {
        if (template == null || template.isEmpty() || template.equals(MESSAGE_TOKEN)) {
            return message;
        }
        TextComponent.Builder result = Component.text();
        int start = 0;
        while (true) {
            int index = template.indexOf(MESSAGE_TOKEN, start);
            String literal = template.substring(start, index < 0 ? template.length() : index);
            if (!literal.isEmpty()) {
                result.append(resolver.apply(literal));
            }
            if (index < 0) {
                break;
            }
            result.append(message);
            start = index + MESSAGE_TOKEN.length();
        }
        return result.build();
    }

    public static String stripLegacyColors(String value) {
        return value == null ? "" : LEGACY_COLOR.matcher(value).replaceAll("");
    }
}
