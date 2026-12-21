package dev.serverchatbot.matrixbridge.web.perf;

import com.google.gson.JsonObject;
import com.sun.jna.Library;
import com.sun.jna.Native;
import com.sun.jna.Pointer;
import com.sun.jna.Structure;
import com.sun.jna.ptr.IntByReference;
import com.sun.jna.ptr.LongByReference;
import com.sun.jna.ptr.PointerByReference;
import com.sun.jna.win32.W32APIOptions;

import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.TreeSet;
import java.util.concurrent.Executor;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.logging.Level;
import java.util.logging.Logger;

/**
 * {@link CpuCores} on Windows (2.12.0-beta.6), through JNA, which the Minecraft server ships (the plugin
 * does not bundle it). The same keys: {@code core:<n>} (PDH counter "\Processor(n)\% Processor Time"),
 * {@code pin:<n>} (GetProcessAffinityMask, only when not all cores) and {@code mainCore}
 * (GetCurrentProcessorNumber, called on the server thread itself: the core it runs on right now).
 * <p>
 * The first use loads the native library and opens the counters (tens of ms), so measuring runs on the
 * given executor (an async task), never on the server thread; the server thread only reads the result of
 * the last measurement, so core values are one sample old. Any failure turns it off for good, with one
 * log line. Created only when {@link CpuCores#windowsWithJna()} (so this class, which refers to JNA, is
 * never loaded without it). Only the first processor group (up to 64 logical processors) is covered.
 */
public final class WindowsCores {
    private static final int PDH_FMT_DOUBLE = 0x0000_0200;
    private static final int MAX_CORES = 64;

    /** Declared here because jna-platform 5.14 (Minecraft 1.21.1) lacks some of them. */
    interface Pdh extends Library {
        int PdhOpenQueryW(String dataSource, Pointer userData, PointerByReference query);

        int PdhAddEnglishCounterW(Pointer query, String path, Pointer userData, PointerByReference counter);

        int PdhCollectQueryData(Pointer query);

        int PdhGetFormattedCounterValue(Pointer counter, int format, IntByReference type, FormattedValue value);
    }

    interface Kernel32 extends Library {
        int GetCurrentProcessorNumber();

        int GetActiveProcessorCount(short group);

        Pointer GetCurrentProcess();

        boolean GetProcessAffinityMask(Pointer process, LongByReference processMask, LongByReference systemMask);
    }

    /** PDH_FMT_COUNTERVALUE with the double of its union: DWORD CStatus, (padding), double. 16 bytes. */
    @Structure.FieldOrder({"cStatus", "doubleValue"})
    public static final class FormattedValue extends Structure {
        public int cStatus;
        public double doubleValue;
    }

    private final Executor async;
    private final Logger logger;
    private final AtomicBoolean measuring = new AtomicBoolean();
    private volatile boolean ready;
    private volatile boolean failed;
    private volatile Map<Integer, Double> usage = Map.of();
    private volatile Set<Integer> allowed = Set.of();
    private volatile int total;
    private Pdh pdh;
    private Kernel32 kernel;
    private Pointer query;
    private Pointer[] counters;

    public WindowsCores(Executor async, Logger logger) {
        this.async = async;
        this.logger = logger;
    }

    /** On the server thread: the last measurement, the main thread's core, and the next measurement started. */
    public void addTo(JsonObject result) {
        if (failed) {
            return;
        }
        usage.forEach((core, value) -> result.addProperty("core:" + core, value));
        Set<Integer> pins = allowed;
        if (!pins.isEmpty() && pins.size() < total) {
            pins.forEach(core -> result.addProperty("pin:" + core, 1));
        }
        if (ready) {
            try {
                result.addProperty("mainCore", kernel.GetCurrentProcessorNumber());
            } catch (RuntimeException | LinkageError error) {
                fail(error);
                return;
            }
        }
        if (measuring.compareAndSet(false, true)) {
            async.execute(() -> {
                try {
                    measure();
                } catch (RuntimeException | LinkageError error) {
                    fail(error);
                } finally {
                    measuring.set(false);
                }
            });
        }
    }

    private synchronized void measure() {
        if (failed) {
            return;
        }
        if (query == null) {
            open();
            return;     // the first collection is the baseline; values come with the next one
        }
        check(pdh.PdhCollectQueryData(query), "PdhCollectQueryData");
        Map<Integer, Double> next = new TreeMap<>();
        IntByReference type = new IntByReference();
        for (int core = 0; core < counters.length; core++) {
            if (counters[core] == null) {
                continue;
            }
            FormattedValue value = new FormattedValue();
            if (pdh.PdhGetFormattedCounterValue(counters[core], PDH_FMT_DOUBLE, type, value) == 0
                    && (value.cStatus == 0 || value.cStatus == 1)) {
                next.put(core, Math.max(0.0, Math.min(100.0, value.doubleValue)));
            }
        }
        usage = next;
        allowed = affinity();
    }

    private void open() {
        pdh = Native.load("pdh", Pdh.class, W32APIOptions.DEFAULT_OPTIONS);
        kernel = Native.load("kernel32", Kernel32.class, W32APIOptions.DEFAULT_OPTIONS);
        total = Math.min(MAX_CORES, kernel.GetActiveProcessorCount((short) 0xFFFF));
        PointerByReference opened = new PointerByReference();
        check(pdh.PdhOpenQueryW(null, null, opened), "PdhOpenQuery");
        query = opened.getValue();
        counters = new Pointer[total];
        for (int core = 0; core < total; core++) {
            PointerByReference counter = new PointerByReference();
            // English names: PDH translates them on a Chinese / German … Windows
            if (pdh.PdhAddEnglishCounterW(query, "\\Processor(" + core + ")\\% Processor Time", null, counter) == 0) {
                counters[core] = counter.getValue();
            }
        }
        check(pdh.PdhCollectQueryData(query), "PdhCollectQueryData");
        allowed = affinity();
        ready = true;
    }

    private Set<Integer> affinity() {
        LongByReference process = new LongByReference();
        LongByReference system = new LongByReference();
        if (!kernel.GetProcessAffinityMask(kernel.GetCurrentProcess(), process, system)) {
            return Set.of();
        }
        return cores(process.getValue());
    }

    /** The bits of an affinity mask: 0b1011 → {0, 1, 3}. */
    static Set<Integer> cores(long mask) {
        Set<Integer> result = new TreeSet<>();
        for (int core = 0; core < MAX_CORES; core++) {
            if ((mask >>> core & 1L) != 0) {
                result.add(core);
            }
        }
        return result;
    }

    private static void check(int status, String call) {
        if (status != 0) {
            throw new IllegalStateException(call + " 返回 0x" + Integer.toHexString(status));
        }
    }

    private void fail(Throwable error) {
        if (!failed) {
            failed = true;
            logger.log(Level.INFO, "读取 Windows 各 CPU 核心失败，性能历史里不显示核心数据：" + error);
        }
    }
}
