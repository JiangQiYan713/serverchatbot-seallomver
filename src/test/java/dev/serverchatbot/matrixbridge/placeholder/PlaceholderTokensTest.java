package dev.serverchatbot.matrixbridge.placeholder;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertEquals;

class PlaceholderTokensTest {
    @Test
    void unknownFailingAndNullPlaceholdersKeepTheirText() {
        String result = PlaceholderTokens.resolveEach(
                "[%vault_prefix%] %bad_one% %throws% %player_level% 100% done",
                token -> switch (token) {
                    case "%vault_prefix%" -> "VIP";
                    case "%throws%" -> throw new IllegalStateException("broken expansion");
                    case "%player_level%" -> "42";
                    default -> null;
                });
        assertEquals("[VIP] %bad_one% %throws% 42 100% done", result);
    }

    @Test
    void textWithoutPlaceholdersIsUntouched() {
        assertEquals("50% off, %unterminated", PlaceholderTokens.resolveEach(
                "50% off, %unterminated", token -> "X"));
    }
}
