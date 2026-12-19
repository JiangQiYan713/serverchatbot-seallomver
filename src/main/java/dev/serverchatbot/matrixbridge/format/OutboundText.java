package dev.serverchatbot.matrixbridge.format;

/** Text forwarded to Matrix: always a clean plain fallback, plus optional Matrix HTML. */
public record OutboundText(String plain, String html) {
}
