package dev.serverchatbot.matrixbridge.proxy;

import org.junit.jupiter.api.Test;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class PingChangeTest {
    @Test
    void aBigChangeOfThePingIsSentAgain() {
        assertTrue(ProxyBridgePlugin.pingChanged(12566, 8));    // the slow first ping is replaced
        assertFalse(ProxyBridgePlugin.pingChanged(8, 12));       // small jitter is not
        assertFalse(ProxyBridgePlugin.pingChanged(400, 460));    // 60 ms but only 13 %
        assertTrue(ProxyBridgePlugin.pingChanged(20, 120));
    }
}
