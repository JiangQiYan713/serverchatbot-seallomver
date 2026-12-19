package dev.serverchatbot.matrixbridge.command;

import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.config.BridgeConfig;
import dev.serverchatbot.matrixbridge.register.Condition;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.command.Command;
import org.bukkit.command.CommandExecutor;
import org.bukkit.command.CommandSender;
import org.bukkit.entity.Player;
import org.jetbrains.annotations.NotNull;

import java.io.IOException;
import java.time.Duration;
import java.time.Instant;
import java.util.Optional;

/**
 * /matrixreg: asks for a Matrix account invite. Checks that the player is
 * not bound yet, meets registration.condition and has not asked within
 * registration.cooldown-days, then records the request. Issuing invite codes
 * automatically is not connected yet: the player is told to contact the
 * owner.
 */
public final class RegisterCommand implements CommandExecutor {
    private final MatrixBridgePlugin plugin;

    public RegisterCommand(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    private void say(CommandSender sender, String text, NamedTextColor color) {
        plugin.tell(sender, Component.text(text, color));
    }

    @Override
    public boolean onCommand(
            @NotNull CommandSender sender,
            @NotNull Command command,
            @NotNull String label,
            @NotNull String[] args
    ) {
        if (!(sender instanceof Player player)) {
            say(sender, "该命令只能由游戏内玩家执行。", NamedTextColor.RED);
            return true;
        }
        BridgeConfig.RegistrationSettings settings = plugin.bridgeConfig().registration();
        if (!settings.enabled()) {
            say(player, "本服务器暂未开放 Matrix 账号申请，请联系服务器 owner。", NamedTextColor.GRAY);
            return true;
        }
        plugin.bindingCache().lookup(player.getName(), 5).whenComplete((binding, error) ->
                plugin.getServer().getScheduler().runTask(plugin, () -> afterLookup(player, binding, error)));
        return true;
    }

    private void afterLookup(Player player, Optional<String> binding, Throwable error) {
        if (!player.isOnline()) {
            return;
        }
        if (error != null) {
            say(player, "暂时无法确认你的绑定状态（机器人后台未连接），请稍后重试。", NamedTextColor.RED);
            return;
        }
        if (binding.isPresent()) {
            say(player, "你的游戏账号已绑定 Matrix 账号 " + binding.get() + "，无需再申请。", NamedTextColor.YELLOW);
            return;
        }
        BridgeConfig.RegistrationSettings settings = plugin.bridgeConfig().registration();
        if (!settings.condition().isEmpty()) {
            if (!plugin.placeholders().state().equals("已启用")) {
                say(player, "服务器未启用 PlaceholderAPI，无法检查申请条件，请联系服务器 owner。", NamedTextColor.RED);
                return;
            }
            boolean allowed;
            try {
                allowed = Condition.parse(settings.condition())
                        .test(token -> plugin.placeholders().resolveOne(player, token));
            } catch (RuntimeException error2) {
                plugin.getLogger().warning("registration.condition 计算失败: " + error2);
                allowed = false;
            }
            if (!allowed) {
                say(player, settings.denyMessage(), NamedTextColor.RED);
                return;
            }
        }
        Instant now = Instant.now();
        Duration wait = plugin.registrations().remaining(player.getUniqueId(), settings.cooldownDays(), now);
        if (!wait.isZero()) {
            long hours = Math.max(1, wait.toHours());
            say(player, "每个游戏账号每 " + settings.cooldownDays() + " 天只能申请一次，请在约 "
                    + (hours >= 24 ? (hours / 24) + " 天" : hours + " 小时") + "后再试。", NamedTextColor.YELLOW);
            return;
        }
        try {
            plugin.registrations().record(player.getUniqueId(), player.getName(), now, "pending-owner");
        } catch (IOException error2) {
            plugin.getLogger().warning("保存 registrations.yml 失败: " + error2);
            say(player, "申请记录保存失败，请联系服务器 owner。", NamedTextColor.RED);
            return;
        }
        plugin.getLogger().info("玩家 " + player.getName() + "（" + player.getUniqueId()
                + "）申请 Matrix 账号，已记录，等待 owner 处理。");
        say(player, settings.pendingMessage(), NamedTextColor.GREEN);
    }
}
