package dev.serverchatbot.matrixbridge.placeholder;

import org.junit.jupiter.api.Test;

import java.util.function.UnaryOperator;

import static org.junit.jupiter.api.Assertions.assertEquals;

class MessageTemplateTest {
    private static final UnaryOperator<String> FAKE_PAPI =
            text -> text.replace("%player_level%", "30").replace("%server_ip%", "10.0.0.1");

    @Test
    void defaultTemplateReturnsMessageUnchanged() {
        assertEquals("hi %server_ip%", MessageTemplate.render("{message}", "hi %server_ip%", FAKE_PAPI));
    }

    @Test
    void resolvesTemplateButNotPlayerText() {
        assertEquals("[Lv.30] my ip? %server_ip%",
                MessageTemplate.render("[Lv.%player_level%] {message}", "my ip? %server_ip%", FAKE_PAPI));
    }

    @Test
    void supportsRepeatedAndMissingMessageToken() {
        assertEquals("a|30|a", MessageTemplate.render("{message}|%player_level%|{message}", "a", FAKE_PAPI));
        assertEquals("Lv30", MessageTemplate.render("Lv%player_level%", "ignored", FAKE_PAPI));
    }

    @Test
    void stripsLegacyAndHexColors() {
        assertEquals("[Admin] Steve", MessageTemplate.stripLegacyColors(
                "§c[&lAdmin&r] &#ff00aaSte§x§1§2§3§4§5§6ve"));
    }
}
