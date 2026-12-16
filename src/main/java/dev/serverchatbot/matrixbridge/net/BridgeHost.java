package dev.serverchatbot.matrixbridge.net;

import com.google.gson.JsonObject;

import java.util.logging.Logger;

/** The plugin {@link WebSocketBridge} works for: the Paper plugin or the BungeeCord proxy plugin (2.6.0). */
public interface BridgeHost {
    Logger getLogger();

    /** Adds this platform's fields to hello: versions, features, integrations, … (I/O thread). */
    void fillHello(JsonObject hello);

    /** Adds the fields of the server_stopping notice (versions, uptime, online count). */
    void fillStopping(JsonObject payload);
}
