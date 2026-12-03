package dev.serverchatbot.matrixbridge.platform;

import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.event.ServerEventListener;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.flattener.ComponentFlattener;
import org.bukkit.command.CommandSender;
import org.bukkit.entity.Player;

/**
 * Everything that differs between Paper (and its forks: Purpur, Leaf, …)
 * and plain Spigot. Common code only talks to the server through this.
 */
public interface Platform {
    /** "Paper" or "Spigot", for logs and the startup report. */
    String name();

    void send(CommandSender sender, Component message);

    /** To every online player and the console. */
    void broadcast(Component message);

    Component displayName(Player player);

    String minecraftVersion();

    /** 1-minute TPS, or null when the server does not report it. */
    Double tps();

    /** Average tick time in ms, or null. */
    Double mspt();

    ComponentFlattener flattener();

    /** The skin texture URL the player is shown with, or null. */
    String skinUrl(Player player);

    /** True while the whole server shuts down (not a plugin reload). */
    boolean isStopping();

    /** Registers chat/join/quit/death/advancement listeners feeding {@code listener}. */
    void registerEvents(MatrixBridgePlugin plugin, ServerEventListener listener);

    static Platform detect(MatrixBridgePlugin plugin) {
        try {
            Class.forName("io.papermc.paper.event.player.AsyncChatEvent");
            return (Platform) Class.forName("dev.serverchatbot.matrixbridge.paper.PaperPlatform")
                    .getConstructor(MatrixBridgePlugin.class)
                    .newInstance(plugin);
        } catch (ClassNotFoundException notPaper) {
            return new SpigotPlatform(plugin);
        } catch (ReflectiveOperationException | LinkageError error) {
            plugin.getLogger().warning("Paper 接口加载失败，改用 Spigot 兼容模式: " + error);
            return new SpigotPlatform(plugin);
        }
    }
}
