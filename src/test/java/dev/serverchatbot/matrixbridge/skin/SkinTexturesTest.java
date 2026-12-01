package dev.serverchatbot.matrixbridge.skin;

import org.junit.jupiter.api.Test;

import java.nio.charset.StandardCharsets;
import java.util.Base64;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;

class SkinTexturesTest {
    private static String encode(String json) {
        return Base64.getEncoder().encodeToString(json.getBytes(StandardCharsets.UTF_8));
    }

    @Test
    void decodesSkinUrlFromTexturesProperty() {
        String url = "http://textures.minecraft.net/texture/" + "ab".repeat(32);
        String value = encode("{\"timestamp\":1,\"profileName\":\"Steve\",\"textures\":{\"SKIN\":{\"url\":\"" + url + "\"}}}");
        assertEquals(url, SkinTextures.decode(value));
    }

    @Test
    void rejectsUntrustedHostsAndBrokenData() {
        assertNull(SkinTextures.decode(encode("{\"textures\":{\"SKIN\":{\"url\":\"https://evil.example/texture/abcd\"}}}")));
        assertNull(SkinTextures.decode(encode("{\"textures\":{}}")));
        assertNull(SkinTextures.decode("not base64 !!"));
        assertNull(SkinTextures.decode(null));
    }
}
