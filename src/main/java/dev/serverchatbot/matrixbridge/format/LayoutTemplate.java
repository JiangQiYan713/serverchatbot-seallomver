package dev.serverchatbot.matrixbridge.format;

import net.kyori.adventure.key.Key;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.TextComponent;
import net.kyori.adventure.text.TextReplacementConfig;
import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.format.Style;
import net.kyori.adventure.text.format.TextColor;
import net.kyori.adventure.text.format.TextDecoration;

import java.util.ArrayList;
import java.util.EnumSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.function.Function;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Renders a {@code message-format} template into a component for Matrix.
 *
 * <p>A template mixes four things, parsed in one pass so that markup can
 * wrap placeholders ({@code **{player}**}):
 * <ul>
 *   <li>legacy codes {@code &6 &l &r &#RRGGBB &x&R&R&G&G&B&B} (and {@code §});</li>
 *   <li>Markdown {@code **bold** *italic* __underline__ ~~strike~~ ||spoiler|| `code`},
 *       with {@code \} to escape a character;</li>
 *   <li>bridge placeholders such as {@code {player}} and {@code {message}};</li>
 *   <li>PlaceholderAPI placeholders such as {@code %luckperms_prefix%}.</li>
 * </ul>
 * Inserted values (placeholders, PAPI results, the message) take the
 * template's style at that point, but their own colour codes end with them,
 * as if each value ended in {@code &r}.
 */
public final class LayoutTemplate {
    /** Replaced by the backend with the player's avatar (or nothing). */
    public static final String AVATAR_MARKER = "";
    /** Replaced by the backend with the server's display name. */
    public static final String SERVER_MARKER = "";
    /** Font key used only to mark inline code; never shown in game. */
    public static final Key CODE_FONT = Key.key("matrixbridge", "code");

    private static final Pattern LEGACY = Pattern.compile(
            "(?i)[§&]x(?:[§&][0-9a-f]){6}|[§&]#[0-9a-f]{6}|[§&][0-9a-fk-or]");
    private static final Pattern BRIDGE_PLACEHOLDER = Pattern.compile("\\{([a-z_]{1,32})}");
    private static final Pattern PAPI_PLACEHOLDER = Pattern.compile("%[^%\\s]{1,100}%");
    private static final Pattern MARKERS = Pattern.compile("[]");
    private static final String ESCAPABLE = "*_~|`{}%&§\\";
    private static final String[] MARKDOWN = {"**", "__", "~~", "||", "`", "*"};

    private LayoutTemplate() {
    }

    /**
     * @param placeholders value of {@code {name}}, or null to keep it as text
     * @param papi         value of {@code %name%}, or null to keep it as text
     */
    public static Component render(String template,
                                   Function<String, Component> placeholders,
                                   Function<String, Component> papi) {
        List<Token> tokens = pairMarkdown(tokenize(template == null ? "" : template));
        TextComponent.Builder root = Component.text();
        State state = new State();
        for (Token token : tokens) {
            switch (token.kind()) {
                case TEXT -> {
                    if (!token.text().isEmpty()) {
                        root.append(Component.text(token.text(), state.style()));
                    }
                }
                case LEGACY -> state.applyLegacy(token.text());
                case MARKDOWN -> state.toggle(token.text());
                case PLACEHOLDER, PAPI -> {
                    Component value = token.kind() == Kind.PLACEHOLDER
                            ? placeholders.apply(token.text())
                            : papi.apply(token.text());
                    if (value == null) {
                        String literal = token.kind() == Kind.PLACEHOLDER
                                ? "{" + token.text() + "}"
                                : token.text();
                        root.append(Component.text(literal, state.style()));
                    } else {
                        root.append(Component.text().style(state.style()).append(value).build());
                    }
                }
            }
        }
        return root.build();
    }

    /** Removes the internal marker characters from untrusted text (player messages). */
    public static Component stripMarkers(Component component) {
        return component.replaceText(TextReplacementConfig.builder()
                .match(MARKERS)
                .replacement("")
                .build());
    }

    // ------------------------------------------------------------------ tokens

    private enum Kind { TEXT, LEGACY, MARKDOWN, PLACEHOLDER, PAPI }

    private record Token(Kind kind, String text) {
        Token asText() {
            return switch (kind) {
                case PLACEHOLDER -> new Token(Kind.TEXT, "{" + text + "}");
                default -> new Token(Kind.TEXT, text);
            };
        }
    }

    private static List<Token> tokenize(String template) {
        List<Token> tokens = new ArrayList<>();
        StringBuilder text = new StringBuilder();
        Matcher legacy = LEGACY.matcher(template);
        Matcher bridge = BRIDGE_PLACEHOLDER.matcher(template);
        Matcher papi = PAPI_PLACEHOLDER.matcher(template);
        int i = 0;
        while (i < template.length()) {
            char c = template.charAt(i);
            if (c == '\\' && i + 1 < template.length() && ESCAPABLE.indexOf(template.charAt(i + 1)) >= 0) {
                text.append(template.charAt(i + 1));
                i += 2;
                continue;
            }
            Token token = null;
            int end = i;
            if ((c == '&' || c == '§') && legacy.region(i, template.length()).lookingAt()) {
                token = new Token(Kind.LEGACY, legacy.group());
                end = legacy.end();
            } else if (c == '{' && bridge.region(i, template.length()).lookingAt()) {
                token = new Token(Kind.PLACEHOLDER, bridge.group(1));
                end = bridge.end();
            } else if (c == '%' && papi.region(i, template.length()).lookingAt()) {
                token = new Token(Kind.PAPI, papi.group());
                end = papi.end();
            } else {
                for (String marker : MARKDOWN) {
                    if (template.startsWith(marker, i)) {
                        token = new Token(Kind.MARKDOWN, marker);
                        end = i + marker.length();
                        break;
                    }
                }
            }
            if (token == null) {
                text.append(c);
                i++;
                continue;
            }
            if (!text.isEmpty()) {
                tokens.add(new Token(Kind.TEXT, text.toString()));
                text.setLength(0);
            }
            tokens.add(token);
            i = end;
        }
        if (!text.isEmpty()) {
            tokens.add(new Token(Kind.TEXT, text.toString()));
        }
        return tokens;
    }

    /**
     * Keeps only markers that have a partner; a lone {@code *} stays text.
     * Inside {@code `code`} everything except placeholders is literal.
     */
    private static List<Token> pairMarkdown(List<Token> tokens) {
        List<Token> result = new ArrayList<>(tokens);
        int open = -1;
        for (int i = 0; i < result.size(); i++) {
            Token token = result.get(i);
            if (token.kind() == Kind.MARKDOWN && token.text().equals("`")) {
                if (open < 0) {
                    open = i;
                } else {
                    for (int j = open + 1; j < i; j++) {
                        Token inner = result.get(j);
                        if (inner.kind() == Kind.MARKDOWN || inner.kind() == Kind.LEGACY) {
                            result.set(j, inner.asText());
                        }
                    }
                    open = -1;
                }
            }
        }
        if (open >= 0) {
            result.set(open, result.get(open).asText());
        }
        for (String marker : MARKDOWN) {
            if (marker.equals("`")) {
                continue;
            }
            int pending = -1;
            for (int i = 0; i < result.size(); i++) {
                Token token = result.get(i);
                if (token.kind() == Kind.MARKDOWN && token.text().equals(marker)) {
                    pending = pending < 0 ? i : -1;
                }
            }
            if (pending >= 0) {
                result.set(pending, result.get(pending).asText());
            }
        }
        return result;
    }

    // ------------------------------------------------------------------- style

    private static final class State {
        private TextColor color;
        private final Set<TextDecoration> legacy = EnumSet.noneOf(TextDecoration.class);
        private final Set<TextDecoration> markdown = EnumSet.noneOf(TextDecoration.class);
        private boolean code;

        void applyLegacy(String token) {
            String body = token.substring(1).toLowerCase(Locale.ROOT);
            if (body.startsWith("#")) {
                setColor(TextColor.fromHexString(body));
                return;
            }
            if (body.startsWith("x")) {
                StringBuilder hex = new StringBuilder("#");
                for (int i = 2; i < body.length(); i += 2) {
                    hex.append(body.charAt(i));
                }
                setColor(TextColor.fromHexString(hex.toString()));
                return;
            }
            char code = body.charAt(0);
            switch (code) {
                case 'k' -> legacy.add(TextDecoration.OBFUSCATED);
                case 'l' -> legacy.add(TextDecoration.BOLD);
                case 'm' -> legacy.add(TextDecoration.STRIKETHROUGH);
                case 'n' -> legacy.add(TextDecoration.UNDERLINED);
                case 'o' -> legacy.add(TextDecoration.ITALIC);
                case 'r' -> {
                    color = null;
                    legacy.clear();
                }
                default -> setColor(LEGACY_COLORS[Character.digit(code, 16)]);
            }
        }

        private void setColor(TextColor value) {
            // As in Minecraft, a colour code ends the formats before it.
            color = value;
            legacy.clear();
        }

        void toggle(String marker) {
            if (marker.equals("`")) {
                code = !code;
                return;
            }
            TextDecoration decoration = switch (marker) {
                case "**" -> TextDecoration.BOLD;
                case "*" -> TextDecoration.ITALIC;
                case "__" -> TextDecoration.UNDERLINED;
                case "~~" -> TextDecoration.STRIKETHROUGH;
                default -> TextDecoration.OBFUSCATED; // || spoiler
            };
            if (!markdown.remove(decoration)) {
                markdown.add(decoration);
            }
        }

        Style style() {
            Style.Builder builder = Style.style();
            if (color != null) {
                builder.color(color);
            }
            for (TextDecoration decoration : TextDecoration.values()) {
                if (legacy.contains(decoration) || markdown.contains(decoration)) {
                    builder.decoration(decoration, true);
                }
            }
            if (code) {
                builder.font(CODE_FONT);
            }
            return builder.build();
        }
    }

    /** &0 – &f as Minecraft draws them. */
    private static final TextColor[] LEGACY_COLORS = {
            NamedTextColor.BLACK, NamedTextColor.DARK_BLUE, NamedTextColor.DARK_GREEN,
            NamedTextColor.DARK_AQUA, NamedTextColor.DARK_RED, NamedTextColor.DARK_PURPLE,
            NamedTextColor.GOLD, NamedTextColor.GRAY, NamedTextColor.DARK_GRAY,
            NamedTextColor.BLUE, NamedTextColor.GREEN, NamedTextColor.AQUA,
            NamedTextColor.RED, NamedTextColor.LIGHT_PURPLE, NamedTextColor.YELLOW,
            NamedTextColor.WHITE,
    };
}
