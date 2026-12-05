package dev.serverchatbot.matrixbridge.web.pack;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import org.bukkit.Bukkit;

import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/**
 * Resource pack zips on this server that the website may read to draw item
 * icons (web.pack.list / web.pack.read). Packs sent by plugins never pass
 * through server.properties, so the zips they generate are found at their
 * usual places; website.resource-packs adds more. Only files from this list
 * can be read: the request names an index, never a path. Any thread.
 */
public final class ResourcePacks {
    public static final int MAX_CHUNK = 32 * 1024;
    /** Where resource pack plugins write the pack they send to players. */
    private static final Map<String, String> KNOWN = new LinkedHashMap<>();

    static {
        KNOWN.put("plugins/ItemsAdder/output/generated.zip", "ItemsAdder");
        KNOWN.put("plugins/Oraxen/pack/pack.zip", "Oraxen");
        KNOWN.put("plugins/Nexo/pack/pack.zip", "Nexo");
        KNOWN.put("plugins/CraftEngine/generated/resource_pack.zip", "CraftEngine");
        KNOWN.put("plugins/ModelEngine/resource pack.zip", "ModelEngine");
    }

    private final MatrixBridgePlugin plugin;
    private final Map<Path, String> hashes = new java.util.concurrent.ConcurrentHashMap<>();

    public ResourcePacks(MatrixBridgePlugin plugin) {
        this.plugin = plugin;
    }

    private record Pack(Path path, String name, String source) {
    }

    private List<Pack> packs() {
        Path root = Bukkit.getWorldContainer().toPath().toAbsolutePath().normalize();
        List<Pack> result = new ArrayList<>();
        Map<String, String> wanted = new LinkedHashMap<>(KNOWN);
        for (String configured : plugin.bridgeConfig().website().resourcePacks()) {
            wanted.put(configured, "config");
        }
        for (Map.Entry<String, String> entry : wanted.entrySet()) {
            Path path = root.resolve(entry.getKey()).normalize();
            if (!path.startsWith(root) || !path.getFileName().toString().toLowerCase().endsWith(".zip")) {
                continue;  // only zips inside the server folder
            }
            if (Files.isRegularFile(path) && result.stream().noneMatch(p -> p.path().equals(path))) {
                result.add(new Pack(path, root.relativize(path).toString().replace('\\', '/'), entry.getValue()));
            }
        }
        return result;
    }

    public JsonObject list() throws IOException, NoSuchAlgorithmException {
        JsonArray list = new JsonArray();
        List<Pack> packs = packs();
        for (int index = 0; index < packs.size(); index++) {
            Pack pack = packs.get(index);
            JsonObject entry = new JsonObject();
            entry.addProperty("id", index);
            entry.addProperty("path", pack.name());
            entry.addProperty("source", pack.source());
            entry.addProperty("size", Files.size(pack.path()));
            entry.addProperty("modified", Files.getLastModifiedTime(pack.path()).toMillis());
            entry.addProperty("sha1", sha1(pack.path()));
            list.add(entry);
        }
        JsonObject result = new JsonObject();
        result.add("packs", list);
        return result;
    }

    /** SHA-1 of a pack, cached by (path, size, modified). */
    private String sha1(Path path) throws IOException, NoSuchAlgorithmException {
        String stamp = Files.size(path) + "|" + Files.getLastModifiedTime(path).toMillis();
        String cached = hashes.get(path);
        if (cached != null && cached.startsWith(stamp + "|")) {
            return cached.substring(stamp.length() + 1);
        }
        MessageDigest digest = MessageDigest.getInstance("SHA-1");
        try (InputStream input = Files.newInputStream(path)) {
            byte[] buffer = new byte[65_536];
            for (int read; (read = input.read(buffer)) > 0; ) {
                digest.update(buffer, 0, read);
            }
        }
        String hash = HexFormat.of().formatHex(digest.digest());
        hashes.put(path, stamp + "|" + hash);
        return hash;
    }

    /** One chunk (≤ 32 KB, below the WebSocket frame limit) of pack {@code id}. */
    public JsonObject read(JsonObject data) throws IOException {
        List<Pack> packs = packs();
        int id = data.has("id") ? data.get("id").getAsInt() : -1;
        if (id < 0 || id >= packs.size()) {
            throw new IllegalArgumentException("没有这个资源包");
        }
        Path path = packs.get(id).path();
        long offset = Math.max(0, data.has("offset") ? data.get("offset").getAsLong() : 0);
        int length = Math.min(MAX_CHUNK, Math.max(1, data.has("length") ? data.get("length").getAsInt() : MAX_CHUNK));
        try (RandomAccessFile file = new RandomAccessFile(path.toFile(), "r")) {
            long size = file.length();
            byte[] buffer = new byte[(int) Math.max(0, Math.min(length, size - offset))];
            file.seek(Math.min(offset, size));
            file.readFully(buffer);
            JsonObject result = new JsonObject();
            result.addProperty("size", size);
            result.addProperty("offset", offset);
            result.addProperty("data", Base64.getEncoder().encodeToString(buffer));
            result.addProperty("eof", offset + buffer.length >= size);
            return result;
        }
    }
}
