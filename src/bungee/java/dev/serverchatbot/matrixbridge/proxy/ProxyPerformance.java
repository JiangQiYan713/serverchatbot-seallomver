package dev.serverchatbot.matrixbridge.proxy;

import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.web.perf.CpuCores;
import net.md_5.bungee.api.connection.ProxiedPlayer;

import java.io.File;
import java.io.IOException;
import java.lang.management.ManagementFactory;
import java.lang.management.OperatingSystemMXBean;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.Map;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * web.perf on the proxy (2.12.0-beta.3) for module_MCwebsite's 服务器性能历史. A proxy has no TPS,
 * entities or worlds; it reports its players and their ping, how many sub-servers answer its ping
 * and how fast, its CPU and memory, the disk and the size of its own folder (walked off the
 * request at most every {@link #FOLDER_SIZE_EVERY_MS}; the last value is reported).
 */
final class ProxyPerformance {
    private static final long FOLDER_SIZE_EVERY_MS = 30 * 60 * 1000L;

    private final ProxyBridgePlugin plugin;
    private final CpuCores cores = new CpuCores(null);
    private final AtomicBoolean measuring = new AtomicBoolean();
    private volatile long folderBytes = -1;
    private volatile long folderMeasuredAt;

    ProxyPerformance(ProxyBridgePlugin plugin) {
        this.plugin = plugin;
    }

    JsonObject sample() {
        JsonObject result = new JsonObject();
        int players = 0;
        long pingSum = 0;
        int pingMax = 0;
        for (ProxiedPlayer player : plugin.getProxy().getPlayers()) {
            int ping = Math.max(0, player.getPing());
            players++;
            pingSum += ping;
            pingMax = Math.max(pingMax, ping);
        }
        result.addProperty("players", players);
        if (players > 0) {
            result.addProperty("pingAvg", (double) pingSum / players);
            result.addProperty("pingMax", pingMax);
        }
        Map<String, Long> pings = plugin.subServerPings();
        int up = 0;
        long subSum = 0;
        long subMax = 0;
        for (Map.Entry<String, Long> entry : pings.entrySet()) {
            Long millis = entry.getValue();
            if (millis != null) {
                result.addProperty("sub:" + entry.getKey(), millis);   // 2.12.0-beta.4: each sub-server
                up++;
                subSum += millis;
                subMax = Math.max(subMax, millis);
            }
        }
        result.addProperty("serversUp", up);
        result.addProperty("serversTotal", pings.size());
        if (up > 0) {
            result.addProperty("subPingAvg", (double) subSum / up);
            result.addProperty("subPingMax", subMax);
        }
        OperatingSystemMXBean os = ManagementFactory.getOperatingSystemMXBean();
        if (os instanceof com.sun.management.OperatingSystemMXBean sun) {
            double process = sun.getProcessCpuLoad();
            double system = sun.getCpuLoad();
            if (process >= 0) {
                result.addProperty("cpuProcess", process * 100);
            }
            if (system >= 0) {
                result.addProperty("cpuSystem", system * 100);
            }
        }
        Runtime runtime = Runtime.getRuntime();
        result.addProperty("cores", runtime.availableProcessors());
        cores.addTo(result);
        result.addProperty("memUsedMb", (runtime.totalMemory() - runtime.freeMemory()) / 1048576.0);
        result.addProperty("memMaxMb", runtime.maxMemory() / 1048576.0);
        File folder = new File(".").getAbsoluteFile();
        long total = folder.getTotalSpace();
        if (total > 0) {      // 2.12.0-beta.4: only the free space
            result.addProperty("diskFreeGb", folder.getUsableSpace() / 1073741824.0);
        }
        if (folderBytes >= 0) {
            result.addProperty("folderGb", folderBytes / 1073741824.0);
        }
        if (System.currentTimeMillis() - folderMeasuredAt > FOLDER_SIZE_EVERY_MS && measuring.compareAndSet(false, true)) {
            plugin.getProxy().getScheduler().runAsync(plugin, () -> {
                try {
                    folderBytes = size(folder.toPath());
                } finally {
                    folderMeasuredAt = System.currentTimeMillis();
                    measuring.set(false);
                }
            });
        }
        return result;
    }

    static long size(Path folder) {
        long[] sum = {0};
        try {
            Files.walkFileTree(folder, new SimpleFileVisitor<>() {
                @Override
                public FileVisitResult visitFile(Path file, BasicFileAttributes attributes) {
                    sum[0] += attributes.size();
                    return FileVisitResult.CONTINUE;
                }

                @Override
                public FileVisitResult visitFileFailed(Path file, IOException error) {
                    return FileVisitResult.CONTINUE;
                }
            });
        } catch (IOException ignored) {
            // a folder that went away while walking: count what was seen
        }
        return sum[0];
    }
}
