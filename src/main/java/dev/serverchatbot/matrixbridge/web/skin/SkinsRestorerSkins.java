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

    private static String variant(SkinVariant variant) {
        return variant == SkinVariant.SLIM ? "slim" : "classic";
    }
}
