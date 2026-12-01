package dev.serverchatbot.matrixbridge.skin;

import com.destroystokyo.paper.profile.ProfileProperty;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import org.bukkit.entity.Player;

import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.regex.Pattern;

/**
 * Reads the skin a player is shown with on this server.
 *
 * <p>SkinsRestorer (and any other skin plugin) works by writing a
 * {@code textures} property into the player's game profile; online-mode
 * servers get the same property from Mojang. Reading the profile therefore
 * covers both without depending on a skin plugin's API.
 */
public final class SkinTextures {
    private static final Pattern TRUSTED_URL =
            Pattern.compile("https?://textures\\.minecraft\\.net/texture/[0-9a-fA-F]{32,128}");

    private SkinTextures() {
    }

    /** The skin texture URL, or null when the profile carries no skin. */
    public static String skinUrl(Player player) {
        for (ProfileProperty property : player.getPlayerProfile().getProperties()) {
            if ("textures".equals(property.getName())) {
                return decode(property.getValue());
            }
        }
        return null;
    }

    /** Decodes a base64 {@code textures} property value to its skin URL. */
    public static String decode(String value) {
        if (value == null || value.isEmpty()) {
            return null;
        }
        try {
            String json = new String(Base64.getDecoder().decode(value), StandardCharsets.UTF_8);
            JsonObject root = JsonParser.parseString(json).getAsJsonObject();
            JsonObject textures = root.getAsJsonObject("textures");
            JsonObject skin = textures == null ? null : textures.getAsJsonObject("SKIN");
            JsonElement url = skin == null ? null : skin.get("url");
            if (url == null || !url.isJsonPrimitive()) {
                return null;
            }
            String text = url.getAsString();
            return TRUSTED_URL.matcher(text).matches() ? text : null;
        } catch (RuntimeException exception) {
            return null;
        }
    }
}
