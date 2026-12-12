package dev.serverchatbot.matrixbridge.web.auth;

import com.google.gson.JsonObject;
import dev.serverchatbot.matrixbridge.web.Players;
import org.bukkit.Bukkit;
import org.bukkit.configuration.file.YamlConfiguration;
import org.bukkit.plugin.Plugin;

import java.io.File;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.util.List;
import java.util.Locale;
import java.util.regex.Pattern;
import java.util.regex.PatternSyntaxException;

/**
 * Registration from the website, with the same limits as {@code /register} in the game,
 * read from AuthMe's own {@code plugins/AuthMe/config.yml}:
 * <ul>
 *   <li>{@code web.register.rules}: what the registration page shows (enabled, the command form,
 *       name and password lengths);</li>
 *   <li>{@code web.register} {player, password, ip}: checks registration.enabled / type /
 *       secondArg, the name's length and characters, restricted users (name;ip), maxRegPerIp
 *       (names whose last IP is this IP, as AuthMe counts them), the country protection and
 *       AuthMe's password rules; then saves the account through AuthMe's own data source
 *       (registration IP = the website visitor's IP), so it works with every AuthMe database.</li>
 * </ul>
 * Off the server thread.
 */
public final class AuthMeRegister {
    private AuthMeRegister() {
    }

    private static Plugin authMe() {
        Plugin authMe = Bukkit.getPluginManager().getPlugin("AuthMe");
        if (authMe == null || !authMe.isEnabled()) {
            throw new IllegalArgumentException("服务器没有安装 AuthMe");
        }
        return authMe;
    }

    private static YamlConfiguration config(Plugin authMe) {
        return YamlConfiguration.loadConfiguration(new File(authMe.getDataFolder(), "config.yml"));
    }

    private static Object api(Plugin authMe) throws ReflectiveOperationException {
        Class<?> type = Class.forName("fr.xephi.authme.api.v3.AuthMeApi", true, authMe.getClass().getClassLoader());
        return type.getMethod("getInstance").invoke(null);
    }

    private static Object field(Object owner, String name) throws ReflectiveOperationException {
        Field field = owner.getClass().getDeclaredField(name);
        field.setAccessible(true);
        return field.get(owner);
    }

    public static JsonObject rules(JsonObject data) {
        YamlConfiguration config = config(authMe());
        JsonObject result = new JsonObject();
        String type = config.getString("settings.registration.type", "PASSWORD").toUpperCase(Locale.ROOT);
        String second = config.getString("settings.registration.secondArg", "CONFIRMATION").toUpperCase(Locale.ROOT);
        boolean enabled = config.getBoolean("settings.registration.enabled", true);
        String reason = "";
        if (!enabled) {
            reason = "服务器关闭了注册（AuthMe settings.registration.enabled: false）";
        } else if (!"PASSWORD".equals(type)) {
            reason = "服务器用邮箱注册（AuthMe settings.registration.type: " + type + "），请在游戏里注册";
        } else if ("EMAIL_MANDATORY".equals(second)) {
            reason = "服务器注册时必须填写邮箱（secondArg: EMAIL_MANDATORY），请在游戏里注册";
        }
        result.addProperty("enabled", reason.isEmpty());
        result.addProperty("reason", reason);
        result.addProperty("secondArg", second);
        result.addProperty("minName", config.getInt("settings.restrictions.minNicknameLength", 3));
        result.addProperty("maxName", config.getInt("settings.restrictions.maxNicknameLength", 16));
        result.addProperty("nameChars", config.getString("settings.restrictions.allowedNicknameCharacters", "[a-zA-Z0-9_]*"));
        result.addProperty("minPassword", config.getInt("settings.security.minPasswordLength", 5));
        result.addProperty("maxPassword", config.getInt("settings.security.passwordMaxLength", 30));
        result.addProperty("maxPerIp", config.getInt("settings.restrictions.maxRegPerIp", 1));
        return result;
    }

    private static JsonObject refused(String code, String message) {
        JsonObject result = new JsonObject();
        result.addProperty("registered", false);
        result.addProperty("reason", code);
        result.addProperty("message", message);
        return result;
    }

    private static boolean ipMatches(String rule, String ip) {
        if (rule.startsWith("regex:")) {
            try {
                return Pattern.compile(rule.substring(6)).matcher(ip).matches();
            } catch (PatternSyntaxException invalid) {
                return false;
            }
        }
        return Pattern.compile(Pattern.quote(rule).replace("*", "\\E.*\\Q")).matcher(ip).matches();
    }

    private static boolean local(String ip) {
        return "127.0.0.1".equals(ip) || "localhost".equalsIgnoreCase(ip) || "::1".equals(ip);
    }

    @SuppressWarnings("unchecked")
    public static JsonObject register(JsonObject data) throws ReflectiveOperationException {
        Plugin authMe = authMe();
        YamlConfiguration config = config(authMe);
        JsonObject rules = rules(data);
        if (!rules.get("enabled").getAsBoolean()) {
            return refused("disabled", rules.get("reason").getAsString());
        }
        String name = Players.string(data, "player").trim();
        String password = Players.string(data, "password");
        String ip = Players.string(data, "ip").trim();
        int minName = rules.get("minName").getAsInt();
        int maxName = rules.get("maxName").getAsInt();
        if (name.length() < minName || name.length() > maxName) {
            return refused("name_length", "游戏名长度要在 " + minName + "–" + maxName + " 个字符之间");
        }
        try {
            if (!name.matches(rules.get("nameChars").getAsString())) {
                return refused("name_chars", "游戏名含有服务器不允许的字符");
            }
        } catch (PatternSyntaxException invalid) {
            if (!name.matches("[a-zA-Z0-9_]*")) {
                return refused("name_chars", "游戏名含有服务器不允许的字符");
            }
        }
        Object api = api(authMe);
        if ((boolean) api.getClass().getMethod("isRegistered", String.class).invoke(api, name)) {
            return refused("taken", "这个游戏名已经注册过了，请直接登录");
        }
        if (config.getBoolean("settings.restrictions.AllowRestrictedUser", false)) {
            for (String entry : config.getStringList("settings.restrictions.AllowedRestrictedUser")) {
                String[] parts = entry.split(";", 2);
                if (parts.length == 2 && parts[0].trim().equalsIgnoreCase(name) && !ipMatches(parts[1].trim(), ip)) {
                    return refused("restricted", "这个游戏名只能从指定的 IP 注册和登录");
                }
            }
        }
        Object dataSource = field(api, "dataSource");
        int maxPerIp = rules.get("maxPerIp").getAsInt();
        if (maxPerIp > 0 && !ip.isEmpty() && !local(ip)) {
            List<String> others = (List<String>) dataSource.getClass().getMethod("getAllAuthsByIp", String.class)
                    .invoke(dataSource, ip);
            if (others != null && others.size() >= maxPerIp) {
                return refused("ip_limit", "你的 IP 已经注册了 " + others.size() + " 个账号，达到服务器上限（" + maxPerIp + "）");
            }
        }
        if (config.getBoolean("Protection.enableProtection", false) && !ip.isEmpty() && !local(ip)) {
            String country;
            try {
                country = String.valueOf(api.getClass().getMethod("getCountryCode", String.class).invoke(api, ip));
            } catch (ReflectiveOperationException | RuntimeException unavailable) {
                country = "";
            }
            List<String> allowed = config.getStringList("Protection.countries");
            List<String> denied = config.getStringList("Protection.countriesBlacklist");
            if (!country.isEmpty() && !"LOCALHOST".equalsIgnoreCase(country)
                    && ((!allowed.isEmpty() && !allowed.contains(country)) || denied.contains(country))) {
                return refused("country", "服务器不允许你所在的国家或地区注册");
            }
        }
        if (password.isEmpty() || password.length() > 256) {
            return refused("PASSWORD_LENGTH", "密码长度不符合服务器要求");
        }
        if (password.equalsIgnoreCase(name)) {
            return refused("PASSWORD_IS_USERNAME", "密码不能与游戏名相同");
        }
        String problem = validate(api, name, password, rules);
        if (problem != null) {
            return refused(problem, "");
        }
        save(api, dataSource, name, password, ip);
        JsonObject result = new JsonObject();
        result.addProperty("registered", true);
        result.addProperty("name", name);
        return result;
    }

    /** ValidationService#validatePassword (length, unsafe list, allowed characters). */
    private static String validate(Object api, String name, String password, JsonObject rules) {
        try {
            Object service = field(api, "validationService");
            Method validate = service.getClass().getMethod("validatePassword", String.class, String.class);
            Object result = validate.invoke(service, password, name);
            if ((boolean) result.getClass().getMethod("hasError").invoke(result)) {
                return String.valueOf(result.getClass().getMethod("getMessageKey").invoke(result));
            }
            return null;
        } catch (ReflectiveOperationException | RuntimeException unavailable) {
            int length = password.length();
            return length < rules.get("minPassword").getAsInt() || length > rules.get("maxPassword").getAsInt()
                    ? "PASSWORD_LENGTH" : null;
        }
    }

    /** PlayerAuth.builder()…registrationIp(ip) → dataSource.saveAuth; falls back to AuthMeApi.registerPlayer. */
    private static void save(Object api, Object dataSource, String name, String password, String ip)
            throws ReflectiveOperationException {
        String lower = name.toLowerCase(Locale.ROOT);
        try {
            Object security = field(api, "passwordSecurity");
            Object hash = security.getClass().getMethod("computeHash", String.class, String.class)
                    .invoke(security, password, lower);
            ClassLoader loader = api.getClass().getClassLoader();
            Class<?> authType = Class.forName("fr.xephi.authme.data.auth.PlayerAuth", true, loader);
            Object builder = authType.getMethod("builder").invoke(null);
            Class<?> builderType = builder.getClass();
            builderType.getMethod("name", String.class).invoke(builder, lower);
            builderType.getMethod("realName", String.class).invoke(builder, name);
            builderType.getMethod("password", hash.getClass()).invoke(builder, hash);
            builderType.getMethod("registrationDate", long.class).invoke(builder, System.currentTimeMillis());
            if (!ip.isEmpty()) {
                builderType.getMethod("registrationIp", String.class).invoke(builder, ip);
                builderType.getMethod("lastIp", String.class).invoke(builder, ip);
            }
            Object auth = builderType.getMethod("build").invoke(builder);
            Method saveAuth = dataSource.getClass().getMethod("saveAuth", authType);
            if (!(boolean) saveAuth.invoke(dataSource, auth)) {
                throw new IllegalStateException("AuthMe 没有保存账号（数据库错误？详见服务器控制台）");
            }
        } catch (NoSuchMethodException | NoSuchFieldException | ClassNotFoundException older) {
            boolean saved = (boolean) api.getClass().getMethod("registerPlayer", String.class, String.class)
                    .invoke(api, name, password);
            if (!saved) {
                throw new IllegalStateException("AuthMe 没有保存账号（数据库错误？详见服务器控制台）");
            }
        }
    }
}
