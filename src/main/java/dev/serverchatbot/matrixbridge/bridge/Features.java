package dev.serverchatbot.matrixbridge.bridge;

import com.google.gson.JsonArray;

/**
 * hello.features of the Paper edition: what the backend may ask this plugin
 * for. Add a name when a new request or message needs a newer plugin; the
 * backend checks {@code "name" in server["features"]}.
 */
public final class Features {
    private Features() {
    }

    public static JsonArray list() {
        JsonArray features = new JsonArray();
        // 1.1: the backend may send bridge_policy and module_request
        features.add("bridge_policy");
        features.add("module_request");
        // 2.0.0-alpha.2: module_jcoin's jcoin.sync / jcoin.check / jcoin.notify
        features.add("jcoin");
        // 2.1.0: module_social's social.enable / social.say / social.tell
        features.add("social");
        // 2.3.0: web.register (registration from the website, AuthMe's limits) and jcoin.commands
        features.add("web_register");
        features.add("jcoin_commands");
        // 2.6.0: behind a BungeeCord proxy with our proxy plugin, chat / join / quit come from the proxy
        // when the backend says so (bridge_policy proxied)
        features.add("proxied");
        // 2.10.0: behind the proxy, still sends its own chat (message-format) when bridge_policy serverChat is true
        features.add("proxied_chat");
        // 2.11.0: web.perf (服务器性能历史) and web.leaderboard.page up to 500 rows (多服运算排行)
        features.add("web_perf");
        // 2.12.0-beta.9: fawe.* (module_FAWE: FastAsyncWorldEdit schematic libraries)
        features.add("fawe_files");
        // 2.12.0-beta.10: fawe.registry / fawe.validate (module_FAWE: editing schematics on the website)
        features.add("fawe_edit");
        // 2.12.0-beta.14: coreprotect.* (module_coreprotect: CoreProtect lookups and rollbacks on the website) and
        // web.plugins with plugin.yml "provides"
        features.add("coreprotect");
        // 2.12.0-beta.16: coreprotect.lookup with kind (chat, command, container, item, session, sign, username …)
        features.add("coreprotect_kinds");
        return features;
    }
}
