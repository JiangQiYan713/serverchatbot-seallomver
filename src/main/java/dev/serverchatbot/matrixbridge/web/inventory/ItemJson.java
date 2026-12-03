package dev.serverchatbot.matrixbridge.web.inventory;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import org.bukkit.Color;
import org.bukkit.enchantments.Enchantment;
import org.bukkit.inventory.ItemStack;
import org.bukkit.inventory.meta.Damageable;
import org.bukkit.inventory.meta.EnchantmentStorageMeta;
import org.bukkit.inventory.meta.ItemMeta;
import org.bukkit.inventory.meta.LeatherArmorMeta;
import org.bukkit.inventory.meta.PotionMeta;

import java.lang.reflect.Method;
import java.util.List;
import java.util.Map;
import java.util.function.UnaryOperator;

/** What the website needs to draw an item: id, count, name, lore, model hints. */
public final class ItemJson {
    private static final int MAX_LORE_LINES = 12;
    private static final int MAX_TEXT = 200;

    private ItemJson() {
    }

    /** {@code plain} turns legacy §-formatted text into plain text. */
    public static JsonArray slots(ItemStack[] contents, UnaryOperator<String> plain) {
        JsonArray result = new JsonArray();
        for (int slot = 0; slot < contents.length; slot++) {
            ItemStack item = contents[slot];
            if (item == null || item.getType().isAir() || item.getAmount() <= 0) {
                continue;
            }
            JsonObject entry = item(item, plain);
            entry.addProperty("slot", slot);
            result.add(entry);
        }
        return result;
    }

    public static JsonObject item(ItemStack item, UnaryOperator<String> plain) {
        JsonObject result = new JsonObject();
        result.addProperty("id", item.getType().getKey().toString());
        result.addProperty("count", item.getAmount());
        short maxDurability = item.getType().getMaxDurability();
        ItemMeta meta = item.getItemMeta();
        if (meta == null) {
            return result;
        }
        if (meta.hasDisplayName()) {
            result.addProperty("name", clip(plain.apply(meta.getDisplayName())));
        }
        if (meta.hasLore()) {
            JsonArray lore = new JsonArray();
            List<String> lines = meta.getLore();
            for (int i = 0; lines != null && i < Math.min(lines.size(), MAX_LORE_LINES); i++) {
                lore.add(clip(plain.apply(lines.get(i))));
            }
            result.add("lore", lore);
        }
        Map<Enchantment, Integer> enchants = meta instanceof EnchantmentStorageMeta stored
                ? stored.getStoredEnchants() : meta.getEnchants();
        if (!enchants.isEmpty()) {
            JsonArray list = new JsonArray();
            enchants.forEach((enchantment, level) -> {
                JsonObject entry = new JsonObject();
                entry.addProperty("id", enchantment.getKey().toString());
                entry.addProperty("level", level);
                list.add(entry);
            });
            result.add("enchantments", list);
            result.addProperty("glint", true);
        }
        if (meta instanceof Damageable damageable && maxDurability > 0 && damageable.hasDamage()) {
            result.addProperty("damage", damageable.getDamage());
            result.addProperty("maxDamage", maxDurability);
        }
        try {
            if (meta.hasCustomModelData()) {
                result.addProperty("customModelData", meta.getCustomModelData());
            }
        } catch (RuntimeException | LinkageError ignored) {
            // removed or changed on some future server version
        }
        String itemModel = itemModel(meta);
        if (itemModel != null) {
            result.addProperty("itemModel", itemModel);
        }
        Color color = null;
        if (meta instanceof LeatherArmorMeta leather) {
            color = leather.getColor();
        } else if (meta instanceof PotionMeta potion && potion.hasColor()) {
            color = potion.getColor();
        }
        if (color != null) {
            result.addProperty("color", color.asRGB());
        }
        return result;
    }

    /** ItemMeta#getItemModel (the item_model component, 1.21.2+), by reflection. */
    private static String itemModel(ItemMeta meta) {
        try {
            Method has = meta.getClass().getMethod("hasItemModel");
            if (!(boolean) has.invoke(meta)) {
                return null;
            }
            Object key = meta.getClass().getMethod("getItemModel").invoke(meta);
            return key == null ? null : key.toString();
        } catch (ReflectiveOperationException | RuntimeException | LinkageError unavailable) {
            return null;
        }
    }

    private static String clip(String text) {
        return text.length() > MAX_TEXT ? text.substring(0, MAX_TEXT) : text;
    }
}
