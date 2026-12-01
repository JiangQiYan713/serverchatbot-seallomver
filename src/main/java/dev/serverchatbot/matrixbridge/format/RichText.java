package dev.serverchatbot.matrixbridge.format;

import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.TextComponent;
import net.kyori.adventure.text.flattener.ComponentFlattener;
import net.kyori.adventure.text.flattener.FlattenerListener;
import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.format.Style;
import net.kyori.adventure.text.format.TextColor;
import net.kyori.adventure.text.format.TextDecoration;
import net.kyori.adventure.text.serializer.legacy.LegacyComponentSerializer;
import org.jetbrains.annotations.NotNull;

import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Converts between Minecraft styles and the small Matrix HTML subset shared
 * with the backend: {@code b i u del code br span[data-mx-color|data-mx-spoiler]}.
 */
public final class RichText {
    private static final LegacyComponentSerializer LEGACY = LegacyComponentSerializer.builder()
            .character(LegacyComponentSerializer.SECTION_CHAR)
            .hexColors()
            .useUnusualXRepeatedCharacterHexFormat()
            .build();
    private static final Pattern AMPERSAND_CODE = Pattern.compile("(?i)&(?=[0-9a-fk-orx#])");
    private static final Pattern HEX = Pattern.compile("#[0-9a-fA-F]{6}");
    private static final Pattern TAG = Pattern.compile("<(/?)([a-zA-Z]+)([^>]*)>");
    private static final Pattern COLOR_ATTR = Pattern.compile("data-mx-color=\"(#[0-9a-fA-F]{6})\"");
    private static final Pattern ENTITY = Pattern.compile("&(#\\d{1,7}|#x[0-9a-fA-F]{1,6}|amp|lt|gt|quot|apos|nbsp);");

    private RichText() {
    }

    /** Parses PlaceholderAPI output that may use § or & legacy codes, including hex forms. */
    public static Component fromLegacy(String text) {
        if (text == null || text.isEmpty()) {
            return Component.empty();
        }
        return LEGACY.deserialize(AMPERSAND_CODE.matcher(text).replaceAll("§"));
    }

    // ---------------------------------------------------------------- MC -> Matrix

    /**
     * Renders a component as Matrix HTML, or returns null when it carries no
     * visible styling (the backend then sends plain text only).
     *
     * @param ignoredColors colors left out because they read badly in Matrix
     *                      clients (white text on a light theme, for example)
     */
    public static String toMatrixHtml(Component component, ComponentFlattener flattener, Set<TextColor> ignoredColors) {
        return toMatrixHtml(component, flattener, ignoredColors, true);
    }

    /** @param colors false drops every colour but keeps bold, italic and so on */
    public static String toMatrixHtml(Component component, ComponentFlattener flattener,
                                      Set<TextColor> ignoredColors, boolean colors) {
        List<Segment> segments = segments(component, flattener, ignoredColors, colors);
        boolean styled = false;
        StringBuilder html = new StringBuilder();
        Format open = Format.NONE;
        StringBuilder run = new StringBuilder();
        for (Segment segment : segments) {
            if (!segment.format().equals(open)) {
                appendRun(html, open, run);
                open = segment.format();
                run.setLength(0);
            }
            styled |= !segment.format().equals(Format.NONE);
            run.append(segment.text());
        }
        appendRun(html, open, run);
        return styled ? html.toString() : null;
    }

    /**
     * Plain-text fallback for Matrix {@code body}: bold, italic, underline,
     * strikethrough, spoiler and code as Markdown; colours are dropped.
     */
    public static String toMarkdown(Component component, ComponentFlattener flattener) {
        StringBuilder result = new StringBuilder();
        List<String> open = List.of();
        StringBuilder run = new StringBuilder();
        for (Segment segment : segments(component, flattener, Set.of(), false)) {
            List<String> markers = segment.format().markdown();
            if (!markers.equals(open)) {
                appendMarkdown(result, open, run);
                open = markers;
                run.setLength(0);
            }
            run.append(segment.text());
        }
        appendMarkdown(result, open, run);
        return result.toString();
    }

    private static void appendMarkdown(StringBuilder result, List<String> markers, CharSequence text) {
        if (text.isEmpty()) {
            return;
        }
        markers.forEach(result::append);
        result.append(text);
        for (int i = markers.size() - 1; i >= 0; i--) {
            result.append(markers.get(i));
        }
    }

    private static List<Segment> segments(Component component, ComponentFlattener flattener,
                                          Set<TextColor> ignoredColors, boolean colors) {
        List<Segment> segments = new ArrayList<>();
        Deque<Style> styles = new ArrayDeque<>();
        styles.push(Style.empty());
        flattener.flatten(component, new FlattenerListener() {
            @Override
            public void pushStyle(@NotNull Style style) {
                // Child values win; missing values are inherited from the parent.
                styles.push(style.merge(styles.peek(), Style.Merge.Strategy.IF_ABSENT_ON_TARGET));
            }

            @Override
            public void component(@NotNull String text) {
                if (!text.isEmpty()) {
                    segments.add(new Segment(Format.of(styles.peek(), ignoredColors, colors), text));
                }
            }

            @Override
            public void popStyle(@NotNull Style style) {
                if (styles.size() > 1) {
                    styles.pop();
                }
            }
        });
        return segments;
    }

    private static void appendRun(StringBuilder html, Format format, CharSequence text) {
        if (text.isEmpty()) {
            return;
        }
        List<String> closing = new ArrayList<>();
        if (format.color() != null) {
            html.append("<span data-mx-color=\"").append(format.color()).append("\">");
            closing.add("</span>");
        }
        if (format.spoiler()) {
            html.append("<span data-mx-spoiler>");
            closing.add("</span>");
        }
        for (String tag : format.tags()) {
            html.append('<').append(tag).append('>');
            closing.add("</" + tag + ">");
        }
        html.append(escape(text.toString()).replace("\n", "<br>"));
        for (int i = closing.size() - 1; i >= 0; i--) {
            html.append(closing.get(i));
        }
    }

    static String escape(String text) {
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;");
    }

    private record Segment(Format format, String text) {
    }

    private record Format(String color, boolean spoiler, List<String> tags) {
        static final Format NONE = new Format(null, false, List.of());

        static Format of(Style style, Set<TextColor> ignoredColors, boolean colors) {
            TextColor color = style.color();
            String hex = !colors || color == null || ignoredColors.contains(TextColor.color(color.value()))
                    ? null
                    : color.asHexString().toUpperCase(Locale.ROOT);
            List<String> tags = new ArrayList<>(4);
            if (style.decoration(TextDecoration.BOLD) == TextDecoration.State.TRUE) {
                tags.add("b");
            }
            if (style.decoration(TextDecoration.ITALIC) == TextDecoration.State.TRUE) {
                tags.add("i");
            }
            if (style.decoration(TextDecoration.UNDERLINED) == TextDecoration.State.TRUE) {
                tags.add("u");
            }
            if (style.decoration(TextDecoration.STRIKETHROUGH) == TextDecoration.State.TRUE) {
                tags.add("del");
            }
            if (LayoutTemplate.CODE_FONT.equals(style.font())) {
                tags.add("code");
            }
            boolean spoiler = style.decoration(TextDecoration.OBFUSCATED) == TextDecoration.State.TRUE;
            return new Format(hex, spoiler, List.copyOf(tags));
        }

        List<String> markdown() {
            List<String> markers = new ArrayList<>(6);
            for (String tag : tags) {
                markers.add(switch (tag) {
                    case "b" -> "**";
                    case "i" -> "*";
                    case "u" -> "__";
                    case "del" -> "~~";
                    default -> "`";
                });
            }
            if (spoiler) {
                markers.add("||");
            }
            return List.copyOf(markers);
        }
    }

    // ---------------------------------------------------------------- Matrix -> MC

    /**
     * Parses the sanitised Matrix HTML subset into a component. Unknown tags
     * are ignored and their text kept; no click or hover actions are created,
     * so Matrix users cannot inject commands or links.
     */
    public static Component fromMatrixHtml(String html) {
        TextComponent.Builder root = Component.text();
        Deque<Style> styles = new ArrayDeque<>();
        Deque<String> open = new ArrayDeque<>();
        styles.push(Style.empty());
        Matcher matcher = TAG.matcher(html);
        int cursor = 0;
        while (matcher.find()) {
            appendText(root, html.substring(cursor, matcher.start()), styles.peek());
            cursor = matcher.end();
            String name = matcher.group(2).toLowerCase(Locale.ROOT);
            boolean closing = !matcher.group(1).isEmpty();
            if (name.equals("br")) {
                root.append(Component.newline());
                continue;
            }
            if (closing) {
                if (open.contains(name)) {
                    while (!open.isEmpty()) {
                        styles.pop();
                        if (open.pop().equals(name)) {
                            break;
                        }
                    }
                }
                continue;
            }
            Style next = apply(styles.peek(), name, matcher.group(3));
            if (next != null) {
                styles.push(next);
                open.push(name);
            }
        }
        appendText(root, html.substring(cursor), styles.peek());
        return root.build();
    }

    private static Style apply(Style base, String tag, String attributes) {
        return switch (tag) {
            case "b", "strong" -> base.decoration(TextDecoration.BOLD, true);
            case "i", "em" -> base.decoration(TextDecoration.ITALIC, true);
            case "u" -> base.decoration(TextDecoration.UNDERLINED, true);
            case "del", "s", "strike" -> base.decoration(TextDecoration.STRIKETHROUGH, true);
            case "code" -> base.color(NamedTextColor.GRAY);
            case "span", "font" -> {
                Style style = base;
                Matcher color = COLOR_ATTR.matcher(attributes);
                if (color.find() && HEX.matcher(color.group(1)).matches()) {
                    style = style.color(TextColor.fromHexString(color.group(1)));
                }
                if (attributes.contains("data-mx-spoiler")) {
                    style = style.color(NamedTextColor.DARK_GRAY);
                }
                yield style;
            }
            default -> null;
        };
    }

    private static void appendText(TextComponent.Builder root, String raw, Style style) {
        if (raw.isEmpty()) {
            return;
        }
        root.append(Component.text(unescape(raw), style));
    }

    static String unescape(String text) {
        Matcher matcher = ENTITY.matcher(text);
        StringBuilder result = new StringBuilder();
        while (matcher.find()) {
            String entity = matcher.group(1);
            String replacement = switch (entity) {
                case "amp" -> "&";
                case "lt" -> "<";
                case "gt" -> ">";
                case "quot" -> "\"";
                case "apos" -> "'";
                case "nbsp" -> " ";
                default -> {
                    int codePoint = entity.startsWith("#x") || entity.startsWith("#X")
                            ? Integer.parseInt(entity.substring(2), 16)
                            : Integer.parseInt(entity.substring(1));
                    yield Character.isValidCodePoint(codePoint) && codePoint >= 0x20
                            ? new String(Character.toChars(codePoint))
                            : "";
                }
            };
            matcher.appendReplacement(result, Matcher.quoteReplacement(replacement));
        }
        matcher.appendTail(result);
        return result.toString();
    }
}
