package dev.serverchatbot.matrixbridge.command;

import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import com.google.gson.JsonObject;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.command.Command;
import org.bukkit.command.CommandExecutor;
import org.bukkit.command.CommandSender;
import org.bukkit.command.TabCompleter;
import org.bukkit.entity.Player;
import org.jetbrains.annotations.NotNull;

import java.util.List;
import java.util.Optional;

/** /matrixunbind [confirm]: the player removes their own binding. */
public final class UnbindCommand implements CommandExecutor, TabCompleter {
    private final MatrixBridgePlugin plugin;

    public UnbindCommand(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    @Override
    public boolean onCommand(
            @NotNull CommandSender sender,
            @NotNull Command command,
            @NotNull String label,
            @NotNull String[] args
    ) {
        if (!(sender instanceof Player player)) {
            plugin.tell(sender, Component.text(
                    "该命令只能由游戏内玩家执行；管理员请用 /matrixbridge admin unbind <玩家名>。", NamedTextColor.RED));
            return true;
        }
        if (args.length == 1 && args[0].equalsIgnoreCase("confirm")) {
            JsonObject payload = new JsonObject();
            payload.addProperty("playerId", player.getName());
            payload.addProperty("playerUuid", player.getUniqueId().toString());
            if (!plugin.sendRequest("unbind_request", payload, player)) {
                plugin.tell(player, Component.text("机器人后台当前未连接，请稍后重试。", NamedTextColor.RED));
            }
            return true;
        }
        if (args.length > 0) {
            plugin.tell(player, Component.text("用法: /" + label + " [confirm]", NamedTextColor.YELLOW));
            return true;
        }
        plugin.bindingCache().lookup(player.getName(), 5).whenComplete((binding, error) ->
                plugin.getServer().getScheduler().runTask(plugin, () -> describe(player, label, binding, error)));
        return true;
    }

    private void describe(Player player, String label, Optional<String> binding, Throwable error) {
        if (!player.isOnline()) {
            return;
        }
        if (error != null) {
            plugin.tell(player, Component.text("暂时无法查询绑定（机器人后台未连接或无响应）。确认解绑请输入 /"
                    + label + " confirm", NamedTextColor.YELLOW));
        } else if (binding.isEmpty()) {
            plugin.tell(player, Component.text("你的游戏账号当前没有绑定 Matrix 账号。", NamedTextColor.GRAY));
        } else {
            plugin.tell(player, Component.text("当前绑定的 Matrix 账号：" + binding.get()
                    + "。确认解除绑定请输入 /" + label + " confirm", NamedTextColor.YELLOW));
        }
    }

    @Override
    public List<String> onTabComplete(
            @NotNull CommandSender sender,
            @NotNull Command command,
            @NotNull String alias,
            @NotNull String[] args
    ) {
        return args.length == 1 && "confirm".startsWith(args[0].toLowerCase()) ? List.of("confirm") : List.of();
    }
}
