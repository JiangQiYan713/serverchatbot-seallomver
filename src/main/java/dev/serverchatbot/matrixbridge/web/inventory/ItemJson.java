package dev.serverchatbot.matrixbridge.web.inventory;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import org.bukkit.Color;
import org.bukkit.NamespacedKey;
import org.bukkit.block.BlockState;
import org.bukkit.block.ShulkerBox;
import org.bukkit.block.banner.Pattern;
import org.bukkit.enchantments.Enchantment;
import org.bukkit.inventory.ItemFlag;
import org.bukkit.inventory.ItemStack;
import org.bukkit.inventory.meta.BannerMeta;
import org.bukkit.inventory.meta.BlockStateMeta;
import org.bukkit.inventory.meta.BundleMeta;
import org.bukkit.inventory.meta.Damageable;
import org.bukkit.inventory.meta.EnchantmentStorageMeta;
import org.bukkit.inventory.meta.FireworkEffectMeta;
import org.bukkit.inventory.meta.ItemMeta;
import org.bukkit.inventory.meta.LeatherArmorMeta;
import org.bukkit.inventory.meta.PotionMeta;
import org.bukkit.inventory.meta.SkullMeta;
import org.bukkit.persistence.PersistentDataType;
import org.bukkit.potion.PotionEffect;
import org.bukkit.potion.PotionType;
import org.bukkit.profile.PlayerProfile;

import java.lang.reflect.Method;
import java.net.URL;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.function.UnaryOperator;

/**
 * What the website needs to draw an item: id, count, name, lore, model hints,
 * plus what a player sees when hovering or opening it in game: enchantment
 * glint (also for hidden enchantments, enchanted books and the glint override
 * component), potion effects and colour, the skin of a player head, the
 * contents of shulker boxes and bundles, and the Slimefun item id.
 */
public final class ItemJson {
    private static final int MAX_LORE_LINES = 12;
    private static final int MAX_TEXT = 200;
    /** Colour of a potion without effects (water), as the game draws it. */
    private static final int WATER = 0x385DC6;
    private static final NamespacedKey SLIMEFUN_ITEM = new NamespacedKey("slimefun", "slimefun_item");

    private ItemJson() {
    }

    /** {@code plain} turns legacy §-formatted text into plain text. */
    public static JsonArray slots(ItemStack[] contents, UnaryOperator<String> plain) {
        return slots(contents, plain, 0);
    }

    private static JsonArray slots(ItemStack[] contents, UnaryOperator<String> plain, int depth) {
        JsonArray result = new JsonArray();
        for (int slot = 0; slot < contents.length; slot++) {
            ItemStack item = contents[slot];
            if (item == null || item.getType().isAir() || item.getAmount() <= 0) {
                continue;
            }
            JsonObject entry = item(item, plain, depth);
            entry.addProperty("slot", slot);
            result.add(entry);
        }
        return result;
    }

    public static JsonObject item(ItemStack item, UnaryOperator<String> plain) {
        return item(item, plain, 0);
    }

    private static JsonObject item(ItemStack item, UnaryOperator<String> plain, int depth) {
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
        } else {
            String itemName = itemName(meta);
            if (itemName != null) {
                result.addProperty("name", clip(plain.apply(itemName)));
            }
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
            if (meta.hasItemFlag(ItemFlag.HIDE_ENCHANTS) || hidesStored(meta)) {
                result.addProperty("enchantmentsHidden", true);
            }
        }
        Boolean glint = glintOverride(meta);
        if (glint != null) {
            result.addProperty("glint", glint);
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
        } else if (meta instanceof PotionMeta potion) {
            color = potion(potion, result);
        } else if (meta instanceof FireworkEffectMeta star && star.hasEffect()) {
            color = average(star.getEffect().getColors());
        }
        if (color != null) {
            result.addProperty("color", color.asRGB());
        }
        if (meta instanceof SkullMeta skull) {
            skull(skull, result);
        }
        if (meta instanceof BannerMeta banner) {
            banner(banner, result);
        }
        if (depth == 0) {
            JsonArray contents = contents(meta, plain);
            if (contents != null) {
                result.add("contents", contents);
            }
        }
        try {
            String slimefun = meta.getPersistentDataContainer().get(SLIMEFUN_ITEM, PersistentDataType.STRING);
            if (slimefun != null && !slimefun.isBlank()) {
                result.addProperty("slimefun", clip(slimefun));
            }
        } catch (RuntimeException ignored) {
            // a value of another type under that key
        }
        return result;
    }

    /** Shulker box or bundle contents; null for other items. */
    private static JsonArray contents(ItemMeta meta, UnaryOperator<String> plain) {
        try {
            if (meta instanceof BlockStateMeta blockMeta && blockMeta.hasBlockState()) {
                BlockState state = blockMeta.getBlockState();
                if (state instanceof ShulkerBox box) {
                    return slots(box.getInventory().getContents(), plain, 1);
                }
            }
            if (meta instanceof BundleMeta bundle && bundle.hasItems()) {
                return slots(bundle.getItems().toArray(new ItemStack[0]), plain, 1);
            }
        } catch (RuntimeException | LinkageError unavailable) {
            // bundles are experimental before 1.21.2 on some servers
        }
        return null;
    }

    /** Potion type, effects and the colour the game gives the bottle. */
    private static Color potion(PotionMeta potion, JsonObject result) {
        List<PotionEffect> effects = new ArrayList<>();
        try {
            PotionType type = potion.getBasePotionType();
            if (type != null) {
                result.addProperty("potion", type.getKey().toString());
                effects.addAll(type.getPotionEffects());
            }
        } catch (RuntimeException | LinkageError older) {
            // before 1.20.2 there is no base potion type
        }
        effects.addAll(potion.getCustomEffects());
        if (!effects.isEmpty()) {
            JsonArray list = new JsonArray();
            for (PotionEffect effect : effects) {
                JsonObject entry = new JsonObject();
                entry.addProperty("id", effect.getType().getKey().toString());
                entry.addProperty("amplifier", effect.getAmplifier());
                entry.addProperty("duration", effect.getDuration());
                list.add(entry);
            }
            result.add("effects", list);
        }
        if (potion.hasColor()) {
            return potion.getColor();
        }
        // The game mixes the effect colours, weighted by level.
        double red = 0, green = 0, blue = 0, weight = 0;
        for (PotionEffect effect : effects) {
            Color effectColor;
            try {
                effectColor = effect.getType().getColor();
            } catch (RuntimeException | LinkageError unknown) {
                continue;
            }
            int level = effect.getAmplifier() + 1;
            red += effectColor.getRed() * level;
            green += effectColor.getGreen() * level;
            blue += effectColor.getBlue() * level;
            weight += level;
        }
        if (weight == 0) {
            return Color.fromRGB(WATER);
        }
        return Color.fromRGB((int) (red / weight), (int) (green / weight), (int) (blue / weight));
    }

    /** The skin texture of a player head (textures.minecraft.net), and its owner. */
    private static void skull(SkullMeta skull, JsonObject result) {
        try {
            PlayerProfile profile = skull.getOwnerProfile();
            if (profile == null) {
                return;
            }
            if (profile.getName() != null) {
                result.addProperty("headOwner", clip(profile.getName()));
            }
            URL skin = profile.getTextures().getSkin();
            if (skin != null) {
                result.addProperty("headSkin", skin.toString());
            }
        } catch (RuntimeException | LinkageError unavailable) {
            // profiles appeared in 1.18.1
        }
    }

    private static boolean hidesStored(ItemMeta meta) {
        for (String name : new String[]{"HIDE_STORED_ENCHANTS", "HIDE_ADDITIONAL_TOOLTIP"}) {
            try {
                if (meta instanceof EnchantmentStorageMeta && meta.hasItemFlag(ItemFlag.valueOf(name))) {
                    return true;
                }
            } catch (IllegalArgumentException missing) {
                // flag renamed on this server version
            }
        }
        return false;
    }

    /** The enchantment_glint_override component (1.20.5+): null when unset. */
    private static Boolean glintOverride(ItemMeta meta) {
        try {
            return meta.hasEnchantmentGlintOverride() ? meta.getEnchantmentGlintOverride() : null;
        } catch (RuntimeException | LinkageError older) {
            return null;
        }
    }

    /** The item_name component (1.20.5+): the name plugins give items without italics. */
    private static String itemName(ItemMeta meta) {
        try {
            return meta.hasItemName() ? meta.getItemName() : null;
        } catch (RuntimeException | LinkageError older) {
            return null;
        }
    }

    /** Banner layers: [{"pattern": "minecraft:stripe_bottom", "color": "red"}…]. */
    private static void banner(BannerMeta banner, JsonObject result) {
        try {
            JsonArray layers = new JsonArray();
            for (Pattern pattern : banner.getPatterns()) {
                JsonObject layer = new JsonObject();
                layer.addProperty("pattern", pattern.getPattern().getKey().toString());
                layer.addProperty("color", pattern.getColor().name().toLowerCase(java.util.Locale.ROOT));
                layers.add(layer);
            }
            result.add("patterns", layers);
        } catch (RuntimeException | LinkageError unsupported) {
            // pattern registry changed on this server version: show the plain banner
        }
    }

    /** The colour the game gives a firework star: the average of its colours. */
    static Color average(List<Color> colors) {
        if (colors == null || colors.isEmpty()) {
            return null;
        }
        int red = 0;
        int green = 0;
        int blue = 0;
        for (Color color : colors) {
            red += color.getRed();
            green += color.getGreen();
            blue += color.getBlue();
        }
        int count = colors.size();
        return Color.fromRGB(red / count, green / count, blue / count);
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
