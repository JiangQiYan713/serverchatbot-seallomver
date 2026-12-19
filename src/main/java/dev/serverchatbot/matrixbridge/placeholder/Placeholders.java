package dev.serverchatbot.matrixbridge.placeholder;

import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.config.BridgeConfig;
import dev.serverchatbot.matrixbridge.format.RichText;
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;

/**
 * PlaceholderAPI for the whole plugin: hooks it (and registers %matrixbridge_…%)
 * and resolves placeholders for outbound messages, the website and /matrixreg.
 * Without PlaceholderAPI every method degrades to "no value" / the text as written.
 */
public final class Placeholders {
    private static final PlainTextComponentSerializer PLAIN = PlainTextComponentSerializer.plainText();

    private final MatrixBridgePlugin plugin;
    private volatile PlaceholderResolver resolver = PlaceholderResolver.NONE;

    public Placeholders(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    /** Looks for PlaceholderAPI once at startup. */
    public void hook() {
        if (plugin.getServer().getPluginManager().isPluginEnabled("PlaceholderAPI")) {
            resolver = new PlaceholderApiResolver();
            plugin.getLogger().info("已检测到 PlaceholderAPI，转发到 Matrix 的消息支持占位符。");
            try {
                if (new MatrixBridgeExpansion(plugin).register()) {
                    plugin.getLogger().info("已注册占位符 %matrixbridge_bind_id% 和 %matrixbridge_bind_id_<玩家名>%。");
                }
            } catch (RuntimeException | LinkageError error) {
                plugin.getLogger().warning("注册 PlaceholderAPI 扩展失败: " + error);
            }
        } else {
            resolver = PlaceholderResolver.NONE;
        }
    }

    public PlaceholderResolver resolver() {
        return resolver;
    }

    /** 已关闭 / 已启用 / 未安装 (shown in /matrixbridge status and sent in hello). */
    public String state() {
        if (!plugin.bridgeConfig().placeholders().enabled()) {
            return "已关闭";
        }
        return resolver.available() ? "已启用" : "未安装";
    }

    /** Resolves placeholderapi.extra into an object, or null when there is nothing to send. */
    public JsonObject resolveExtra(Player player) {
        PlaceholderResolver current = resolver;
        BridgeConfig.PlaceholderSettings settings = plugin.bridgeConfig().placeholders();
        if (!settings.enabled() || !current.available() || settings.extra().isEmpty()) {
            return null;
        }
        JsonObject result = new JsonObject();
        settings.extra().forEach((key, template) -> {
            try {
                result.addProperty(key, PLAIN.serialize(RichText.fromLegacy(current.resolve(player, template))));
            } catch (RuntimeException exception) {
                plugin.getLogger().warning("PlaceholderAPI 解析 extra." + key + " 失败，保留原文: " + exception);
                result.addProperty(key, template);
            }
        });
        return result;
    }

    /** One %placeholder% for this player; null when PAPI is unavailable or does not know it. */
    public String resolveOne(Player player, String token) {
        PlaceholderResolver current = resolver;
        if (!current.available()) {
            return null;
        }
        String value = current.resolve(player, token);
        return value == null || value.equals(token) ? null : PLAIN.serialize(RichText.fromLegacy(value));
    }

    /** Placeholders for a possibly offline player; unknown ones stay as written. */
    public String resolveOffline(OfflinePlayer player, String template) {
        PlaceholderResolver current = resolver;
        if (!current.available()) {
            return template;
        }
        return PLAIN.serialize(RichText.fromLegacy(current.resolveOffline(player, template)));
    }

    /** Like {@link #resolveOffline} for a Player object (online or loaded by OpenInv). */
    public String resolveFor(Player player, String template) {
        PlaceholderResolver current = resolver;
        if (!current.available()) {
            return template;
        }
        return PLAIN.serialize(RichText.fromLegacy(current.resolve(player, template)));
    }

    /** §-formatted text → plain text. */
    public static String plainLegacy(String legacy) {
        return legacy == null ? "" : PLAIN.serialize(RichText.fromLegacy(legacy));
    }
}
