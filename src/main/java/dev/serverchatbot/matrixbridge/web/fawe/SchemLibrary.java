package dev.serverchatbot.matrixbridge.web.fawe;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.AtomicMoveNotSupportedException;
import java.nio.file.Files;
import java.nio.file.LinkOption;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.nio.file.StandardOpenOption;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.regex.Pattern;
import java.util.stream.Stream;

/**
 * The schematic files of FastAsyncWorldEdit's schematics folder, for module_FAWE (2.12.0-beta.9): a player's
 * library is {@code <schematics>/<uuid>/} (FAWE's {@code paths.per-player-schematics}), the shared one the folder
 * itself. Nothing here takes a path from a request: a library is chosen by UUID, a file by a checked name
 * (sub folders one level per segment, no dot names, no links), and every path is checked to stay inside.
 *
 * <p>Uploads come in chunks (≤ 32 KB, the WebSocket frame limit) into a temporary file outside the library and
 * are moved in only when complete, checked (size, SHA-256, gzip) and within the quota, checked again then: FAWE
 * itself only checks its per-player limits when a player saves in game ({@code //schem save}).
 *
 * <p>No Bukkit here (unit tested); {@link FaweFiles} adds FAWE and the players.
 */
public final class SchemLibrary {
    public static final int MAX_CHUNK = 32 * 1024;
    /** FAWE counts its per-player limit in kB of 1000 bytes. */
    public static final int KB = 1000;
    public static final long MAX_FILE = 64L * 1024 * 1024;
    static final long UPLOAD_TTL_MS = 10 * 60 * 1000L;
    static final int MAX_LISTED = 2000;
    static final int MAX_DEPTH = 4;
    private static final Pattern SEGMENT = Pattern.compile("[^\\\\/:*?\"<>|\\x00-\\x1f\\x7f]{1,64}");
    private static final SecureRandom RANDOM = new SecureRandom();

    private final Path root;
    private final Path temp;
    private final Map<String, Upload> uploads = new ConcurrentHashMap<>();

    public SchemLibrary(Path root, Path temp) {
        this.root = root;
        this.temp = temp;
    }

    public Path root() {
        return root;
    }

    /** One upload in progress. */
    static final class Upload {
        final Path file;
        final Path folder;
        final String name;
        final long size;
        final boolean overwrite;
        final long started;
        final MessageDigest digest;
        long written;

        Upload(Path file, Path folder, String name, long size, boolean overwrite) {
            this.file = file;
            this.folder = folder;
            this.name = name;
            this.size = size;
            this.overwrite = overwrite;
            this.started = System.currentTimeMillis();
            try {
                this.digest = MessageDigest.getInstance("SHA-256");
            } catch (NoSuchAlgorithmException error) {
                throw new IllegalStateException(error);
            }
        }
    }

    /** Limits of one library: -1 = none. */
    public record Quota(long sizeKb, int files) {
        public static final Quota NONE = new Quota(-1, -1);

        /** The stricter of two quotas (-1 means no limit). */
        public Quota min(Quota other) {
            return new Quota(stricter(sizeKb, other.sizeKb), (int) stricter(files, other.files));
        }

        private static long stricter(long a, long b) {
            if (a < 0) {
                return b;
            }
            return b < 0 ? a : Math.min(a, b);
        }
    }

    /** What a library holds: bytes and schematic files. */
    public record Usage(long bytes, int files) {
    }

    // ------------------------------------------------------------ names and folders

    /** A file name from a request: "name.schem" or "sub/name.schem" (segments checked), else an error. */
    public static String checkName(String name, boolean subFolders) {
        if (name == null || name.isBlank() || name.length() > 200) {
            throw new IllegalArgumentException("文件名无效");
        }
        String[] parts = name.split("/", -1);
        if (parts.length > (subFolders ? MAX_DEPTH : 1)) {
            throw new IllegalArgumentException(subFolders ? "文件夹层数太多" : "上传的文件不能放在子文件夹里");
        }
        for (String part : parts) {
            if (!SEGMENT.matcher(part).matches() || part.startsWith(".") || part.endsWith(".") || part.endsWith(" ")
                    || part.startsWith(" ")) {
                throw new IllegalArgumentException("文件名无效：" + part);
            }
        }
        String last = parts[parts.length - 1].toLowerCase(java.util.Locale.ROOT);
        if (!last.endsWith(".schem") && !last.endsWith(".schematic")) {
            throw new IllegalArgumentException("只支持 .schem / .schematic 文件");
        }
        return name;
    }

    /** The library folder: the player's UUID folder, or the shared folder for null. */
    public Path folder(UUID owner) {
        return owner == null ? root : root.resolve(owner.toString());
    }

    /** A file in a library; refuses anything that is not plainly inside it (links included). */
    Path file(Path folder, String name, boolean subFolders) throws IOException {
        Path path = folder.resolve(checkName(name, subFolders)).normalize();
        if (!path.startsWith(folder) || path.equals(folder)) {
            throw new IllegalArgumentException("文件名无效");
        }
        for (Path step = path; step != null && !step.equals(folder); step = step.getParent()) {
            if (Files.isSymbolicLink(step)) {
                throw new IllegalArgumentException("不支持符号链接");
            }
        }
        if (Files.isSymbolicLink(folder)) {
            throw new IllegalArgumentException("不支持符号链接");
        }
        return path;
    }

    static boolean schematic(Path path) {
        String name = path.getFileName().toString().toLowerCase(java.util.Locale.ROOT);
        return name.endsWith(".schem") || name.endsWith(".schematic");
    }

    // ------------------------------------------------------------ reading

    /** The library's files (relative names with "/"), newest first; the shared folder lists only its own files. */
    public List<Map<String, Object>> list(UUID owner) throws IOException {
        Path folder = folder(owner);
        List<Map<String, Object>> files = new ArrayList<>();
        if (!Files.isDirectory(folder, LinkOption.NOFOLLOW_LINKS)) {
            return files;
        }
        int depth = owner == null ? 1 : MAX_DEPTH;
        try (Stream<Path> walk = Files.walk(folder, depth)) {
            for (Path path : (Iterable<Path>) walk::iterator) {
                if (files.size() >= MAX_LISTED) {
                    break;
                }
                if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS) || !schematic(path)) {
                    continue;
                }
                String name = folder.relativize(path).toString().replace('\\', '/');
                try {
                    checkName(name, true);
                } catch (IllegalArgumentException skipped) {
                    continue;     // a name the website could not ask for again
                }
                files.add(Map.of("name", name, "size", Files.size(path),
                        "modified", Files.getLastModifiedTime(path, LinkOption.NOFOLLOW_LINKS).toMillis()));
            }
        }
        files.sort((a, b) -> Long.compare((Long) b.get("modified"), (Long) a.get("modified")));
        return files;
    }

    /** The UUID folders in the schematics folder (the players that have a library). */
    public List<UUID> owners() throws IOException {
        List<UUID> owners = new ArrayList<>();
        if (!Files.isDirectory(root)) {
            return owners;
        }
        try (Stream<Path> children = Files.list(root)) {
            for (Path child : (Iterable<Path>) children::iterator) {
                if (!Files.isDirectory(child, LinkOption.NOFOLLOW_LINKS)) {
                    continue;
                }
                try {
                    owners.add(UUID.fromString(child.getFileName().toString()));
                } catch (IllegalArgumentException notPlayer) {
                    // a sub folder of the shared library
                }
            }
        }
        return owners;
    }

    /** Bytes and schematic files in a library (as FAWE counts them: everything below the folder). */
    public Usage usage(UUID owner) throws IOException {
        Path folder = folder(owner);
        if (!Files.isDirectory(folder, LinkOption.NOFOLLOW_LINKS)) {
            return new Usage(0, 0);
        }
        long bytes = 0;
        int files = 0;
        try (Stream<Path> walk = Files.walk(folder, owner == null ? 1 : 16)) {
            for (Path path : (Iterable<Path>) walk::iterator) {
                if (Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) {
                    bytes += Files.size(path);
                    if (schematic(path)) {
                        files++;
                    }
                }
            }
        }
        return new Usage(bytes, files);
    }

    /** One chunk of a file: {size, offset, data (bytes), eof}. */
    public Chunk read(UUID owner, String name, long offset, int length) throws IOException {
        Path path = file(folder(owner), name, true);
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) {
            throw new IllegalArgumentException("没有这个文件");
        }
        int wanted = Math.min(MAX_CHUNK, Math.max(1, length));
        try (var channel = Files.newByteChannel(path, StandardOpenOption.READ)) {
            long size = channel.size();
            long start = Math.max(0, Math.min(offset, size));
            java.nio.ByteBuffer buffer = java.nio.ByteBuffer.allocate((int) Math.min(wanted, size - start));
            channel.position(start);
            while (buffer.hasRemaining() && channel.read(buffer) >= 0) {
                // fill
            }
            byte[] bytes = new byte[buffer.position()];
            buffer.flip();
            buffer.get(bytes);
            return new Chunk(size, start, bytes, start + bytes.length >= size,
                    Files.getLastModifiedTime(path, LinkOption.NOFOLLOW_LINKS).toMillis());
        }
    }

    public record Chunk(long size, long offset, byte[] data, boolean eof, long modified) {
    }

    public boolean delete(UUID owner, String name) throws IOException {
        Path path = file(folder(owner), name, true);
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) {
            return false;
        }
        Files.delete(path);
        return true;
    }

    // ------------------------------------------------------------ uploads

    /** Checks name, size and quota, and starts an upload; returns its token. */
    public String begin(UUID owner, String name, long size, boolean overwrite, Quota quota) throws IOException {
        if (size <= 0 || size > MAX_FILE) {
            throw new IllegalArgumentException("文件大小无效");
        }
        Path folder = folder(owner);
        Path target = file(folder, name, false);
        if (!overwrite && Files.exists(target, LinkOption.NOFOLLOW_LINKS)) {
            throw new IllegalArgumentException("已经有同名文件：" + name);
        }
        checkQuota(owner, target, size, quota);
        expire();
        Files.createDirectories(temp);
        byte[] raw = new byte[18];
        RANDOM.nextBytes(raw);
        String token = HexFormat.of().formatHex(raw);
        Path part = temp.resolve(token + ".part");
        Files.createFile(part);
        uploads.put(token, new Upload(part, folder, name, size, overwrite));
        return token;
    }

    /** Appends one chunk; the offset must be where the file ends now. Returns the bytes written so far. */
    public long chunk(String token, long offset, byte[] data) throws IOException {
        Upload upload = upload(token);
        synchronized (upload) {
            if (offset != upload.written || upload.written + data.length > upload.size || data.length > MAX_CHUNK) {
                abort(token);
                throw new IllegalArgumentException("上传的数据不连续，已取消");
            }
            try (OutputStream out = Files.newOutputStream(upload.file, StandardOpenOption.APPEND)) {
                out.write(data);
            }
            upload.digest.update(data);
            upload.written += data.length;
            return upload.written;
        }
    }

    /** Checks the whole file and the quota again and moves it into the library. */
    public Path finish(String token, String sha256, UUID owner, Quota quota) throws IOException {
        Upload upload = upload(token);
        synchronized (upload) {
            try {
                if (upload.written != upload.size) {
                    throw new IllegalArgumentException("文件没有传完");
                }
                String digest = HexFormat.of().formatHex(upload.digest.digest());
                if (!digest.equalsIgnoreCase(sha256)) {
                    throw new IllegalArgumentException("文件校验失败（SHA-256 不一致）");
                }
                try (InputStream in = Files.newInputStream(upload.file)) {
                    byte[] magic = in.readNBytes(2);
                    if (magic.length < 2 || (magic[0] & 0xff) != 0x1f || (magic[1] & 0xff) != 0x8b) {
                        throw new IllegalArgumentException("不是 gzip 压缩的结构文件");
                    }
                }
                if (!upload.folder.equals(folder(owner))) {
                    throw new IllegalArgumentException("上传的目标不一致");
                }
                Path target = file(upload.folder, upload.name, false);
                if (!upload.overwrite && Files.exists(target, LinkOption.NOFOLLOW_LINKS)) {
                    throw new IllegalArgumentException("已经有同名文件：" + upload.name);
                }
                checkQuota(owner, target, upload.size, quota);
                Files.createDirectories(upload.folder);
                try {
                    Files.move(upload.file, target, StandardCopyOption.REPLACE_EXISTING, StandardCopyOption.ATOMIC_MOVE);
                } catch (AtomicMoveNotSupportedException otherDisk) {
                    Files.copy(upload.file, target, StandardCopyOption.REPLACE_EXISTING);
                }
                return target;
            } finally {
                abort(token);
            }
        }
    }

    public void abort(String token) {
        Upload upload = uploads.remove(token);
        if (upload != null) {
            try {
                Files.deleteIfExists(upload.file);
            } catch (IOException ignored) {
                // removed on the next expire()
            }
        }
    }

    private Upload upload(String token) {
        Upload upload = token == null ? null : uploads.get(token);
        if (upload == null || System.currentTimeMillis() - upload.started > UPLOAD_TTL_MS) {
            if (upload != null) {
                abort(token);
            }
            throw new IllegalArgumentException("上传已过期，请重新上传");
        }
        return upload;
    }

    /** Drops uploads left unfinished for too long (and stray temporary files). */
    void expire() {
        long now = System.currentTimeMillis();
        uploads.entrySet().removeIf(entry -> {
            if (now - entry.getValue().started <= UPLOAD_TTL_MS) {
                return false;
            }
            try {
                Files.deleteIfExists(entry.getValue().file);
            } catch (IOException ignored) {
                // tried again later
            }
            return true;
        });
    }

    /** The library after replacing / adding the file must stay within the quota. */
    void checkQuota(UUID owner, Path target, long size, Quota quota) throws IOException {
        Usage usage = usage(owner);
        boolean exists = Files.isRegularFile(target, LinkOption.NOFOLLOW_LINKS);
        long bytes = usage.bytes() - (exists ? Files.size(target) : 0) + size;
        int files = usage.files() + (exists ? 0 : 1);
        if (quota.sizeKb() >= 0 && bytes > quota.sizeKb() * KB) {
            throw new QuotaException(String.format(java.util.Locale.ROOT,
                    "超出容量限额：上传后共 %.1f kB，限额 %d kB", bytes / (double) KB, quota.sizeKb()));
        }
        if (quota.files() >= 0 && files > quota.files()) {
            throw new QuotaException("超出文件数限额：上传后共 " + files + " 个，限额 " + quota.files() + " 个");
        }
    }

    /** Over a library's quota. */
    public static final class QuotaException extends IllegalArgumentException {
        public QuotaException(String message) {
            super(message);
        }
    }

    /** For tests: uploads in progress. */
    int pending() {
        return uploads.size();
    }
}
