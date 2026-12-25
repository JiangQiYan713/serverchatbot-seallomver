package dev.serverchatbot.matrixbridge.web.coreprotect;

import com.google.gson.JsonArray;
import com.google.gson.JsonObject;
import com.google.gson.JsonParser;
import net.coreprotect.api.BlockAction;
import net.coreprotect.api.EntityAction;
import net.coreprotect.api.LookupOptions;
import net.coreprotect.api.SessionAction;
import net.coreprotect.api.result.BlockResult;
import net.coreprotect.api.result.MessageResult;
import net.coreprotect.api.result.UsernameResult;
import org.bukkit.Material;
import org.bukkit.entity.EntityType;
import org.junit.jupiter.api.Test;

import java.lang.reflect.InvocationTargetException;
import java.util.ArrayList;
import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

/** 2.12.0-beta.16: every CoreProtect kind through the LookupOptions API (stand-ins with CoreProtect CE 25.0's methods). */
class CoreProtectLookupTest {
    /** The lookups of CoreProtectAPI that take LookupOptions; keeps what it was asked. */
    public static final class FakeApi {
        public LookupOptions last;
        public String method;
        public int rows = 3;

        private <T> List<T> answer(String name, LookupOptions options, java.util.function.Supplier<T> row) {
            last = options;
            method = name;
            List<T> result = new ArrayList<>();
            for (int i = 0; i < rows; i++) {
                result.add(row.get());
            }
            return result;
        }

        public List<BlockResult> blockLookup(LookupOptions o) { return answer("blockLookup", o, BlockResult::new); }
        public List<BlockResult> entityLookup(LookupOptions o) { return answer("entityLookup", o, BlockResult::new); }
        public List<BlockResult> containerLookup(LookupOptions o) { return answer("containerLookup", o, BlockResult::new); }
        public List<BlockResult> itemLookup(LookupOptions o) { return answer("itemLookup", o, BlockResult::new); }
        public List<BlockResult> inventoryLookup(LookupOptions o) { return answer("inventoryLookup", o, BlockResult::new); }
        public List<MessageResult> chatLookup(LookupOptions o) { return answer("chatLookup", o, () -> new MessageResult("Alex", "hello")); }
        public List<MessageResult> commandLookup(LookupOptions o) { return answer("commandLookup", o, () -> new MessageResult("Alex", "/give Alex diamond")); }
        public List<MessageResult> sessionLookup(LookupOptions o) { return answer("sessionLookup", o, () -> new MessageResult("Alex", null)); }
        public List<MessageResult> signLookup(LookupOptions o) { return answer("signLookup", o, () -> new MessageResult("Alex", "x")); }
        public List<UsernameResult> usernameLookup(LookupOptions o) { return answer("usernameLookup", o, UsernameResult::new); }
    }

    private final FakeApi api = new FakeApi();

    private JsonObject lookup(String json) throws ReflectiveOperationException {
        return lookup(json, 0, 2);
    }

    private JsonObject lookup(String json, int page, int perPage) throws ReflectiveOperationException {
        Class<?> options = CoreProtectLookup.options(api);
        assertNotNull(options);
        try {
            return CoreProtectLookup.lookup(api, options, JsonParser.parseString(json).getAsJsonObject(), 315_360_000, 500, page, perPage);
        } catch (InvocationTargetException error) {
            if (error.getCause() instanceof RuntimeException runtime) {
                throw runtime;
            }
            throw error;
        }
    }

    private String error(String json) {
        return assertThrows(IllegalArgumentException.class, () -> lookup(json)).getMessage();
    }

    @Test
    void commandsByPlayerAndPrefix() throws ReflectiveOperationException {
        JsonObject result = lookup("{kind:'command', time:3600, users:['Alex'], textStarts:['/give'], textNotStarts:['/give Steve']}", 1, 2);
        assertEquals("commandLookup", api.method);
        assertEquals(3600, api.last.time);
        assertEquals(List.of("Alex"), api.last.users);
        assertEquals(List.of("/give"), api.last.textStartsWithAny);
        assertEquals(List.of("/give Steve"), api.last.textStartsWithNone);
        assertEquals(2, api.last.offset);             // page 1 of 2 a page
        assertEquals(3, api.last.count);              // one more: is there a next page
        assertTrue(result.get("more").getAsBoolean());
        JsonArray rows = result.getAsJsonArray("rows");
        assertEquals(2, rows.size());
        JsonObject row = rows.get(0).getAsJsonObject();
        assertEquals("command", row.get("kind").getAsString());
        assertEquals("/give Alex diamond", row.get("text").getAsString());
        assertEquals("world", row.get("world").getAsString());
        assertEquals(-3, row.get("z").getAsInt());
        assertEquals(1_700_000_000_000L, row.get("time").getAsLong());
    }

    @Test
    void blocksDefaultToBreakAndPlace() throws ReflectiveOperationException {
        JsonObject result = lookup("{kind:'block', time:60, include:['diamond_ore'], exclude:['minecraft:stone'], excludeUsers:['#tnt']}");
        assertEquals("blockLookup", api.method);
        assertEquals(List.of(BlockAction.BREAK, BlockAction.PLACE), api.last.blockActions);
        assertEquals(List.of(Material.DIAMOND_ORE), api.last.includeMaterials);
        assertEquals(List.of(Material.STONE), api.last.excludeMaterials);
        assertEquals(List.of("#tnt"), api.last.excludeUsers);
        JsonObject row = result.getAsJsonArray("rows").get(0).getAsJsonObject();
        assertEquals("minecraft:diamond_ore", row.get("target").getAsString());
        assertTrue(row.get("rolledBack").getAsBoolean());
        lookup("{kind:'block', time:60, actions:['place']}");
        assertEquals(List.of(BlockAction.PLACE), api.last.blockActions);
        lookup("{kind:'click', time:60}");
        assertEquals(List.of(BlockAction.INTERACTION), api.last.blockActions);
    }

    @Test
    void killsAndSessions() throws ReflectiveOperationException {
        lookup("{kind:'kill', time:60, actions:['kill','spawn'], include:['zombie']}");
        assertEquals("entityLookup", api.method);
        assertEquals(List.of(EntityAction.KILL, EntityAction.SPAWN), api.last.entityActions);
        assertEquals(List.of(EntityType.ZOMBIE), api.last.includeEntities);
        lookup("{kind:'session', time:60, actions:['login']}");
        assertEquals(List.of(SessionAction.LOGIN), api.last.sessionActions);
        lookup("{kind:'chat', time:60}");
        assertEquals("chatLookup", api.method);
        assertTrue(api.last.users.isEmpty());          // no player: everyone
    }

    @Test
    void usernamesNeedAPlayerAndHaveNoPlace() throws ReflectiveOperationException {
        assertEquals("查改名记录必须填玩家", error("{kind:'username', time:60}"));
        assertTrue(error("{kind:'username', time:60, users:['Alex'], world:'world'}").contains("没有位置"));
        JsonObject row = lookup("{kind:'username', time:60, users:['Alex']}").getAsJsonArray("rows").get(0).getAsJsonObject();
        assertEquals("OldAlex", row.get("text").getAsString());
        assertEquals("uuid-1", row.get("uuid").getAsString());
        assertFalse(row.has("world"));
    }

    @Test
    void wrongOrMissingParameters() {
        assertEquals("请选择时间范围（必填）", error("{kind:'chat'}"));
        assertTrue(error("{kind:'chat', time:-5}").contains("time"));
        assertTrue(error("{kind:'nope', time:60}").contains("未知的记录类型"));
        assertTrue(error("{kind:'block', time:60, actions:['login']}").contains("没有这个操作"));
        assertTrue(error("{kind:'chat', time:60, include:['stone']}").contains("不能按方块"));
        assertTrue(error("{kind:'block', time:60, textStarts:['/give']}").contains("只有聊天 / 命令"));
        assertTrue(error("{kind:'command', time:60, textStarts:['/g']}").contains("至少 3 个字"));
        assertTrue(error("{kind:'block', time:60, include:['not_a_block']}").contains("没有这种方块"));
        assertTrue(error("{kind:'kill', time:60, include:['dragon_of_nothing']}").contains("没有这种实体"));
        assertTrue(error("{kind:'block', time:60, users:['bad name!']}").contains("玩家名无效"));
        assertTrue(error("{kind:'block', time:60, radius:9999}").contains("radius"));
    }
}
