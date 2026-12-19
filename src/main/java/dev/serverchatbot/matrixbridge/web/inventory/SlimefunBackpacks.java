package dev.serverchatbot.matrixbridge.web.inventory;

import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.MatrixBridgePlugin;
import org.bukkit.Bukkit;
import org.bukkit.inventory.Inventory;
import org.bukkit.inventory.ItemStack;
import org.bukkit.plugin.Plugin;

import java.lang.reflect.Method;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.TimeUnit;
import java.util.function.Consumer;

/**
 * Contents of Slimefun backpacks found in an inventory. Slimefun keeps them
 * in its own storage (player profile files upstream, a database in the
 * Chinese fork), not in the item, so they are looked up by the backpack item.
 *
 * <p>Works with both APIs, by reflection (no compile dependency):
 * <ul>
 *   <li>Slimefun4 (TheBusyBiscuit): {@code PlayerProfile.getBackpack(ItemStack, Consumer)};</li>
 *   <li>Slimefun4 汉化版 (SlimefunGuguProject): {@code PlayerBackpack.getAsync(ItemStack)}, or
 *       {@code getAsync(ItemStack, Consumer, boolean)} in older builds.</li>
 * </ul>
 */
public final class SlimefunBackpacks {
    private static final String ITEM = "io.github.thebusybiscuit.slimefun4.api.items.SlimefunItem";
    private static final String BACKPACK_ITEM = "io.github.thebusybiscuit.slimefun4.implementation.items.backpacks.SlimefunBackpack";
    private static final String PROFILE = "io.github.thebusybiscuit.slimefun4.api.player.PlayerProfile";
    private static final String BACKPACK = "io.github.thebusybiscuit.slimefun4.api.player.PlayerBackpack";
    private static final long TIMEOUT_SECONDS = 5;
    private static final int MAX_BACKPACKS = 36;

    private SlimefunBackpacks() {
    }

    /** A backpack item and the JSON entry its contents go into. */
    public record Found(JsonObject entry, ItemStack item) {
    }

    private static ClassLoader loader() {
        Plugin slimefun = Bukkit.getPluginManager().getPlugin("Slimefun");
        return slimefun != null && slimefun.isEnabled() ? slimefun.getClass().getClassLoader() : null;
    }

    public static boolean available() {
        return loader() != null;
    }

    /** Server thread: is this a Slimefun backpack (by its Slimefun id)? */
    public static boolean isBackpack(String slimefunId) {
        ClassLoader loader = loader();
        if (loader == null || slimefunId == null) {
            return false;
        }
        try {
            Class<?> item = Class.forName(ITEM, true, loader);
            Object found = item.getMethod("getById", String.class).invoke(null, slimefunId);
            return found != null && Class.forName(BACKPACK_ITEM, true, loader).isInstance(found);
        } catch (ReflectiveOperationException | LinkageError unsupported) {
            return false;
        }
    }

    /**
     * Server thread: starts loading every backpack; the future completes on
     * the server thread once each entry has its "backpack" field (contents,
     * or an error), at most {@link #TIMEOUT_SECONDS} later.
     */
    public static CompletableFuture<Void> fill(MatrixBridgePlugin plugin, List<Found> found) {
        List<CompletableFuture<Void>> loads = new ArrayList<>();
        for (Found backpack : found.subList(0, Math.min(found.size(), MAX_BACKPACKS))) {
            CompletableFuture<Object> loaded = load(backpack.item());
            CompletableFuture<Void> done = loaded
                    .orTimeout(TIMEOUT_SECONDS, TimeUnit.SECONDS)
                    .handle((value, error) -> {
                        CompletableFuture<Void> written = new CompletableFuture<>();
                        Bukkit.getScheduler().runTask(plugin, () -> {
                            backpack.entry().add("backpack", describe(plugin, value, error));
                            written.complete(null);
                        });
                        return written;
                    })
                    .thenCompose(future -> future);
            loads.add(done);
        }
        return CompletableFuture.allOf(loads.toArray(new CompletableFuture[0]));
    }

    private static JsonObject describe(MatrixBridgePlugin plugin, Object backpack, Throwable error) {
        JsonObject result = new JsonObject();
        backpack = unwrap(backpack);
        if (backpack == null) {
            Throwable cause = error instanceof java.util.concurrent.CompletionException && error.getCause() != null
                    ? error.getCause() : error;
            result.addProperty("error", cause == null ? "这个背包还没有被打开过（Slimefun 里没有记录）"
                    : cause instanceof java.util.concurrent.TimeoutException
                    ? "Slimefun 没有返回这个背包（可能还没打开过，或读取超时）"
                    : "Slimefun 读取背包失败：" + reason(cause));
            if (cause != null && !(cause instanceof java.util.concurrent.TimeoutException)) {
                plugin.getLogger().warning("读取 Slimefun 背包失败：" + reason(cause));
            }
            return result;
        }
        try {
            Inventory inventory = (Inventory) backpack.getClass().getMethod("getInventory").invoke(backpack);
            result.addProperty("size", inventory.getSize());
            try {
                result.addProperty("id", String.valueOf(backpack.getClass().getMethod("getId").invoke(backpack)));
            } catch (NoSuchMethodException noId) {
                // some forks have no numeric id
            }
            result.add("contents", ItemJson.slots(inventory.getContents(), dev.serverchatbot.matrixbridge.placeholder.Placeholders::plainLegacy));
        } catch (ReflectiveOperationException | LinkageError | RuntimeException unsupported) {
            result.addProperty("error", "这个 Slimefun 版本无法读取背包内容：" + reason(unsupported));
            plugin.getLogger().warning("读取 Slimefun 背包内容失败：" + reason(unsupported));
        }
        return result;
    }

    private static String reason(Throwable error) {
        Throwable cause = error;
        while ((cause instanceof java.lang.reflect.InvocationTargetException
                || cause instanceof java.util.concurrent.CompletionException) && cause.getCause() != null) {
            cause = cause.getCause();
        }
        String message = cause.getMessage();
        return cause.getClass().getSimpleName() + (message == null || message.isBlank() ? ""
                : "（" + (message.length() > 160 ? message.substring(0, 160) + "…" : message) + "）");
    }

    private static Object unwrap(Object value) {
        if (value instanceof java.util.Optional<?> optional) {
            return optional.orElse(null);
        }
        return value;
    }

    /**
     * Server thread: the PlayerBackpack for an item (null = none stored).
     * Slimefun versions differ in how they hand it out, so every known
     * shape is tried:
     * <ul>
     *   <li>汉化版 2025+: {@code PlayerBackpack.getAsync(ItemStack)} → CompletableFuture;</li>
     *   <li>汉化版 2023–2024: {@code PlayerBackpack.getAsync(ItemStack, Consumer, boolean runOnMainThread)};</li>
     *   <li>other forks: {@code PlayerBackpack.getAsync(ItemStack, Consumer)};</li>
     *   <li>upstream: {@code PlayerProfile.getBackpack(ItemStack, Consumer)} (callback with
     *       the backpack or an Optional; never runs when the item has no id yet).</li>
     * </ul>
     */
    private static CompletableFuture<Object> load(ItemStack item) {
        CompletableFuture<Object> result = new CompletableFuture<>();
        ClassLoader loader = loader();
        if (loader == null) {
            result.completeExceptionally(new IllegalStateException("Slimefun 没有启用"));
            return result;
        }
        List<Method> candidates = new ArrayList<>();
        for (String[] spec : new String[][] {{BACKPACK, "getAsync"}, {BACKPACK, "get"}, {PROFILE, "getBackpack"}}) {
            try {
                for (Method method : Class.forName(spec[0], true, loader).getMethods()) {
                    Class<?>[] types = method.getParameterTypes();
                    if (method.getName().equals(spec[1]) && java.lang.reflect.Modifier.isStatic(method.getModifiers())
                            && types.length >= 1 && types[0] == ItemStack.class) {
                        candidates.add(method);
                    }
                }
            } catch (ClassNotFoundException | LinkageError missing) {
                // not in this Slimefun version
            }
        }
        if (candidates.isEmpty()) {
            result.completeExceptionally(new UnsupportedOperationException("这个 Slimefun 版本没有已知的背包读取接口"));
            return result;
        }
        Throwable last = null;
        for (Method method : candidates) {
            Class<?>[] types = method.getParameterTypes();
            try {
                Consumer<Object> callback = value -> result.complete(unwrap(value));
                Object returned;
                if (types.length == 1) {
                    returned = method.invoke(null, item);
                } else if (types.length == 2 && types[1] == Consumer.class) {
                    returned = method.invoke(null, item, callback);
                } else if (types.length == 3 && types[1] == Consumer.class && types[2] == boolean.class) {
                    returned = method.invoke(null, item, callback, true);
                } else {
                    continue;
                }
                if (returned instanceof CompletableFuture<?> future) {
                    future.whenComplete((value, error) -> {
                        if (error != null) {
                            result.completeExceptionally(error);
                        } else {
                            result.complete(unwrap(value));
                        }
                    });
                } else if (types.length == 1) {
                    result.complete(unwrap(returned));
                }
                return result;
            } catch (ReflectiveOperationException | LinkageError | RuntimeException error) {
                last = error;
            }
        }
        result.completeExceptionally(last != null ? last : new UnsupportedOperationException("没有可用的背包读取接口"));
        return result;
    }
}
