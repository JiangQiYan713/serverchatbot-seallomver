package dev.serverchatbot.matrixbridge.web.files;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.web.Players;
import org.bukkit.Bukkit;
import org.bukkit.OfflinePlayer;
import org.bukkit.World;
import org.bukkit.entity.Player;

import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Base64;
import java.util.LinkedHashMap;
import java.util.Map;
import java.util.UUID;

/**
 * A player's own data files for website exports (web.files.list /
 * web.files.read). Only these files of the main world can be read, chosen
 * by the player's UUID, never by a path from the request:
 * playerdata/&lt;uuid&gt;.dat (NBT: inventory, position, attributes…),
 * stats/&lt;uuid&gt;.json, advancements/&lt;uuid&gt;.json.
 */
public final class PlayerFiles {
    public static final int MAX_CHUNK = 32 * 1024;

    private PlayerFiles() {
    }

    private static Map<String, Path> files(UUID id) {
        World world = Bukkit.getWorlds().get(0);
        Path folder = world.getWorldFolder().toPath();
        Map<String, Path> result = new LinkedHashMap<>();
        result.put("playerdata", folder.resolve("playerdata").resolve(id + ".dat"));
        result.put("stats", folder.resolve("stats").resolve(id + ".json"));
        result.put("advancements", folder.resolve("advancements").resolve(id + ".json"));
        return result;
    }

    /** Server thread: saves an online player first, so the files are current. */
    public static UUID prepare(JsonObject data) {
        OfflinePlayer player = Players.find(Players.name(data));
        if (!Players.joinedBefore(player)) {
            throw new IllegalArgumentException("该玩家从未进入过服务器");
        }
        Player online = player.getPlayer();
        if (online != null) {
            online.saveData();
        }
        return player.getUniqueId();
    }

    /** Any thread. */
    public static JsonObject list(UUID id) throws IOException {
        JsonArray list = new JsonArray();
        World world = Bukkit.getWorlds().get(0);
        for (Map.Entry<String, Path> entry : files(id).entrySet()) {
            if (!Files.isRegularFile(entry.getValue())) {
                continue;
            }
            JsonObject file = new JsonObject();
            file.addProperty("kind", entry.getKey());
            file.addProperty("name", entry.getValue().getFileName().toString());
            file.addProperty("path", world.getName() + "/" + entry.getKey() + "/" + entry.getValue().getFileName());
            file.addProperty("size", Files.size(entry.getValue()));
            file.addProperty("modified", Files.getLastModifiedTime(entry.getValue()).toMillis());
            list.add(file);
        }
        JsonObject result = new JsonObject();
        result.addProperty("uuid", id.toString());
        result.addProperty("world", world.getName());
        result.add("files", list);
        return result;
    }

    /** Any thread: one chunk (≤ 32 KB, the WebSocket frame limit) of one file. */
    public static JsonObject read(UUID id, JsonObject data) throws IOException {
        Path path = files(id).get(Players.string(data, "kind"));
        if (path == null || !Files.isRegularFile(path)) {
            throw new IllegalArgumentException("没有这个文件");
        }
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
