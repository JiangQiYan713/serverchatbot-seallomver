package dev.serverchatbot.matrixbridge.web.inventory;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.web.Players;
import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;

import java.util.Locale;
import java.util.Map;

/** web.inventory: inventory and ender chest of an online player, or an offline one loaded by OpenInv. Server thread. */
public final class InventoryReader {
    private final MatrixBridgePlugin plugin;

    public InventoryReader(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    public JsonObject read(JsonObject data) throws ReflectiveOperationException {
        String name = Players.name(data);
        OfflinePlayer player = Players.find(name);
        JsonObject result = new JsonObject();
        result.addProperty("name", name);
        if (player == null || (!player.isOnline() && !player.hasPlayedBefore())) {
            result.addProperty("available", false);
            result.addProperty("reason", "该玩家从未进入过服务器");
            return result;
        }
        boolean online = player.isOnline();
        JsonObject contents = OpenInvAccess.withPlayer(player, loaded -> {
            JsonObject inventories = new JsonObject();
            inventories.add("inventory", ItemJson.slots(loaded.getInventory().getContents(), plugin::plainLegacy));
            inventories.add("enderChest", ItemJson.slots(loaded.getEnderChest().getContents(), plugin::plainLegacy));
            inventories.addProperty("selectedSlot", loaded.getInventory().getHeldItemSlot());
            return inventories;
        });
        result.addProperty("name", player.getName() == null ? name : player.getName());
        result.addProperty("online", online);
        if (contents == null) {
            result.addProperty("available", false);
            result.addProperty("reason", OpenInvAccess.available()
                    ? "OpenInv 未能读取该玩家的存档（可能关闭了离线访问）"
                    : "玩家不在线；查看离线玩家的背包需要服务器安装 OpenInv");
            return result;
        }
        result.addProperty("available", true);
        result.addProperty("source", online ? "online" : "openinv");
        contents.entrySet().forEach(entry -> result.add(entry.getKey(), entry.getValue()));
        return result;
    }
}
