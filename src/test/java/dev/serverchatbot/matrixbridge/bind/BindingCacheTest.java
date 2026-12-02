package dev.serverchatbot.matrixbridge.bind;

import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.ExecutionException;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;

class BindingCacheTest {
    @Test
    void missAsksBackendOnceThenServesCache() throws Exception {
        List<String> asked = new ArrayList<>();
        BindingCache cache = new BindingCache(names -> asked.addAll(names));
        assertNull(cache.cached("Steve"));
        assertNull(cache.cached("steve"));
        assertEquals(List.of("Steve"), asked);
        cache.update("STEVE", "@alice:example.org");
        assertEquals(Optional.of("@alice:example.org"), cache.cached("Steve"));
        cache.update("Steve", "");
        assertEquals(Optional.empty(), cache.cached("Steve"));

        var future = cache.lookup("Alex", 5);
        cache.update("alex", "@bob:example.org");
        assertEquals(Optional.of("@bob:example.org"), future.get());
    }

    @Test
    void lookupFailsWhenOffline() {
        BindingCache cache = new BindingCache(names -> false);
        assertThrows(ExecutionException.class, () -> cache.lookup("Steve", 5).get());
    }
}
