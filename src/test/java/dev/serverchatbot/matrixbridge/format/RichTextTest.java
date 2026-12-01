package dev.serverchatbot.matrixbridge.format;

import dev.serverchatbot.matrixbridge.placeholder.MessageTemplate;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.flattener.ComponentFlattener;
import net.kyori.adventure.text.format.NamedTextColor;
import net.kyori.adventure.text.format.TextColor;
import net.kyori.adventure.text.format.TextDecoration;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import org.junit.jupiter.api.Test;

import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

class RichTextTest {
    private static final ComponentFlattener FLAT = ComponentFlattener.basic();
    private static final Set<TextColor> IGNORE_WHITE = Set.of(TextColor.color(0xFFFFFF));
    private static final PlainTextComponentSerializer PLAIN = PlainTextComponentSerializer.plainText();

    @Test
    void legacyPrefixBecomesMatrixHtml() {
        Component prefix = RichText.fromLegacy("&c&l[Admin]&r ");
        Component message = MessageTemplate.renderComponent("%p%{message}", Component.text("hi <3"),
                text -> prefix);
        assertEquals("<span data-mx-color=\"#FF5555\"><b>[Admin]</b></span> hi &lt;3",
                RichText.toMatrixHtml(message, FLAT, IGNORE_WHITE));
        assertEquals("[Admin] hi <3", PLAIN.serialize(message));
    }

    @Test
    void hexColorsAndIgnoredWhite() {
        Component text = RichText.fromLegacy("&#12ab34green§fwhite§x§a§b§c§d§e§fhex");
        assertEquals("<span data-mx-color=\"#12AB34\">green</span>white<span data-mx-color=\"#ABCDEF\">hex</span>",
                RichText.toMatrixHtml(text, FLAT, IGNORE_WHITE));
    }

    @Test
    void unstyledTextProducesNoHtml() {
        assertNull(RichText.toMatrixHtml(Component.text("plain"), FLAT, IGNORE_WHITE));
    }

    @Test
    void obfuscatedBecomesSpoilerAndNewlinesBreak() {
        Component text = Component.text("a\n").append(Component.text("secret").decorate(TextDecoration.OBFUSCATED));
        assertEquals("a<br><span data-mx-spoiler>secret</span>", RichText.toMatrixHtml(text, FLAT, IGNORE_WHITE));
    }

    @Test
    void matrixHtmlBecomesStyledComponent() {
        Component parsed = RichText.fromMatrixHtml(
                "x <b>bold <i>both</i></b><br><span data-mx-color=\"#00FF00\">g</span> &lt;tag&gt; &amp; <u>u</u>");
        assertEquals("x bold both\ng <tag> & u", PLAIN.serialize(parsed));
        Component bold = parsed.children().get(1);
        assertEquals(TextDecoration.State.TRUE, bold.decoration(TextDecoration.BOLD));
        Component both = parsed.children().get(2);
        assertEquals(TextDecoration.State.TRUE, both.decoration(TextDecoration.ITALIC));
        assertEquals(TextDecoration.State.TRUE, both.decoration(TextDecoration.BOLD));
        assertEquals(TextColor.color(0x00FF00), parsed.children().get(4).color());
    }

    @Test
    void unknownTagsAndStrayClosersAreHarmless() {
        Component parsed = RichText.fromMatrixHtml("</b><a href=\"x\">link</a><code>c</code>");
        assertEquals("linkc", PLAIN.serialize(parsed));
        assertEquals(NamedTextColor.GRAY, parsed.children().get(1).color());
    }
}
