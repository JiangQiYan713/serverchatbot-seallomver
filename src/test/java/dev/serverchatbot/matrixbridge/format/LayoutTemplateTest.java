package dev.serverchatbot.matrixbridge.format;

import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.flattener.ComponentFlattener;
import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.format.TextColor;
import org.junit.jupiter.api.Test;

import java.util.Map;
import java.util.Set;
import java.util.function.Function;

import static org.junit.jupiter.api.Assertions.assertEquals;

class LayoutTemplateTest {
    private static final ComponentFlattener FLAT = ComponentFlattener.basic();

    private static final Function<String, Component> VALUES = name -> switch (name) {
        case "avatar" -> Component.text(LayoutTemplate.AVATAR_MARKER);
        case "server" -> Component.text(LayoutTemplate.SERVER_MARKER);
        case "player" -> Component.text("Steve");
        case "message" -> Component.text("hello <b>");
        default -> null;
    };

    private static final Map<String, String> PAPI = Map.of(
            "%luckperms_prefix%", "&c[Admin]",
            "%stars%", "*vip*");

    private static Component render(String template) {
        return LayoutTemplate.render(template, VALUES, token -> {
            String value = PAPI.get(token);
            return value == null ? null : RichText.fromLegacy(value);
        });
    }

    private static String html(String template) {
        return RichText.toMatrixHtml(render(template), FLAT, Set.of());
    }

    private static String markdown(String template) {
        return RichText.toMarkdown(render(template), FLAT);
    }

    @Test
    void defaultLayoutKeepsMarkersAndEscapesMessage() {
        String template = "{avatar}[{server}]<{player}> {message}";
        assertEquals("[]<Steve> hello <b>", markdown(template));
        // Unstyled: the backend escapes the plain text itself.
        assertEquals(null, html(template));
    }

    @Test
    void legacyCodesBecomeColoursAndResetAtR() {
        assertEquals("<span data-mx-color=\"#FFAA00\">gold</span> plain", html("&6gold&r plain"));
        assertEquals("<span data-mx-color=\"#6E56CF\">hex</span>", html("&#6e56cfhex"));
        assertEquals("<span data-mx-color=\"#6E56CF\">hex</span>", html("§x§6§e§5§6§c§fhex"));
        // A colour code ends earlier formats, as in Minecraft.
        assertEquals("<b>a</b><span data-mx-color=\"#FF5555\">b</span>", html("&la&cb"));
    }

    @Test
    void boldWithoutResetLastsToTheEnd() {
        assertEquals("<b>bold</b>", html("&lbold&r"));
        assertEquals("**bold** rest", markdown("&lbold&r rest"));
        assertEquals("**bold rest**", markdown("&lbold rest"));
    }

    @Test
    void markdownWrapsPlaceholders() {
        assertEquals("<b>Steve</b>: hello &lt;b&gt;", html("**{player}**: {message}"));
        assertEquals("**Steve**: hello <b>", markdown("**{player}**: {message}"));
        assertEquals("<i>i</i> <u>u</u> <del>s</del> <span data-mx-spoiler>p</span> <code>c</code>",
                html("*i* __u__ ~~s~~ ||p|| `c`"));
        assertEquals("*i* __u__ ~~s~~ ||p|| `c`", markdown("*i* __u__ ~~s~~ ||p|| `c`"));
    }

    @Test
    void loneMarkersEscapesAndCodeStayLiteral() {
        assertEquals("2 * 3 = 6", markdown("2 * 3 = 6"));
        assertEquals("*not italic*", markdown("\\*not italic\\*"));
        assertEquals("<code>&amp;6**x**</code>", html("`&6**x**`"));
        assertEquals("{unknown} %unknown%", markdown("{unknown} %unknown%"));
    }

    @Test
    void papiValuesKeepTheirColoursToThemselvesAndNoMarkdown() {
        assertEquals("<span data-mx-color=\"#FF5555\">[Admin]</span> Steve",
                html("%luckperms_prefix% {player}"));
        // Asterisks from a PAPI value are text, not Markdown.
        assertEquals("*vip* Steve", markdown("%stars% {player}"));
        // The template's colour still applies to an uncoloured value.
        assertEquals("<span data-mx-color=\"#AAAAAA\">Steve</span>", html("&7{player}"));
    }

    @Test
    void markersAreStrippedFromUntrustedText() {
        Component dirty = Component.text("a" + LayoutTemplate.AVATAR_MARKER + "b" + LayoutTemplate.SERVER_MARKER);
        assertEquals("ab", RichText.toMarkdown(LayoutTemplate.stripMarkers(dirty), FLAT));
    }

    @Test
    void coloursCanBeDroppedButFormatsKept() {
        assertEquals("<b>x</b>", RichText.toMatrixHtml(render("&6&lx"), FLAT, Set.of(), false));
        assertEquals(TextColor.color(NamedTextColor.GOLD.value()), TextColor.color(0xFFAA00));
    }
}
