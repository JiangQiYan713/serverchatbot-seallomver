package dev.serverchatbot.matrixbridge.web.coreprotect;

import com.google.gson.JsonArray;
import com.google.gson.JsonElement;
import com.google.gson.JsonObject;
import org.bukkit.Location;
import org.bukkit.Material;
import org.bukkit.World;
import org.bukkit.entity.EntityType;

import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

/**
 * 2.12.0-beta.16: every kind of CoreProtect record (its {@code a:} actions: block, click, kill, container, item,
 * inventory, chat, command, session, sign, username) through the LookupOptions API of CoreProtect CE 23+ (found by
 * reflection like {@link CoreProtectAccess}; older CoreProtect has only the block / click / kill lookups).
 *
 * <p>What a kind takes: {@link Kind}. A filter a kind does not take, a missing player for {@code username}, a
 * missing world / coordinate with a radius, a text prefix shorter than 3 characters: an error, never a silent
 * "everything".
 */
final class CoreProtectLookup {
    /** One {@code a:} kind: its lookup method, its sub actions (web name → enum constant) and the filters it takes. */
    record Kind(String method, String actionSetter, String actionEnum, Map<String, String> actions, String include,
                boolean text, boolean location, boolean needsUser) {
    }

    static final Map<String, Kind> KINDS = new LinkedHashMap<>();

    static {
        KINDS.put("block", new Kind("blockLookup", "blockActions", "BlockAction",
                map("break", "BREAK", "place", "PLACE"), "materials", false, true, false));
        KINDS.put("click", new Kind("blockLookup", "blockActions", "BlockAction",
                map("interact", "INTERACTION"), "materials", false, true, false));
        KINDS.put("kill", new Kind("entityLookup", "entityActions", "EntityAction",
                map("kill", "KILL", "spawn", "SPAWN"), "entities", false, true, false));
        KINDS.put("container", new Kind("containerLookup", "containerActions", "ContainerAction",
                map("add", "ADD", "remove", "REMOVE"), "materials", false, true, false));
        KINDS.put("item", new Kind("itemLookup", "itemActions", "ItemAction",
                map("drop", "DROP", "pickup", "PICKUP", "add_ender", "ADD_ENDER", "remove_ender", "REMOVE_ENDER",
                        "throw", "THROW", "shoot", "SHOOT", "break", "BREAK", "destroy", "DESTROY", "create", "CREATE",
                        "sell", "SELL", "buy", "BUY"), "materials", false, true, false));
        KINDS.put("inventory", new Kind("inventoryLookup", "inventoryActions", "InventoryAction",
                map("block_place", "BLOCK_PLACE", "container_add", "CONTAINER_ADD", "container_remove", "CONTAINER_REMOVE",
                        "drop", "ITEM_DROP", "pickup", "ITEM_PICKUP", "add_ender", "ITEM_ADD_ENDER",
                        "remove_ender", "ITEM_REMOVE_ENDER", "throw", "ITEM_THROW", "shoot", "ITEM_SHOOT",
                        "break", "ITEM_BREAK", "destroy", "ITEM_DESTROY", "create", "ITEM_CREATE", "sell", "ITEM_SELL",
                        "buy", "ITEM_BUY"), "materials", false, true, false));
        KINDS.put("chat", new Kind("chatLookup", null, null, Map.of(), null, true, true, false));
        KINDS.put("command", new Kind("commandLookup", null, null, Map.of(), null, true, true, false));
        KINDS.put("session", new Kind("sessionLookup", "sessionActions", "SessionAction",
                map("login", "LOGIN", "logout", "LOGOUT"), null, false, true, false));
        KINDS.put("sign", new Kind("signLookup", null, null, Map.of(), null, false, true, false));
        KINDS.put("username", new Kind("usernameLookup", null, null, Map.of(), null, false, false, true));
    }

    private CoreProtectLookup() {
    }

    private static Map<String, String> map(String... pairs) {
        Map<String, String> result = new LinkedHashMap<>();
        for (int i = 0; i < pairs.length; i += 2) {
            result.put(pairs[i], pairs[i + 1]);
        }
        return result;
    }

    /** The LookupOptions class of this CoreProtect, null when it is older than CE 23. */
    static Class<?> options(Object api) {
        try {
            return Class.forName("net.coreprotect.api.LookupOptions", false, api.getClass().getClassLoader());
        } catch (ClassNotFoundException error) {
            return null;
        }
    }

    /** One page of one kind, newest first: {rows, page, more}. */
    static JsonObject lookup(Object api, Class<?> optionsClass, JsonObject data, int maxTime, int maxRadius, int page,
                             int perPage) throws ReflectiveOperationException {
        String kindName = CoreProtectAccess.text(data, "kind", "block");
        Kind kind = KINDS.get(kindName);
        if (kind == null) {
            throw new IllegalArgumentException("未知的记录类型：" + kindName);
        }
        Object builder = optionsClass.getMethod("builder").invoke(null);
        Class<?> builderClass = builder.getClass();
        int time = CoreProtectAccess.number(data, "time", 0, 0, maxTime);
        if (time <= 0) {
            throw new IllegalArgumentException("请选择时间范围（必填）");
        }
        builderClass.getMethod("time", int.class).invoke(builder, time);

        List<String> users = CoreProtectAccess.users(data, "users");
        if (kind.needsUser && users.isEmpty()) {
            throw new IllegalArgumentException("查改名记录必须填玩家");
        }
        if (!users.isEmpty()) {
            builderClass.getMethod("users", List.class).invoke(builder, users);
        }
        List<String> excludeUsers = CoreProtectAccess.users(data, "excludeUsers");
        if (!excludeUsers.isEmpty()) {
            builderClass.getMethod("excludeUsers", List.class).invoke(builder, excludeUsers);
        }

        // where: a radius round a point, or one whole world, or everywhere
        int radius = CoreProtectAccess.number(data, "radius", 0, 0, maxRadius);
        String worldName = CoreProtectAccess.text(data, "world", "");
        if (!kind.location && (radius > 0 || !worldName.isEmpty())) {
            throw new IllegalArgumentException("改名记录没有位置，不能按世界 / 半径筛选");
        }
        if (radius > 0) {
            builderClass.getMethod("radius", Location.class, int.class).invoke(builder, CoreProtectAccess.location(data), radius);
        } else if (!worldName.isEmpty()) {
            World world = org.bukkit.Bukkit.getWorld(worldName);
            if (world == null) {
                throw new IllegalArgumentException("没有这个世界：" + worldName);
            }
            builderClass.getMethod("world", World.class).invoke(builder, world);
        }

        // sub actions (none ticked = all of the kind)
        List<Object> actions = new ArrayList<>();
        for (String name : strings(data, "actions")) {
            String constant = kind.actions.get(name);
            if (constant == null) {
                throw new IllegalArgumentException("“" + kindName + "”记录没有这个操作：" + name);
            }
            actions.add(constant(api, kind.actionEnum, constant));
        }
        if (actions.isEmpty() && !kind.actions.isEmpty() && "click".equals(kindName)) {
            actions.add(constant(api, kind.actionEnum, "INTERACTION"));
        }
        if (actions.isEmpty() && "block".equals(kindName)) {
            actions.add(constant(api, kind.actionEnum, "BREAK"));
            actions.add(constant(api, kind.actionEnum, "PLACE"));
        }
        if (!actions.isEmpty()) {
            builderClass.getMethod(kind.actionSetter, List.class).invoke(builder, actions);
        }

        // include / exclude: blocks and items, or entities
        List<String> include = strings(data, "include");
        List<String> exclude = strings(data, "exclude");
        if (kind.include == null && (!include.isEmpty() || !exclude.isEmpty())) {
            throw new IllegalArgumentException("“" + kindName + "”记录不能按方块 / 物品 / 实体筛选");
        }
        if ("materials".equals(kind.include)) {
            if (!include.isEmpty()) {
                builderClass.getMethod("includeMaterials", List.class).invoke(builder, materials(include));
            }
            if (!exclude.isEmpty()) {
                builderClass.getMethod("excludeMaterials", List.class).invoke(builder, materials(exclude));
            }
        } else if ("entities".equals(kind.include)) {
            if (!include.isEmpty()) {
                builderClass.getMethod("includeEntities", List.class).invoke(builder, entities(include));
            }
            if (!exclude.isEmpty()) {
                builderClass.getMethod("excludeEntities", List.class).invoke(builder, entities(exclude));
            }
        }

        // text: what a chat message / command starts with
        List<String> starts = strings(data, "textStarts");
        List<String> notStarts = strings(data, "textNotStarts");
        if (!kind.text && (!starts.isEmpty() || !notStarts.isEmpty())) {
            throw new IllegalArgumentException("只有聊天 / 命令记录能按开头文字筛选");
        }
        for (String prefix : concat(starts, notStarts)) {
            if (prefix.codePointCount(0, prefix.length()) < 3 || prefix.length() > 100) {
                throw new IllegalArgumentException("开头文字至少 3 个字、最多 100 个字：" + prefix);
            }
        }
        if (starts.size() > 10 || notStarts.size() > 10) {
            throw new IllegalArgumentException("开头文字一次最多 10 条");
        }
        if (!starts.isEmpty()) {
            builderClass.getMethod("textStartsWithAny", List.class).invoke(builder, starts);
        }
        if (!notStarts.isEmpty()) {
            builderClass.getMethod("textStartsWithNone", List.class).invoke(builder, notStarts);
        }

        builderClass.getMethod("limit", int.class, int.class).invoke(builder, page * perPage, perPage + 1);
        Object options = builderClass.getMethod("build").invoke(builder);
        List<?> rows = (List<?>) api.getClass().getMethod(kind.method, optionsClass).invoke(api, options);
        JsonArray list = new JsonArray();
        int count = 0;
        for (Object row : rows == null ? List.of() : rows) {
            if (count++ >= perPage) {
                break;
            }
            list.add(row(kindName, row));
        }
        JsonObject result = new JsonObject();
        result.addProperty("kind", kindName);
        result.add("rows", list);
        result.addProperty("page", page);
        result.addProperty("more", rows != null && rows.size() > perPage);
        return result;
    }

    private static Object constant(Object api, String enumName, String constant) throws ClassNotFoundException {
        Class<?> type = Class.forName("net.coreprotect.api." + enumName, false, api.getClass().getClassLoader());
        for (Object value : type.getEnumConstants()) {
            if (((Enum<?>) value).name().equals(constant)) {
                return value;
            }
        }
        throw new IllegalArgumentException("这个 CoreProtect 不支持 " + enumName + "." + constant);
    }

    private static List<String> strings(JsonObject data, String key) {
        List<String> result = new ArrayList<>();
        if (data.has(key) && data.get(key).isJsonArray()) {
            for (JsonElement element : data.getAsJsonArray(key)) {
                String value = element.getAsString().strip();
                if (!value.isEmpty() && !result.contains(value)) {
                    result.add(value);
                }
            }
        }
        if (result.size() > 50) {
            throw new IllegalArgumentException(key + " 一次最多 50 个");
        }
        return result;
    }

    private static List<String> concat(List<String> a, List<String> b) {
        List<String> result = new ArrayList<>(a);
        result.addAll(b);
        return result;
    }

    private static List<Material> materials(List<String> names) {
        List<Material> result = new ArrayList<>();
        for (String name : names) {
            Material material = Material.matchMaterial(name.toLowerCase(Locale.ROOT));
            if (material == null) {
                throw new IllegalArgumentException("没有这种方块 / 物品：" + name);
            }
            result.add(material);
        }
        return result;
    }

    @SuppressWarnings("deprecation")
    private static List<EntityType> entities(List<String> names) {
        List<EntityType> result = new ArrayList<>();
        for (String name : names) {
            String key = name.toLowerCase(Locale.ROOT).replaceFirst("^minecraft:", "");
            EntityType type = EntityType.fromName(key);
            if (type == null) {
                try {
                    type = EntityType.valueOf(key.toUpperCase(Locale.ROOT));
                } catch (IllegalArgumentException error) {
                    throw new IllegalArgumentException("没有这种实体：" + name);
                }
            }
            result.add(type);
        }
        return result;
    }

    /** One result of any kind as JSON: the fields its class has. */
    static JsonObject row(String kind, Object result) throws ReflectiveOperationException {
        Class<?> type = result.getClass();
        JsonObject row = new JsonObject();
        row.addProperty("kind", kind);
        row.addProperty("player", String.valueOf(call(type, result, "getPlayer")));
        row.addProperty("time", (Long) call(type, result, "getTimestamp"));
        row.addProperty("action", String.valueOf(call(type, result, "getActionString")));
        Object material = optional(type, result, "getType");
        if (material instanceof Material m) {
            row.addProperty("target", m.getKey().toString());
        }
        Object entity = optional(type, result, "getEntityType");
        if (entity instanceof EntityType e && !row.has("target")) {
            row.addProperty("target", e.getKey().toString());
        }
        Object amount = optional(type, result, "getAmount");
        if (amount instanceof Integer n) {
            row.addProperty("amount", n);
        }
        Object source = optional(type, result, "getSource");
        if (source != null) {
            row.addProperty("source", String.valueOf(source));
        }
        Object transaction = optional(type, result, "getTransactionActionString");
        if (transaction != null) {
            row.addProperty("transaction", String.valueOf(transaction));
        }
        Object lines = optional(type, result, "getLines");
        Object message = lines instanceof String[] array ? String.join(" / ", nonEmpty(array)) : optional(type, result, "getMessage");
        if (message != null) {
            row.addProperty("text", String.valueOf(message));
        }
        Object username = optional(type, result, "getUsername");
        if (username != null) {
            row.addProperty("text", String.valueOf(username));
            Object uuid = optional(type, result, "getUuid");
            if (uuid != null) {
                row.addProperty("uuid", String.valueOf(uuid));
            }
        }
        if (!"username".equals(kind)) {
            row.addProperty("world", String.valueOf(call(type, result, "worldName")));
            row.addProperty("x", (Integer) call(type, result, "getX"));
            row.addProperty("y", (Integer) call(type, result, "getY"));
            row.addProperty("z", (Integer) call(type, result, "getZ"));
        }
        Object rolledBack = optional(type, result, "isRolledBack");
        row.addProperty("rolledBack", rolledBack instanceof Boolean b && b);
        return row;
    }

    private static List<String> nonEmpty(String[] lines) {
        List<String> result = new ArrayList<>();
        for (String line : lines) {
            if (line != null && !line.isBlank()) {
                result.add(line);
            }
        }
        return result;
    }

    private static Object call(Class<?> type, Object target, String name) throws ReflectiveOperationException {
        return type.getMethod(name).invoke(target);
    }

    private static Object optional(Class<?> type, Object target, String name) throws ReflectiveOperationException {
        Method method;
        try {
            method = type.getMethod(name);
        } catch (NoSuchMethodException error) {
            return null;
        }
        return method.invoke(target);
    }
}
