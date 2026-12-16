package dev.serverchatbot.matrixbridge.proxy;

import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class NetworkLayoutTest {
    @Test
    void priorityAndAuthServers() {
        NetworkLayout layout = new NetworkLayout(List.of("lobby", "survival"), true, false, Set.of("Lobby"));
        assertEquals(0, layout.priority("LOBBY"));
        assertEquals(1, layout.priority("survival"));
        assertEquals(-1, layout.priority("creative"));
        assertTrue(layout.authServer("lobby"));
        assertFalse(layout.authServer("survival"));
    }

    @Test
    void allServersOrNoAuthMeBungee() {
        assertTrue(new NetworkLayout(List.of(), true, true, Set.of()).authServer("any"));
        assertNull(new NetworkLayout(List.of(), false, false, Set.of("lobby")).authServer("lobby"));
        assertEquals(new NetworkLayout(List.of("a"), true, false, Set.of("x")),
                new NetworkLayout(List.of("a"), true, false, Set.of("X")));
    }
}
