package dev.serverchatbot.matrixbridge.platform;

import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.event.ServerEventListener;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.flattener.ComponentFlattener;
import net.kyori.adventure.text.serializer.gson.GsonComponentSerializer;
import net.kyori.adventure.text.serializer.legacy.LegacyComponentSerializer;
import net.md_5.bungee.api.chat.BaseComponent;
import net.md_5.bungee.chat.ComponentSerializer;
import org.bukkit.Bukkit;
import org.bukkit.advancement.AdvancementDisplay;
import org.bukkit.command.CommandSender;
import org.bukkit.entity.Player;
import org.bukkit.event.EventHandler;
import org.bukkit.event.EventPriority;
import org.bukkit.event.Listener;
import org.bukkit.event.entity.PlayerDeathEvent;
import org.bukkit.event.player.AsyncPlayerChatEvent;
import org.bukkit.event.player.PlayerAdvancementDoneEvent;
import org.bukkit.event.player.PlayerJoinEvent;
import org.bukkit.event.player.PlayerQuitEvent;
import org.bukkit.profile.PlayerTextures;

import java.net.URL;
import java.util.regex.Pattern;

/**
 * Plain Spigot: messages are legacy {@code §} strings, and components are
 * shown through the BungeeCord chat API that Spigot bundles.
 */
public final class SpigotPlatform implements Platform {
    private static final LegacyComponentSerializer LEGACY = LegacyComponentSerializer.legacySection();
    private static final GsonComponentSerializer JSON = GsonComponentSerializer.gson();
    private static final Pattern TRUSTED_URL =
            Pattern.compile("https?://textures\\.minecraft\\.net/texture/[0-9a-fA-F]{32,128}");

    private final MatrixBridgePlugin plugin;

    public SpigotPlatform(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    @Override
    public String name() {
        return "Spigot";
    }

    @Override
    public void send(CommandSender sender, Component message) {
        if (sender instanceof Player player) {
            try {
                BaseComponent[] parts = ComponentSerializer.parse(JSON.serialize(message));
                player.spigot().sendMessage(parts);
                return;
            } catch (RuntimeException | LinkageError fallback) {
                // Fall through to legacy text (loses click actions only).
            }
        }
        sender.sendMessage(LEGACY.serialize(message));
    }

    @Override
    public void broadcast(Component message) {
        for (Player player : Bukkit.getOnlinePlayers()) {
            send(player, message);
        }
        Bukkit.getConsoleSender().sendMessage(LEGACY.serialize(message));
    }

    @Override
    public Component displayName(Player player) {
        return LEGACY.deserialize(player.getDisplayName());
    }

    @Override
    public String minecraftVersion() {
        String version = Bukkit.getBukkitVersion();
        int dash = version.indexOf('-');
        return dash > 0 ? version.substring(0, dash) : version;
    }

    @Override
    public Double tps() {
        return null;
    }

    @Override
    public Double mspt() {
        return null;
    }

    @Override
    public ComponentFlattener flattener() {
        return ComponentFlattener.basic();
    }

    @Override
    public String skinUrl(Player player) {
        try {
            PlayerTextures textures = player.getPlayerProfile().getTextures();
            URL skin = textures.getSkin();
            if (skin == null) {
                return null;
            }
            String text = skin.toString();
            return TRUSTED_URL.matcher(text).matches() ? text : null;
        } catch (RuntimeException | LinkageError unavailable) {
            return null;
        }
    }

    @Override
    public boolean isStopping() {
        // Spigot cannot tell a shutdown from /reload; a disable almost always
        // means the server is stopping.
        return true;
    }

    @Override
    public void registerEvents(MatrixBridgePlugin plugin, ServerEventListener listener) {
        plugin.getServer().getPluginManager().registerEvents(new Events(listener), plugin);
    }

    private static Component legacy(String text) {
        return text == null || text.isEmpty() ? null : LEGACY.deserialize(text);
    }

    private static final class Events implements Listener {
        private final ServerEventListener listener;

        Events(ServerEventListener listener) {
            this.listener = listener;
        }

        @EventHandler(priority = EventPriority.MONITOR)
        public void onJoin(PlayerJoinEvent event) {
            listener.join(event.getPlayer(), legacy(event.getJoinMessage()));
        }

        @EventHandler(priority = EventPriority.MONITOR)
        public void onQuit(PlayerQuitEvent event) {
            listener.quit(event.getPlayer(), legacy(event.getQuitMessage()));
        }

        @EventHandler(priority = EventPriority.MONITOR, ignoreCancelled = true)
        public void onChat(AsyncPlayerChatEvent event) {
            listener.chat(event.getPlayer(), LEGACY.deserialize(event.getMessage()), event.isAsynchronous());
        }

        @EventHandler(priority = EventPriority.MONITOR)
        public void onDeath(PlayerDeathEvent event) {
            listener.death(event.getEntity(), legacy(event.getDeathMessage()));
        }

        @EventHandler(priority = EventPriority.MONITOR)
        public void onAdvancement(PlayerAdvancementDoneEvent event) {
            AdvancementDisplay display = event.getAdvancement().getDisplay();
            if (display == null || !display.shouldAnnounceChat()) {
                return;
            }
            Component announcement = Component.text(
                    event.getPlayer().getName() + " 取得了进度 [" + display.getTitle() + "]");
            listener.advancement(event.getPlayer(), event.getAdvancement().getKey().toString(), announcement);
        }
    }
}
