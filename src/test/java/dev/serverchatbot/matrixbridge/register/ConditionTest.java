package dev.serverchatbot.matrixbridge.register;

import org.junit.jupiter.api.Test;

import java.util.Map;
import java.util.function.Function;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class ConditionTest {
    private static final Function<String, String> PLAYER = Map.of(
            "%player_level%", "60",
            "%player_gamemode%", "SURVIVAL",
            "%vault_eco_balance%", "1,234.5",
            "%luckperms_in_group_vip%", "yes"
    )::get;

    private static boolean test(String expression) {
        return Condition.parse(expression).test(PLAYER);
    }

    @Test
    void comparesNumbersAndText() {
        assertTrue(test("%player_level% > 50"));
        assertTrue(test("%player_level% >= 60"));
        assertFalse(test("%player_level% < 60"));
        assertTrue(test("%vault_eco_balance% > 1000"));
        assertTrue(test("%player_gamemode% == survival"));
        assertTrue(test("%player_gamemode% != \"CREATIVE\""));
        assertFalse(test("%player_gamemode% > 3"));
    }

    @Test
    void combinesWithAndOrNotAndBrackets() {
        assertTrue(test("%player_level% > 50 and not %player_gamemode% == CREATIVE"));
        assertTrue(test("%player_level% > 100 || %luckperms_in_group_vip%"));
        assertFalse(test("!(%player_level% > 50)"));
        assertTrue(test("(%player_level% > 100 or %player_level% == 60) && %luckperms_in_group_vip% == yes"));
        assertTrue(test(""));
    }

    @Test
    void unknownPlaceholdersNeverPassNumericChecks() {
        assertFalse(test("%unknown_thing% > 0"));
        assertFalse(test("%unknown_thing%"));
    }

    @Test
    void rejectsBrokenExpressions() {
        assertThrows(IllegalArgumentException.class, () -> Condition.parse("%player_level% >"));
        assertThrows(IllegalArgumentException.class, () -> Condition.parse("(%player_level% > 1"));
        assertThrows(IllegalArgumentException.class, () -> Condition.parse("%player_level"));
        assertThrows(IllegalArgumentException.class, () -> Condition.parse("a & b"));
        assertThrows(IllegalArgumentException.class, () -> Condition.parse("1 > 2 3"));
    }
}
