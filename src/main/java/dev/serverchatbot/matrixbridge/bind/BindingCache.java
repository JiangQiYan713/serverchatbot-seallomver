package dev.serverchatbot.matrixbridge.bind;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;
import java.util.function.Predicate;

/**
 * Which Matrix account each Minecraft name is bound to, as last reported by
 * the backend. Feeds %matrixbridge_bind_id% without blocking: a miss returns
 * nothing and asks the backend in the background.
 */
public final class BindingCache {
    private static final long TTL_NANOS = TimeUnit.MINUTES.toNanos(5);
    private static final long RETRY_NANOS = TimeUnit.SECONDS.toNanos(30);

    private record Entry(String matrixId, long fetchedAt) {
    }

    private final Map<String, Entry> entries = new ConcurrentHashMap<>();
    private final Map<String, Long> requestedAt = new ConcurrentHashMap<>();
    private final Map<String, List<CompletableFuture<Optional<String>>>> waiters = new ConcurrentHashMap<>();
    /** Sends binding_query for these names; false when the backend is offline. */
    private final Predicate<List<String>> requester;

    public BindingCache(Predicate<List<String>> requester) {
        this.requester = requester;
    }

    private static String key(String name) {
        return name.toLowerCase(Locale.ROOT);
    }

    /**
     * Cached binding: empty Optional = known unbound, null = not known yet
     * (a background query is sent).
     */
    public Optional<String> cached(String name) {
        Entry entry = entries.get(key(name));
        long now = System.nanoTime();
        if (entry == null || now - entry.fetchedAt() > TTL_NANOS) {
            request(name, now);
        }
        if (entry == null) {
            return null;
        }
        return entry.matrixId().isEmpty() ? Optional.empty() : Optional.of(entry.matrixId());
    }

    /** Asks the backend now; completes with the binding or fails on timeout. */
    public CompletableFuture<Optional<String>> lookup(String name, long timeoutSeconds) {
        CompletableFuture<Optional<String>> future = new CompletableFuture<>();
        waiters.computeIfAbsent(key(name), unused -> new ArrayList<>()).add(future);
        if (!requester.test(List.of(name))) {
            future.completeExceptionally(new IllegalStateException("机器人后台未连接"));
        }
        return future.orTimeout(timeoutSeconds, TimeUnit.SECONDS);
    }

    private void request(String name, long now) {
        Long last = requestedAt.get(key(name));
        if (last != null && now - last < RETRY_NANOS) {
            return;
        }
        requestedAt.put(key(name), now);
        requester.test(List.of(name));
    }

    /** From a binding_info message. */
    public void update(String playerId, String matrixId) {
        String value = matrixId == null ? "" : matrixId;
        entries.put(key(playerId), new Entry(value, System.nanoTime()));
        List<CompletableFuture<Optional<String>>> pending = waiters.remove(key(playerId));
        if (pending != null) {
            Optional<String> result = value.isEmpty() ? Optional.empty() : Optional.of(value);
            pending.forEach(future -> future.complete(result));
        }
    }

    public void clear() {
        entries.clear();
        requestedAt.clear();
    }
}
