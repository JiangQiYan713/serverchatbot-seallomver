package dev.serverchatbot.matrixbridge.web.perf;

import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import org.bukkit.Bukkit;
import org.bukkit.World;
import org.bukkit.entity.Player;

import java.io.File;
import java.io.IOException;
import java.lang.management.ManagementFactory;
import java.lang.management.OperatingSystemMXBean;
import java.nio.file.FileVisitResult;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.SimpleFileVisitor;
import java.nio.file.attribute.BasicFileAttributes;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * web.perf (2.11.0): one sample for module_MCwebsite's 服务器性能历史 widget. Runs on the server
 * thread (entities, chunks, players); the size of the world folders is measured off it, at most
 * every {@link #WORLD_SIZE_EVERY_MS}, and the last value is reported. 2.12.0-beta.4: each world folder
 * on its own ({@code world:<name>}), the free disk space instead of total and used, the CPU cores.
 */
public final class Performance {
    private static final long WORLD_SIZE_EVERY_MS = 30 * 60 * 1000L;

    private final MatrixBridgePlugin plugin;
    private final AtomicBoolean measuring = new AtomicBoolean();
    private final CpuCores cores = new CpuCores("Server thread");
    /** 2.12.0-beta.6: the same on Windows (JNA from the server), else null. */
    private final WindowsCores windowsCores;
    /** 2.12.0-beta.4: per world (folder name → bytes), not one sum. */
    private volatile java.util.Map<String, Long> worldBytes = java.util.Map.of();
    private volatile long worldMeasuredAt;

    public Performance(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
        this.windowsCores = CpuCores.windowsWithJna()
                ? new WindowsCores(task -> Bukkit.getScheduler().runTaskAsynchronously(plugin, task), plugin.getLogger())
                : null;
    }

    /** On the server thread. */
    public JsonObject sample() {
        JsonObject result = new JsonObject();
        Double tps = plugin.platform().tps();
        if (tps != null) {
            result.addProperty("tps", Math.min(20.0, tps));
        }
        Double mspt = plugin.platform().mspt();
        if (mspt != null) {
            result.addProperty("mspt", mspt);
        }
        int entities = 0;
        int chunks = 0;
        for (World world : Bukkit.getWorlds()) {
            entities += world.getEntities().size();
            chunks += world.getLoadedChunks().length;
        }
        result.addProperty("entities", entities);
        result.addProperty("chunks", chunks);
        int players = 0;
        long pingSum = 0;
        int pingMax = 0;
        for (Player player : Bukkit.getOnlinePlayers()) {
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
        result.addProperty("cores", Runtime.getRuntime().availableProcessors());
        if (windowsCores != null) {
            windowsCores.addTo(result);
        } else {
            cores.addTo(result);
        }
        Runtime runtime = Runtime.getRuntime();
        result.addProperty("memUsedMb", (runtime.totalMemory() - runtime.freeMemory()) / 1048576.0);
        result.addProperty("memMaxMb", runtime.maxMemory() / 1048576.0);
        File root = Bukkit.getWorldContainer().getAbsoluteFile();
        long total = root.getTotalSpace();
        if (total > 0) {      // 2.12.0-beta.4: only the free space (total and used are gone)
            result.addProperty("diskFreeGb", root.getUsableSpace() / 1073741824.0);
        }
        worldBytes.forEach((name, bytes) -> result.addProperty("world:" + name, bytes / 1073741824.0));
        if (System.currentTimeMillis() - worldMeasuredAt > WORLD_SIZE_EVERY_MS && measuring.compareAndSet(false, true)) {
            java.util.List<File> folders = Bukkit.getWorlds().stream().map(World::getWorldFolder).toList();
            Bukkit.getScheduler().runTaskAsynchronously(plugin, () -> {
                try {
                    java.util.Map<String, Long> sizes = new java.util.TreeMap<>();
                    for (File folder : folders) {
                        sizes.merge(folder.getName(), size(folder.toPath()), Long::sum);
                    }
                    worldBytes = sizes;
                } finally {
                    worldMeasuredAt = System.currentTimeMillis();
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
