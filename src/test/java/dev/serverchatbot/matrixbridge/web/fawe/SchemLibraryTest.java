package dev.serverchatbot.matrixbridge.web.fawe;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import java.io.ByteArrayOutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.Arrays;
import java.util.HexFormat;
import java.util.UUID;
import java.util.zip.GZIPOutputStream;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class SchemLibraryTest {
    private static final UUID STEVE = UUID.fromString("00000000-0000-0000-0000-00000000000a");

    @TempDir
    Path dir;

    private SchemLibrary library() {
        return new SchemLibrary(dir.resolve("schematics"), dir.resolve("temp"));
    }

    static byte[] gzip(int size) throws Exception {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (GZIPOutputStream out = new GZIPOutputStream(bytes)) {
            byte[] data = new byte[size];
            new java.util.Random(size).nextBytes(data);     // random: does not compress
            out.write(data);
        }
        return bytes.toByteArray();
    }

    static String sha256(byte[] data) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(data));
    }

    /** A whole upload in 32 KB chunks. */
    static Path upload(SchemLibrary library, UUID owner, String name, byte[] data, SchemLibrary.Quota quota)
            throws Exception {
        String token = library.begin(owner, name, data.length, false, quota);
        for (int at = 0; at < data.length; at += SchemLibrary.MAX_CHUNK) {
            library.chunk(token, at, Arrays.copyOfRange(data, at, Math.min(data.length, at + SchemLibrary.MAX_CHUNK)));
        }
        return library.finish(token, sha256(data), owner, quota);
    }

    @Test
    void names() {
        assertEquals("house.schem", SchemLibrary.checkName("house.schem", false));
        assertEquals("城堡 1.schem", SchemLibrary.checkName("城堡 1.schem", false));
        assertEquals("a/b.schematic", SchemLibrary.checkName("a/b.schematic", true));
        for (String bad : new String[]{"../x.schem", "a/../../x.schem", ".hidden.schem", "x.txt", "", "a\\b.schem",
                "C:x.schem", "x.schem/", "/x.schem", " x.schem", "a\u0000.schem", "a/b/c/d/e.schem"}) {
            assertThrows(IllegalArgumentException.class, () -> SchemLibrary.checkName(bad, true), bad);
        }
        assertThrows(IllegalArgumentException.class, () -> SchemLibrary.checkName("a/b.schem", false));
    }

    @Test
    void uploadListReadDelete() throws Exception {
        SchemLibrary library = library();
        byte[] data = gzip(100_000);
        Path saved = upload(library, STEVE, "house.schem", data, SchemLibrary.Quota.NONE);
        assertEquals(dir.resolve("schematics").resolve(STEVE.toString()).resolve("house.schem"), saved);
        assertEquals(0, library.pending());
        assertEquals(1, library.list(STEVE).size());
        assertEquals("house.schem", library.list(STEVE).get(0).get("name"));
        assertEquals(new SchemLibrary.Usage(data.length, 1), library.usage(STEVE));
        assertEquals(java.util.List.of(STEVE), library.owners());
        ByteArrayOutputStream back = new ByteArrayOutputStream();
        for (long at = 0; ; ) {
            SchemLibrary.Chunk chunk = library.read(STEVE, "house.schem", at, 1 << 20);
            assertTrue(chunk.data().length <= SchemLibrary.MAX_CHUNK);
            back.write(chunk.data());
            at += chunk.data().length;
            if (chunk.eof()) {
                break;
            }
        }
        assertTrue(Arrays.equals(data, back.toByteArray()));
        // the same name again: refused unless overwriting
        assertThrows(IllegalArgumentException.class, () -> upload(library, STEVE, "house.schem", data, SchemLibrary.Quota.NONE));
        assertTrue(library.delete(STEVE, "house.schem"));
        assertFalse(library.delete(STEVE, "house.schem"));
        assertEquals(0, library.list(STEVE).size());
        // the shared folder lists only its own files, not the players' folders
        upload(library, STEVE, "a.schem", data, SchemLibrary.Quota.NONE);
        assertEquals(0, library.list(null).size());
    }

    @Test
    void quotas() throws Exception {
        SchemLibrary library = library();
        byte[] data = gzip(50_000);     // ~50 kB
        SchemLibrary.Quota tight = new SchemLibrary.Quota(120, 5);
        upload(library, STEVE, "a.schem", data, tight);
        upload(library, STEVE, "b.schem", data, tight);
        SchemLibrary.QuotaException over = assertThrows(SchemLibrary.QuotaException.class,
                () -> upload(library, STEVE, "c.schem", data, tight));
        assertTrue(over.getMessage().contains("容量"), over.getMessage());
        // replacing a file counts its new size only
        String token = library.begin(STEVE, "a.schem", data.length, true, tight);
        library.chunk(token, 0, Arrays.copyOf(data, SchemLibrary.MAX_CHUNK));
        library.chunk(token, SchemLibrary.MAX_CHUNK, Arrays.copyOfRange(data, SchemLibrary.MAX_CHUNK, data.length));
        library.finish(token, sha256(data), STEVE, tight);
        SchemLibrary.Quota two = new SchemLibrary.Quota(-1, 2);
        assertThrows(SchemLibrary.QuotaException.class, () -> upload(library, STEVE, "c.schem", gzip(10), two));
        // the stricter of FAWE's and the website's
        assertEquals(new SchemLibrary.Quota(100, 3), new SchemLibrary.Quota(-1, 3).min(new SchemLibrary.Quota(100, -1)));
        assertEquals(SchemLibrary.Quota.NONE, SchemLibrary.Quota.NONE.min(SchemLibrary.Quota.NONE));
        // checked again at the end: the room taken meanwhile counts
        String late = library.begin(STEVE, "d.schem", data.length, false, new SchemLibrary.Quota(-1, 3));
        library.chunk(late, 0, Arrays.copyOf(data, SchemLibrary.MAX_CHUNK));
        library.chunk(late, SchemLibrary.MAX_CHUNK, Arrays.copyOfRange(data, SchemLibrary.MAX_CHUNK, data.length));
        upload(library, STEVE, "e.schem", gzip(10), new SchemLibrary.Quota(-1, 3));
        assertThrows(SchemLibrary.QuotaException.class, () -> library.finish(late, sha256(data), STEVE,
                new SchemLibrary.Quota(-1, 3)));
        assertEquals(0, library.pending());
        assertFalse(Files.exists(dir.resolve("schematics").resolve(STEVE.toString()).resolve("d.schem")));
    }

    @Test
    void brokenUploads() throws Exception {
        SchemLibrary library = library();
        byte[] data = gzip(40_000);
        // a gap
        String token = library.begin(STEVE, "x.schem", data.length, false, SchemLibrary.Quota.NONE);
        assertThrows(IllegalArgumentException.class, () -> library.chunk(token, 10, new byte[10]));
        assertEquals(0, library.pending());
        // a wrong checksum
        String other = library.begin(STEVE, "x.schem", 4, false, SchemLibrary.Quota.NONE);
        library.chunk(other, 0, new byte[]{0x1f, (byte) 0x8b, 0, 0});
        assertThrows(IllegalArgumentException.class, () -> library.finish(other, "00", STEVE, SchemLibrary.Quota.NONE));
        // not gzip
        byte[] text = "hello".getBytes();
        String plain = library.begin(STEVE, "x.schem", text.length, false, SchemLibrary.Quota.NONE);
        library.chunk(plain, 0, text);
        assertThrows(IllegalArgumentException.class, () -> library.finish(plain, sha256(text), STEVE, SchemLibrary.Quota.NONE));
        // more than announced, unknown tokens, a different library at the end
        String small = library.begin(STEVE, "x.schem", 4, false, SchemLibrary.Quota.NONE);
        assertThrows(IllegalArgumentException.class, () -> library.chunk(small, 0, new byte[5]));
        assertThrows(IllegalArgumentException.class, () -> library.chunk("nope", 0, new byte[1]));
        String moved = library.begin(STEVE, "y.schem", data.length, false, SchemLibrary.Quota.NONE);
        library.chunk(moved, 0, Arrays.copyOf(data, SchemLibrary.MAX_CHUNK));
        library.chunk(moved, SchemLibrary.MAX_CHUNK, Arrays.copyOfRange(data, SchemLibrary.MAX_CHUNK, data.length));
        assertThrows(IllegalArgumentException.class, () -> library.finish(moved, sha256(data), UUID.randomUUID(),
                SchemLibrary.Quota.NONE));
        assertEquals(0, library.pending());
        try (var temp = Files.list(dir.resolve("temp"))) {
            assertEquals(0, temp.count());
        }
        assertThrows(IllegalArgumentException.class, () -> library.begin(STEVE, "z.schem", SchemLibrary.MAX_FILE + 1,
                false, SchemLibrary.Quota.NONE));
        assertThrows(IllegalArgumentException.class, () -> library.begin(STEVE, "sub/z.schem", 10, false,
                SchemLibrary.Quota.NONE));
    }

    @Test
    void links() throws Exception {
        SchemLibrary library = library();
        Path folder = dir.resolve("schematics").resolve(STEVE.toString());
        Files.createDirectories(folder);
        Path outside = dir.resolve("secret.schem");
        Files.write(outside, gzip(10));
        try {
            Files.createSymbolicLink(folder.resolve("link.schem"), outside);
        } catch (UnsupportedOperationException | java.io.IOException noLinks) {
            return;     // a file system without links
        }
        assertEquals(0, library.list(STEVE).size());
        assertThrows(IllegalArgumentException.class, () -> library.read(STEVE, "link.schem", 0, 10));
        assertThrows(IllegalArgumentException.class, () -> library.delete(STEVE, "link.schem"));
        assertTrue(Files.exists(outside));
    }

    @Test
    void faweLimits() {
        assertEquals(-1, FaweFiles.unlimited(-1));
        assertEquals(-1, FaweFiles.unlimited(Integer.MAX_VALUE));
        assertEquals(500, FaweFiles.unlimited(500));
    }
}
