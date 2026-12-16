package dev.serverchatbot.matrixbridge.web.skin;

import com.google.gson.JsonObject;
import net.skinsrestorer.api.PropertyUtils;
import net.skinsrestorer.api.SkinsRestorer;
import net.skinsrestorer.api.SkinsRestorerProvider;
import net.skinsrestorer.api.connections.model.MineSkinResponse;
import net.skinsrestorer.api.property.SkinIdentifier;
import net.skinsrestorer.api.property.SkinProperty;
import net.skinsrestorer.api.property.SkinVariant;

import com.google.gson.JsonArray;
import net.skinsrestorer.api.storage.SkinStorage;

import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.UUID;
import java.util.regex.Pattern;

/**
 * Skins through SkinsRestorer. On an offline-mode server this is the only
 * source that knows which skin a player actually uses (Mojang lookups by
 * name return whoever owns that name on Mojang's side).
 *
 * <p>Only loaded when SkinsRestorer is enabled. The calls may hit the
 * network (Mojang, MineSkin), so run them off the server thread, except
 * {@link #applyOnline}. Free of Bukkit classes: the proxy plugin (2.6.0) uses it too.
 */
public final class SkinsRestorerSkins {
    private SkinsRestorerSkins() {
    }

    private static SkinsRestorer api() {
        return SkinsRestorerProvider.get();
    }

    /** The skin SkinsRestorer gives this player now: {url, variant} or found=false. */
    public static JsonObject current(UUID id, String name) throws Exception {
        Optional<SkinProperty> property = api().getPlayerStorage().getSkinForPlayer(id, name);
        JsonObject result = new JsonObject();
        if (property.isEmpty()) {
            result.addProperty("found", false);
            return result;
        }
        result.addProperty("found", true);
        result.addProperty("url", PropertyUtils.getSkinTextureUrl(property.get()));
        result.addProperty("variant", variant(PropertyUtils.getSkinVariant(property.get())));
        return result;
    }

    /**
     * The skin SkinsRestorer has stored for this player (set with /skin or
     * by the website), without asking Mojang: {found, url, variant, value,
     * signature, skin}. Players who never set one have found=false.
     */
    public static JsonObject stored(UUID id) throws Exception {
        SkinsRestorer api = api();
        JsonObject result = new JsonObject();
        Optional<SkinIdentifier> identifier = api.getPlayerStorage().getSkinIdOfPlayer(id);
        Optional<SkinProperty> property = identifier.isEmpty() ? Optional.empty()
                : api.getSkinStorage().getSkinDataByIdentifier(identifier.get());
        if (property.isEmpty()) {
            result.addProperty("found", false);
            return result;
        }
        result.addProperty("found", true);
        result.addProperty("skin", identifier.get().getIdentifier());
        result.addProperty("url", PropertyUtils.getSkinTextureUrl(property.get()));
        result.addProperty("variant", variant(PropertyUtils.getSkinVariant(property.get())));
        result.addProperty("value", property.get().getValue());
        result.addProperty("signature", property.get().getSignature());
        return result;
    }

    /**
     * Stores the skin as a SkinsRestorer custom skin and makes it the
     * player's skin. A texture Mojang already signed (value + signature from
     * an earlier upload) is used as it is; otherwise MineSkin signs the PNG.
     * Returns the texture URL and the signed value for next time.
     */
    public static JsonObject store(UUID id, byte[] png, boolean slim, String value, String signature) throws Exception {
        SkinsRestorer api = api();
        SkinProperty property;
        if (value != null && !value.isEmpty() && signature != null && !signature.isEmpty()) {
            property = SkinProperty.of(value, signature);
        } else {
            MineSkinResponse response = api.getMineSkinAPI().genSkin(png, slim ? SkinVariant.SLIM : SkinVariant.CLASSIC);
            property = response.getProperty();
        }
        String skinName = "mcweb" + HexFormat.of().formatHex(java.security.MessageDigest
                .getInstance("SHA-256").digest(png), 0, 8);
        api.getSkinStorage().setCustomSkinData(skinName, property);
        api.getPlayerStorage().setSkinIdOfPlayer(id, SkinIdentifier.ofCustom(skinName));
        JsonObject result = new JsonObject();
        result.addProperty("skin", skinName);
        result.addProperty("url", PropertyUtils.getSkinTextureUrl(property));
        result.addProperty("variant", variant(PropertyUtils.getSkinVariant(property)));
        result.addProperty("value", property.getValue());
        result.addProperty("signature", property.getSignature());
        return result;
    }

    /** Re-sends the stored skin to an online player and everyone who sees them
     * ({@code type}: Bukkit's Player, or BungeeCord's ProxiedPlayer on the proxy). */
    public static <P> void applyOnline(Class<P> type, P player) throws Exception {
        api().getSkinApplier(type).applySkin(player);
    }

    // ------------------------------------------------------------ server library

    /** Skin names the website accepts: SkinsRestorer lower-cases names and uses
     * them as file names and in {@code /skin <name>}, so keep them simple. */
    public static final Pattern LIBRARY_NAME = Pattern.compile("[a-z0-9_-]{2,24}");
    private static final int MAX_LIBRARY = 2000;

    /**
     * Names of all custom skins. The public API cannot list them, so this asks
     * SkinsRestorer's storage adapter (file or MySQL) through reflection, the
     * same call its /skins menu uses.
     */
    public static List<String> customNames() throws ReflectiveOperationException {
        SkinStorage storage = api().getSkinStorage();
        Field field = null;
        for (Class<?> type = storage.getClass(); type != null && field == null; type = type.getSuperclass()) {
            try {
                field = type.getDeclaredField("adapterReference");
            } catch (NoSuchFieldException next) {
                // keep looking in the superclass
            }
        }
        if (field == null) {
            throw new NoSuchFieldException("adapterReference");
        }
        field.setAccessible(true);
        Object reference = field.get(storage);
        Object adapter = reference.getClass().getMethod("get").invoke(reference);
        Method total = method(adapter.getClass(), "getTotalCustomSkins");
        Method page = method(adapter.getClass(), "getCustomGUISkins", int.class, int.class);
        int count = Math.min(MAX_LIBRARY, (int) total.invoke(adapter));
        List<String> names = new ArrayList<>();
        for (Object entry : (List<?>) page.invoke(adapter, 0, count)) {
            Object identifier = method(entry.getClass(), "skinIdentifier").invoke(entry);
            names.add(((SkinIdentifier) identifier).getIdentifier());
        }
        return names;
    }

    private static Method method(Class<?> type, String name, Class<?>... parameters) throws NoSuchMethodException {
        Method method = type.getMethod(name, parameters);
        method.setAccessible(true);
        return method;
    }

    /** Every custom skin: name, texture URL and arm model. */
    public static JsonObject library() throws Exception {
        JsonArray skins = new JsonArray();
        SkinStorage storage = api().getSkinStorage();
        for (String name : customNames()) {
            Optional<SkinProperty> property = storage.getSkinDataByIdentifier(SkinIdentifier.ofCustom(name));
            if (property.isEmpty()) {
                continue;
            }
            JsonObject entry = new JsonObject();
            entry.addProperty("name", name);
            entry.addProperty("url", PropertyUtils.getSkinTextureUrl(property.get()));
            entry.addProperty("variant", variant(PropertyUtils.getSkinVariant(property.get())));
            skins.add(entry);
        }
        JsonObject result = new JsonObject();
        result.add("skins", skins);
        return result;
    }

    /**
     * Adds a custom skin named {@code name}: refuses a taken name, has MineSkin
     * sign the PNG, then refuses a texture another custom skin already has.
     */
    public static JsonObject addToLibrary(String name, byte[] png, boolean slim) throws Exception {
        String key = name.toLowerCase(Locale.ROOT);
        if (!LIBRARY_NAME.matcher(key).matches()) {
            throw new IllegalArgumentException("皮肤名称只能用 2–24 个英文字母、数字、_ 或 -");
        }
        SkinsRestorer api = api();
        SkinStorage storage = api.getSkinStorage();
        List<String> names = customNames();
        if (names.contains(key)) {
            throw new IllegalArgumentException("服务器上已经有名为 " + key + " 的皮肤");
        }
        MineSkinResponse response = api.getMineSkinAPI().genSkin(png, slim ? SkinVariant.SLIM : SkinVariant.CLASSIC);
        SkinProperty property = response.getProperty();
        String url = PropertyUtils.getSkinTextureUrl(property);
        for (String other : names) {
            Optional<SkinProperty> existing = storage.getSkinDataByIdentifier(SkinIdentifier.ofCustom(other));
            if (existing.isPresent() && url.equals(PropertyUtils.getSkinTextureUrl(existing.get()))) {
                throw new IllegalArgumentException("服务器上的皮肤 " + other + " 与它的内容完全相同");
            }
        }
        storage.setCustomSkinData(key, property);
        JsonObject result = new JsonObject();
        result.addProperty("name", key);
        result.addProperty("url", url);
        result.addProperty("variant", variant(PropertyUtils.getSkinVariant(property)));
        return result;
    }

    public static JsonObject removeFromLibrary(String name) throws Exception {
        String key = name.toLowerCase(Locale.ROOT);
        if (!customNames().contains(key)) {
            throw new IllegalArgumentException("服务器上没有名为 " + key + " 的皮肤");
        }
        api().getSkinStorage().removeSkinData(SkinIdentifier.ofCustom(key));
        JsonObject result = new JsonObject();
        result.addProperty("name", key);
        result.addProperty("removed", true);
        return result;
    }

    private static String variant(SkinVariant variant) {
        return variant == SkinVariant.SLIM ? "slim" : "classic";
    }
}
