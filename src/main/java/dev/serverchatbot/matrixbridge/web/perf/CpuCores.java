package dev.serverchatbot.matrixbridge.web.perf;

import com.google.gson.JsonObject;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.TreeSet;

/**
 * Which CPU cores a server uses (2.12.0-beta.4), for 服务器性能历史. Linux only (reads /proc); elsewhere
 * nothing is added. Shared by the Paper and the proxy edition, so no Bukkit or BungeeCord here.
 * <ul>
 *   <li>{@code core:<n>}: how busy core n of the machine was since the last sample, in %;</li>
 *   <li>{@code pin:<n>} = 1: the cores this process may run on, only when that is not all of them
 *       (taskset / a container's cpuset);</li>
 *   <li>{@code mainCore}: the core the given thread (Paper: "Server thread") last ran on.</li>
 * </ul>
 */
public final class CpuCores {
    private static final Path STAT = Path.of("/proc/stat");
    private static final Path SELF = Path.of("/proc/self");

    private final String mainThread;
    private Map<Integer, long[]> last = new HashMap<>();

    /**
     * Windows with JNA on the class path (every Minecraft server since 1.18 ships it; checked, not assumed):
     * then {@link WindowsCores} does this job. Here, not there, so that WindowsCores is only loaded with JNA.
     */
    public static boolean windowsWithJna() {
        if (!System.getProperty("os.name", "").startsWith("Windows")) {
            return false;
        }
        try {
            Class.forName("com.sun.jna.Native", false, CpuCores.class.getClassLoader());
            return true;
        } catch (ClassNotFoundException | LinkageError missing) {
            return false;
        }
    }

    /** @param mainThread the name of the thread whose core is reported, or null for none */
    public CpuCores(String mainThread) {
        this.mainThread = mainThread;
    }

    public synchronized void addTo(JsonObject result) {
        if (!Files.isReadable(STAT)) {
            return;
        }
        try {
            Map<Integer, long[]> now = new HashMap<>();
            for (String line : Files.readAllLines(STAT, StandardCharsets.US_ASCII)) {
                if (!line.startsWith("cpu") || line.length() < 4 || !Character.isDigit(line.charAt(3))) {
                    continue;
                }
                String[] parts = line.trim().split("\\s+");
                long total = 0;
                for (int i = 1; i < parts.length; i++) {
                    total += Long.parseLong(parts[i]);
                }
                long idle = Long.parseLong(parts[4]) + (parts.length > 5 ? Long.parseLong(parts[5]) : 0);
                int core = Integer.parseInt(parts[0].substring(3));
                now.put(core, new long[] {total - idle, total});
                long[] before = last.get(core);
                if (before != null && total > before[1]) {
                    result.addProperty("core:" + core, (double) (total - idle - before[0]) / (total - before[1]) * 100);
                }
            }
            last = now;
            TreeSet<Integer> allowed = allowedCores();
            if (allowed != null && !allowed.isEmpty() && allowed.size() < now.size()) {
                for (int core : allowed) {
                    result.addProperty("pin:" + core, 1);
                }
            }
            Integer main = mainThreadCore();
            if (main != null) {
                result.addProperty("mainCore", main);
            }
        } catch (IOException | RuntimeException ignored) {
            // not Linux-like after all: no core data
        }
    }

    private static TreeSet<Integer> allowedCores() throws IOException {
        for (String line : Files.readAllLines(SELF.resolve("status"), StandardCharsets.US_ASCII)) {
            if (line.startsWith("Cpus_allowed_list:")) {
                return parseList(line.substring(line.indexOf(':') + 1).trim());
            }
        }
        return null;
    }

    /** "0-3,6" → {0, 1, 2, 3, 6}. */
    static TreeSet<Integer> parseList(String text) {
        TreeSet<Integer> result = new TreeSet<>();
        for (String part : text.split(",")) {
            if (part.isBlank()) {
                continue;
            }
            String[] range = part.trim().split("-");
            int from = Integer.parseInt(range[0]);
            int to = range.length > 1 ? Integer.parseInt(range[1]) : from;
            for (int core = from; core <= to && result.size() < 4096; core++) {
                result.add(core);
            }
        }
        return result;
    }

    private Integer mainThreadCore() throws IOException {
        if (mainThread == null) {
            return null;
        }
        try (DirectoryStream<Path> tasks = Files.newDirectoryStream(SELF.resolve("task"))) {
            for (Path task : tasks) {
                try {
                    if (mainThread.equals(Files.readString(task.resolve("comm"), StandardCharsets.UTF_8).trim())) {
                        return processor(Files.readString(task.resolve("stat"), StandardCharsets.UTF_8));
                    }
                } catch (IOException gone) {
                    // the thread ended while looking
                }
            }
        }
        return null;
    }

    /** Field 39 of /proc/…/stat: the core the thread last ran on (the name in field 2 may hold spaces). */
    static Integer processor(String stat) {
        List<String> fields = List.of(stat.substring(stat.lastIndexOf(')') + 2).trim().split("\\s+"));
        return fields.size() > 36 ? Integer.valueOf(fields.get(36)) : null;
    }
}
