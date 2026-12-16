package dev.serverchatbot.matrixbridge.net;

import java.net.URI;
import java.time.Duration;
import java.util.Map;

/**
 * What {@link WebSocketBridge} needs to connect: the same on a Paper server
 * (from config.yml's bridge section) and on a BungeeCord proxy (2.6.0).
 * Free of Bukkit classes so the proxy edition can load it.
 */
public record ConnectionSettings(
        URI url,
        String serverId,
        String serverName,
        String relayGroup,
        int gamePort,
        String token,
        Duration connectTimeout,
        Duration reconnectInitial,
        Duration reconnectMax,
        int maxPendingEvents,
        Map<String, String> rooms,
        Watchdog watchdog
) {
    /** Silent reconnects after a dead line; slow retries after many failures. */
    public record Watchdog(boolean enabled, Duration idleTimeout, Duration pingInterval, int fastRetryAttempts,
                           Duration slowRetry) {
    }
}
