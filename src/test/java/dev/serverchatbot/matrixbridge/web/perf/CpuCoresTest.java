package dev.serverchatbot.matrixbridge.web.perf;

import com.google.gson.JsonObject;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.TreeSet;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

class CpuCoresTest {
    @Test
    void parsesTheAllowedCoreList() {
        assertEquals(new TreeSet<>(List.of(0, 1, 2, 3, 6)), CpuCores.parseList("0-3,6"));
        assertEquals(new TreeSet<>(List.of(5)), CpuCores.parseList("5"));
    }

    @Test
    void readsTheCoreAThreadLastRanOn() {
        // field 39 (processor) of /proc/<pid>/task/<tid>/stat; the name may hold spaces and ')'
        StringBuilder stat = new StringBuilder("123 (Server thread) x) S");
        for (int field = 4; field <= 52; field++) {
            stat.append(' ').append(field == 39 ? 7 : 0);
        }
        assertEquals(7, CpuCores.processor(stat.toString()));
        assertNull(CpuCores.processor("1 (short) S 0 0"));
    }

    @Test
    void addsCoresTwiceWithoutFailing() {
        CpuCores cores = new CpuCores("main");
        JsonObject first = new JsonObject();
        cores.addTo(first);
        JsonObject second = new JsonObject();
        cores.addTo(second);
        if (java.nio.file.Files.isReadable(java.nio.file.Path.of("/proc/stat"))) {
            assertTrue(second.keySet().stream().anyMatch(key -> key.startsWith("core:")), second.toString());
        }
    }
}
