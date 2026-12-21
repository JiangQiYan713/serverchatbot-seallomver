package dev.serverchatbot.matrixbridge.web.perf;

import org.junit.jupiter.api.Test;

import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;

class WindowsCoresTest {
    @Test
    void theCounterValueHasTheLayoutOfPdhFmtCountervalue() {
        // DWORD CStatus, 4 bytes of padding, the union (a double here): 16 bytes, the double at 8
        WindowsCores.FormattedValue value = new WindowsCores.FormattedValue();
        assertEquals(16, value.size());
        value.cStatus = 1;
        value.doubleValue = 42.5;
        value.write();
        assertEquals(1, value.getPointer().getInt(0));
        assertEquals(42.5, value.getPointer().getDouble(8));
    }

    @Test
    void readsTheAffinityMask() {
        assertEquals(Set.of(0, 1, 3), WindowsCores.cores(0b1011));
        assertEquals(64, WindowsCores.cores(-1L).size());
    }

    @Test
    void doesNotApplyOffWindows() {
        if (!System.getProperty("os.name", "").startsWith("Windows")) {
            assertFalse(CpuCores.windowsWithJna());
        }
    }
}
