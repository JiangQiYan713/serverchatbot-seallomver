package dev.serverchatbot.matrixbridge.web.skin;

import com.google.gson.JsonObject;
import net.skinsrestorer.api.PropertyUtils;
import net.skinsrestorer.api.SkinsRestorer;
import net.skinsrestorer.api.SkinsRestorerProvider;
import net.skinsrestorer.api.connections.model.MineSkinResponse;
import net.skinsrestorer.api.property.SkinIdentifier;
import net.skinsrestorer.api.property.SkinProperty;
import net.skinsrestorer.api.property.SkinVariant;
import org.bukkit.entity.Player;

import java.util.HexFormat;
import java.util.Optional;
import java.util.UUID;

/**
 * Skins through SkinsRestorer. On an offline-mode server this is the only
 * source that knows which skin a player actually uses (Mojang lookups by
 * name return whoever owns that name on Mojang's side).
 *
 * <p>Only loaded when SkinsRestorer is enabled. The calls may hit the
 * network (Mojang, MineSkin), so run them off the server thread, except
 * {@link #applyOnline}.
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
     * Has MineSkin sign the PNG, stores it as a SkinsRestorer custom skin and
     * makes it the player's skin. Returns the texture URL Mojang assigned.
     */
    public static JsonObject store(UUID id, byte[] png, boolean slim) throws Exception {
        SkinsRestorer api = api();
        MineSkinResponse response = api.getMineSkinAPI().genSkin(png, slim ? SkinVariant.SLIM : SkinVariant.CLASSIC);
        SkinProperty property = response.getProperty();
        String skinName = "mcweb" + HexFormat.of().formatHex(java.security.MessageDigest
                .getInstance("SHA-256").digest(png), 0, 8);
        api.getSkinStorage().setCustomSkinData(skinName, property);
        api.getPlayerStorage().setSkinIdOfPlayer(id, SkinIdentifier.ofCustom(skinName));
        JsonObject result = new JsonObject();
        result.addProperty("skin", skinName);
        result.addProperty("url", PropertyUtils.getSkinTextureUrl(property));
        result.addProperty("variant", variant(PropertyUtils.getSkinVariant(property)));
        return result;
    }

    /** Re-sends the stored skin to an online player and everyone who sees them. */
    public static void applyOnline(Player player) throws Exception {
        api().getSkinApplier(Player.class).applySkin(player);
    }

    private static String variant(SkinVariant variant) {
        return variant == SkinVariant.SLIM ? "slim" : "classic";
    }
}
