package dev.serverchatbot.matrixbridge.bridge;

import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.config.BridgeConfig;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.entity.Player;

import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;

/** Tells online OPs (once per outage) that the backend cannot be reached (watchdog.notify-ops). */
public final class OutageNotices {
    private final MatrixBridgePlugin plugin;
    /** Ops already told about the current outage. */
    private final Set<UUID> notified = ConcurrentHashMap.newKeySet();
    private volatile boolean outage;

    public OutageNotices(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    /** Called by the bridge (I/O thread) when slow retries start or end. */
    public void onSlowRetry(boolean slow) {
        outage = slow;
        if (!slow) {
            notified.clear();
            return;
        }
        if (!plugin.bridgeConfig().watchdog().notifyOps()) {
            return;
        }
        plugin.getServer().getScheduler().runTask(plugin, () -> {
            for (Player player : plugin.getServer().getOnlinePlayers()) {
                if (player.isOp() && notified.add(player.getUniqueId())) {
                    plugin.tell(player, notice());
                }
            }
        });
    }

    /** An OP joining during an outage is told too. */
    public void playerJoined(Player player) {
        if (outage && player.isOp() && plugin.bridgeConfig().watchdog().notifyOps()
                && notified.add(player.getUniqueId())) {
            plugin.getServer().getScheduler().runTaskLater(plugin, () -> {
                if (player.isOnline()) {
                    plugin.tell(player, notice());
                }
            }, 40L);
        }
    }

    public void reset() {
        outage = false;
        notified.clear();
    }

    private Component notice() {
        BridgeConfig.WatchdogSettings watchdog = plugin.bridgeConfig().watchdog();
        return Component.text("[MatrixChatBridge] 无法连接机器人后台，Matrix 消息转发已暂停；正在每 "
                + watchdog.slowRetry().toMinutes() + " 分钟重试一次。可执行 /matrixbridge reconnect 立即重试，"
                + "详情见服务器控制台。", NamedTextColor.RED);
    }
}
