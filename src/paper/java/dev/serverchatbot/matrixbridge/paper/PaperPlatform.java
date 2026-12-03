package dev.serverchatbot.matrixbridge.paper;

import com.destroystokyo.paper.profile.ProfileProperty;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.event.ServerEventListener;
import dev.serverchatbot.matrixbridge.platform.Platform;
import dev.serverchatbot.matrixbridge.skin.SkinTextures;
import io.papermc.paper.event.player.AsyncChatEvent;
import io.papermc.paper.text.PaperComponents;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.flattener.ComponentFlattener;
import org.bukkit.command.CommandSender;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.EventPriority;
import org.bukkit.event.Listener;
import org.bukkit.event.entity.PlayerDeathEvent;
import org.bukkit.event.player.PlayerAdvancementDoneEvent;
import org.bukkit.event.player.PlayerJoinEvent;
import org.bukkit.event.player.PlayerQuitEvent;

/** Paper and its forks (Purpur, Leaf, …): native Adventure everywhere. */
public final class PaperPlatform implements Platform {
    private final MatrixBridgePlugin plugin;

    public PaperPlatform(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    @Override
    public String name() {
        return "Paper";
    }

    @Override
    public void send(CommandSender sender, Component message) {
        sender.sendMessage(message);
    }

    @Override
    public void broadcast(Component message) {
        plugin.getServer().broadcast(message);
    }

    @Override
    public Component displayName(Player player) {
        return player.displayName();
    }

    @Override
    public String minecraftVersion() {
        return plugin.getServer().getMinecraftVersion();
    }

    @Override
    public Double tps() {
        return plugin.getServer().getTPS()[0];
    }

    @Override
    public Double mspt() {
        return plugin.getServer().getAverageTickTime();
    }

    @Override
    public ComponentFlattener flattener() {
        try {
            // Paper's flattener renders translatable death/advancement text.
            return PaperComponents.flattener();
        } catch (LinkageError | RuntimeException unavailable) {
            return ComponentFlattener.basic();
        }
    }

    @Override
    public String skinUrl(Player player) {
        for (ProfileProperty property : player.getPlayerProfile().getProperties()) {
            if ("textures".equals(property.getName())) {
                return SkinTextures.decode(property.getValue());
            }
        }
        return null;
    }

    @Override
    public boolean isStopping() {
        return plugin.getServer().isStopping();
    }

    @Override
    public void registerEvents(MatrixBridgePlugin plugin, ServerEventListener listener) {
        plugin.getServer().getPluginManager().registerEvents(new Events(listener), plugin);
    }

    private static final class Events implements Listener {
        private final ServerEventListener listener;

        Events(ServerEventListener listener) {
            this.listener = listener;
        }

        @EventHandler(priority = EventPriority.MONITOR)
        public void onJoin(PlayerJoinEvent event) {
            listener.join(event.getPlayer(), event.joinMessage());
        }

        @EventHandler(priority = EventPriority.MONITOR)
        public void onQuit(PlayerQuitEvent event) {
            listener.quit(event.getPlayer(), event.quitMessage());
        }

        @EventHandler(priority = EventPriority.MONITOR, ignoreCancelled = true)
        public void onChat(AsyncChatEvent event) {
            listener.chat(event.getPlayer(), event.message(), event.isAsynchronous());
        }

        @EventHandler(priority = EventPriority.MONITOR)
        public void onDeath(PlayerDeathEvent event) {
            listener.death(event.getEntity(), event.deathMessage());
        }

        @EventHandler(priority = EventPriority.MONITOR)
        public void onAdvancement(PlayerAdvancementDoneEvent event) {
            listener.advancement(event.getPlayer(), event.getAdvancement().getKey().asString(), event.message());
        }
    }
}
