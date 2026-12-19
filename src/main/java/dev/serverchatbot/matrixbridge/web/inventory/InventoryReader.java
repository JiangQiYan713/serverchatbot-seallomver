package dev.serverchatbot.matrixbridge.web.inventory;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import dev.serverchatbot.matrixbridge.web.Players;
import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.entity.Player;

import org.bukkit.inventory.ItemStack;

import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;

/** web.inventory: inventory and ender chest of an online player, or an offline one loaded by OpenInv. Server thread. */
public final class InventoryReader {
    private final MatrixBridgePlugin plugin;

    public InventoryReader(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    /**
     * Server thread. Completes at once, or (with Slimefun backpacks in the
     * inventory) once their contents are loaded, on the server thread.
     */
    public CompletableFuture<JsonObject> readWithBackpacks(JsonObject data) throws ReflectiveOperationException {
        List<SlimefunBackpacks.Found> backpacks = new ArrayList<>();
        JsonObject result = read(data, backpacks);
        if (backpacks.isEmpty()) {
            return CompletableFuture.completedFuture(result);
        }
        return SlimefunBackpacks.fill(plugin, backpacks).thenApply(ignored -> result);
    }

    private static void findBackpacks(JsonArray entries, ItemStack[] contents, List<SlimefunBackpacks.Found> found) {
        for (JsonElement element : entries) {
            JsonObject entry = element.getAsJsonObject();
            if (!entry.has("slimefun") || !SlimefunBackpacks.isBackpack(entry.get("slimefun").getAsString())) {
                continue;
            }
            int slot = entry.get("slot").getAsInt();
            if (slot >= 0 && slot < contents.length && contents[slot] != null) {
                found.add(new SlimefunBackpacks.Found(entry, contents[slot].clone()));
            }
        }
    }

    public JsonObject read(JsonObject data) throws ReflectiveOperationException {
        return read(data, null);
    }

    private JsonObject read(JsonObject data, List<SlimefunBackpacks.Found> backpacks) throws ReflectiveOperationException {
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
            ItemStack[] main = loaded.getInventory().getContents();
            ItemStack[] ender = loaded.getEnderChest().getContents();
            JsonArray mainJson = ItemJson.slots(main, dev.serverchatbot.matrixbridge.placeholder.Placeholders::plainLegacy);
            JsonArray enderJson = ItemJson.slots(ender, dev.serverchatbot.matrixbridge.placeholder.Placeholders::plainLegacy);
            if (backpacks != null && SlimefunBackpacks.available()) {
                findBackpacks(mainJson, main, backpacks);
                findBackpacks(enderJson, ender, backpacks);
            }
            inventories.add("inventory", mainJson);
            inventories.add("enderChest", enderJson);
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
