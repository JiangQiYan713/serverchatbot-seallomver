package dev.serverchatbot.matrixbridge.web.auth;

import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.web.Players;
import org.bukkit.Bukkit;
import org.bukkit.plugin.Plugin;

import java.lang.reflect.Field;
import java.lang.reflect.Method;

/**
 * AuthMe through its own class loader (no compile-time dependency):
 * {@code web.auth} (check a password) and {@code web.password.change}.
 * Tested with AuthMe 5.7.0; the v3 API is unchanged in 6.0.1.
 * Call off the server thread.
 */
public final class AuthMeAccess {
    private static final int MAX_PASSWORD = 256;

    private AuthMeAccess() {
    }

    private static Object api(Plugin authMe) throws ReflectiveOperationException {
        Class<?> type = Class.forName("fr.xephi.authme.api.v3.AuthMeApi", true, authMe.getClass().getClassLoader());
        return type.getMethod("getInstance").invoke(null);
    }

    private static Plugin authMe() {
        Plugin authMe = Bukkit.getPluginManager().getPlugin("AuthMe");
        if (authMe == null || !authMe.isEnabled()) {
            throw new IllegalArgumentException("服务器没有安装 AuthMe");
        }
        return authMe;
    }

    private static boolean registered(Object api, String name) throws ReflectiveOperationException {
        return (boolean) api.getClass().getMethod("isRegistered", String.class).invoke(api, name);
    }

    private static boolean check(Object api, String name, String password) throws ReflectiveOperationException {
        return !password.isEmpty() && password.length() <= MAX_PASSWORD
                && (boolean) api.getClass().getMethod("checkPassword", String.class, String.class)
                .invoke(api, name, password);
    }

    /**
     * web.authme.names: {offset, limit} → {total, names, source}. Every name
     * registered in AuthMe (getRegisteredRealNames, else getRegisteredNames);
     * without AuthMe, the players who have joined this server.
     */
    @SuppressWarnings("unchecked")
    public static JsonObject names(JsonObject data) throws ReflectiveOperationException {
        int offset = Math.max(0, data.has("offset") ? data.get("offset").getAsInt() : 0);
        int limit = Math.max(1, Math.min(500, data.has("limit") ? data.get("limit").getAsInt() : 200));
        java.util.List<String> all;
        String source;
        Plugin authMe = Bukkit.getPluginManager().getPlugin("AuthMe");
        if (authMe != null && authMe.isEnabled()) {
            Object api = api(authMe);
            Method method;
            try {
                method = api.getClass().getMethod("getRegisteredRealNames");
            } catch (NoSuchMethodException older) {
                method = api.getClass().getMethod("getRegisteredNames");
            }
            all = new java.util.ArrayList<>((java.util.Collection<String>) method.invoke(api));
            source = "authme";
        } else {
            all = new java.util.ArrayList<>();
            for (org.bukkit.OfflinePlayer player : Bukkit.getOfflinePlayers()) {
                if (player.getName() != null) {
                    all.add(player.getName());
                }
            }
            source = "players";
        }
        all.sort(String.CASE_INSENSITIVE_ORDER);
        com.google.gson.JsonArray names = new com.google.gson.JsonArray();
        for (int i = offset; i < Math.min(all.size(), offset + limit); i++) {
            names.add(all.get(i));
        }
        JsonObject result = new JsonObject();
        result.addProperty("total", all.size());
        result.add("names", names);
        result.addProperty("source", source);
        return result;
    }

    public static JsonObject authenticate(JsonObject data) throws ReflectiveOperationException {
        String name = Players.name(data);
        Object api = api(authMe());
        boolean registered = registered(api, name);
        JsonObject result = new JsonObject();
        result.addProperty("registered", registered);
        result.addProperty("valid", registered && check(api, name, Players.string(data, "password")));
        return result;
    }

    /**
     * Changes a registered player's AuthMe password. With {@code oldPassword}
     * it must match first; without it (website admins) it is set directly.
     * The new password goes through AuthMe's own rules (length, unsafe list,
     * allowed characters) when AuthMe exposes them.
     */
    public static JsonObject changePassword(JsonObject data) throws ReflectiveOperationException {
        String name = Players.name(data);
        String password = Players.string(data, "newPassword");
        Object api = api(authMe());
        if (!registered(api, name)) {
            throw new IllegalArgumentException("该游戏名还没有在服务器注册");
        }
        if (data.has("oldPassword") && !check(api, name, Players.string(data, "oldPassword"))) {
            JsonObject result = new JsonObject();
            result.addProperty("changed", false);
            result.addProperty("reason", "old_password");
            return result;
        }
        if (password.isEmpty() || password.length() > MAX_PASSWORD) {
            throw new IllegalArgumentException("新密码无效");
        }
        String problem = validate(api, name, password);
        if (problem != null) {
            JsonObject result = new JsonObject();
            result.addProperty("changed", false);
            result.addProperty("reason", "rule");
            result.addProperty("rule", problem);
            return result;
        }
        api.getClass().getMethod("changePassword", String.class, String.class).invoke(api, name, password);
        JsonObject result = new JsonObject();
        result.addProperty("changed", true);
        return result;
    }

    /** AuthMe's ValidationService#validatePassword; null when fine or not reachable. */
    private static String validate(Object api, String name, String password) {
        try {
            Field field = api.getClass().getDeclaredField("validationService");
            field.setAccessible(true);
            Object service = field.get(api);
            Method validate = service.getClass().getMethod("validatePassword", String.class, String.class);
            Object result = validate.invoke(service, password, name);
            if ((boolean) result.getClass().getMethod("hasError").invoke(result)) {
                Object key = result.getClass().getMethod("getMessageKey").invoke(result);
                return String.valueOf(key);
            }
            return null;
        } catch (ReflectiveOperationException | RuntimeException unavailable) {
            return password.length() < 5 ? "PASSWORD_LENGTH" : null;
        }
    }
}
