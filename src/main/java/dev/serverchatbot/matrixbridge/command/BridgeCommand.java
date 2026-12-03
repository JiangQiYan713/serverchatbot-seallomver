package dev.serverchatbot.matrixbridge.command;

import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import com.google.gson.JsonObject;
import net.kyori.adventure.text.Component;
import net.kyori.adventure.text.event.ClickEvent;
import net.kyori.adventure.text.format.NamedTextColor;
import org.bukkit.OfflinePlayer;
import org.bukkit.command.Command;
import org.bukkit.command.CommandExecutor;
import org.bukkit.command.CommandSender;
import org.bukkit.command.TabCompleter;
import org.bukkit.entity.Player;
import org.jetbrains.annotations.NotNull;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;

public final class BridgeCommand implements CommandExecutor, TabCompleter {
    static final String ADMIN_PERMISSION = "matrixbridge.admin";
    private static final List<String> SUBCOMMANDS = List.of("help", "status", "reconnect", "reload", "token", "admin");
    private static final Pattern MATRIX_ID = Pattern.compile("@[^\\s:]+:\\S+");
    private static final Pattern PLAYER_NAME = Pattern.compile("[A-Za-z0-9_.\\-]{1,32}");

    private final MatrixBridgePlugin plugin;

    public BridgeCommand(MatrixBridgePlugin plugin) {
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
        String subcommand = args.length == 0 ? "help" : args[0].toLowerCase(Locale.ROOT);
        if (subcommand.equals("help")) {
            sendHelp(sender, label);
            return true;
        }
        if (!sender.hasPermission(ADMIN_PERMISSION)) {
            say(sender, "你没有权限使用该命令（需要 " + ADMIN_PERMISSION + "）。输入 /" + label
                    + " help 查看可用命令。", NamedTextColor.RED);
            return true;
        }
        switch (subcommand) {
            case "status" -> say(sender, plugin.connectionSummary(), NamedTextColor.AQUA);
            case "reconnect" -> {
                if (plugin.reconnect()) {
                    say(sender, "已请求重新连接。", NamedTextColor.GREEN);
                } else {
                    say(sender, "桥接当前未启用或配置无效。", NamedTextColor.RED);
                }
            }
            case "reload" -> {
                try {
                    plugin.reloadBridge();
                    say(sender, "配置已重载。", NamedTextColor.GREEN);
                } catch (IllegalArgumentException exception) {
                    say(sender, "配置重载失败: " + exception.getMessage(), NamedTextColor.RED);
                }
            }
            case "token" -> {
                if (args.length != 2 || !args[1].equalsIgnoreCase("generate")) {
                    say(sender, "用法: /" + label + " token generate", NamedTextColor.YELLOW);
                    return true;
                }
                String token = plugin.generateAndInstallToken();
                say(sender, "已生成新的服务器独立 token，并写入 config.yml。请点击下一行复制：", NamedTextColor.GREEN);
                plugin.tell(sender, Component.text(token, NamedTextColor.AQUA)
                        .clickEvent(ClickEvent.copyToClipboard(token)));
                say(sender, "请立即在机器人后台使用隐藏输入完成登记；登记前连接会认证失败。", NamedTextColor.YELLOW);
            }
            case "admin" -> admin(sender, label, args);
            default -> sendHelp(sender, label);
        }
        return true;
    }

    private void admin(CommandSender sender, String label, String[] args) {
        String action = args.length > 1 ? args[1].toLowerCase(Locale.ROOT) : "";
        if (action.equals("bind") && args.length == 4) {
            String matrixId = args[2];
            String playerName = args[3];
            if (!MATRIX_ID.matcher(matrixId).matches()) {
                say(sender, "Matrix ID 格式无效，应类似 @name:example.org。", NamedTextColor.RED);
                return;
            }
            if (!PLAYER_NAME.matcher(playerName).matches()) {
                say(sender, "玩家名格式无效。", NamedTextColor.RED);
                return;
            }
            JsonObject payload = new JsonObject();
            payload.addProperty("matrixId", matrixId);
            payload.addProperty("playerId", playerName);
            String uuid = knownUuid(playerName);
            if (uuid != null) {
                payload.addProperty("playerUuid", uuid);
            }
            payload.addProperty("actor", sender.getName());
            if (plugin.sendRequest("admin_bind_request", payload, sender)) {
                say(sender, "已提交：将 " + playerName + " 绑定到 " + matrixId + "，等待后台确认……", NamedTextColor.YELLOW);
            } else {
                say(sender, "机器人后台当前未连接，请稍后重试。", NamedTextColor.RED);
            }
            return;
        }
        if (action.equals("unbind") && args.length == 3) {
            String playerName = args[2];
            if (!PLAYER_NAME.matcher(playerName).matches()) {
                say(sender, "玩家名格式无效。", NamedTextColor.RED);
                return;
            }
            JsonObject payload = new JsonObject();
            payload.addProperty("playerId", playerName);
            String uuid = knownUuid(playerName);
            if (uuid != null) {
                payload.addProperty("playerUuid", uuid);
            }
            payload.addProperty("actor", sender.getName());
            if (!plugin.sendRequest("admin_unbind_request", payload, sender)) {
                say(sender, "机器人后台当前未连接，请稍后重试。", NamedTextColor.RED);
            }
            return;
        }
        say(sender, "用法: /" + label + " admin bind <Matrix ID> <玩家名>  或  /" + label
                + " admin unbind <玩家名>", NamedTextColor.YELLOW);
    }

    /** UUID of an online or previously seen player, if the server knows it. */
    @SuppressWarnings("deprecation")
    private String knownUuid(String name) {
        Player online = plugin.getServer().getPlayerExact(name);
        if (online != null) {
            return online.getUniqueId().toString();
        }
        for (OfflinePlayer known : plugin.getServer().getOfflinePlayers()) {
            if (name.equalsIgnoreCase(known.getName())) {
                return known.getUniqueId().toString();
            }
        }
        return null;
    }

    private void sendHelp(CommandSender sender, String label) {
        List<String> lines = new ArrayList<>(List.of(
                "===== MatrixChatBridge 指令 =====",
                "/matrixbind <验证码>  绑定 Matrix 账号（先在 Matrix 房间发送 #bind 获取验证码）",
                "    一个 Matrix 账号可以绑定多个游戏账号；一个游戏账号只能绑定一个 Matrix 账号",
                "/matrixunbind  查看当前绑定；/matrixunbind confirm  解除绑定",
                "/matrixreg  申请 Matrix 账号邀请码（是否开放见服务器设置）",
                "/" + label + " help  显示本帮助"
        ));
        if (sender.hasPermission(ADMIN_PERMISSION)) {
            lines.addAll(List.of(
                    "----- 管理（" + ADMIN_PERMISSION + "）-----",
                    "/" + label + " status  连接状态",
                    "/" + label + " reconnect  立即重新连接机器人后台",
                    "/" + label + " reload  重新读取 config.yml",
                    "/" + label + " token generate  生成本服连接 token",
                    "/" + label + " admin bind <Matrix ID> <玩家名>  替玩家绑定（会替换原绑定）",
                    "/" + label + " admin unbind <玩家名>  解除玩家的绑定",
                    "占位符：%matrixbridge_bind_id%、%matrixbridge_bind_id_<玩家名>%（需 PlaceholderAPI）"
            ));
        }
        for (String line : lines) {
            say(sender, line, line.startsWith("/") ? NamedTextColor.AQUA : NamedTextColor.GOLD);
        }
    }

    @Override
    public List<String> onTabComplete(
            @NotNull CommandSender sender,
            @NotNull Command command,
            @NotNull String alias,
            @NotNull String[] args
    ) {
        boolean admin = sender.hasPermission(ADMIN_PERMISSION);
        if (args.length == 1) {
            String prefix = args[0].toLowerCase(Locale.ROOT);
            return SUBCOMMANDS.stream()
                    .filter(value -> admin || value.equals("help"))
                    .filter(value -> value.startsWith(prefix))
                    .toList();
        }
        if (!admin) {
            return List.of();
        }
        if (args.length == 2 && args[0].equalsIgnoreCase("token")) {
            return "generate".startsWith(args[1].toLowerCase(Locale.ROOT)) ? List.of("generate") : List.of();
        }
        if (args.length == 2 && args[0].equalsIgnoreCase("admin")) {
            String prefix = args[1].toLowerCase(Locale.ROOT);
            return List.of("bind", "unbind").stream().filter(value -> value.startsWith(prefix)).toList();
        }
        boolean nameSlot = (args.length == 4 && args[0].equalsIgnoreCase("admin") && args[1].equalsIgnoreCase("bind"))
                || (args.length == 3 && args[0].equalsIgnoreCase("admin") && args[1].equalsIgnoreCase("unbind"));
        if (nameSlot) {
            String prefix = args[args.length - 1].toLowerCase(Locale.ROOT);
            return plugin.getServer().getOnlinePlayers().stream()
                    .map(Player::getName)
                    .filter(name -> name.toLowerCase(Locale.ROOT).startsWith(prefix))
                    .toList();
        }
        return List.of();
    }
}
