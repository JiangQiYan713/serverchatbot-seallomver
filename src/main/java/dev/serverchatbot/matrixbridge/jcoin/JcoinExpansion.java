package dev.serverchatbot.matrixbridge.jcoin;

import me.clip.placeholderapi.expansion.PlaceholderExpansion;
import org.bukkit.OfflinePlayer;
import org.bukkit.plugin.Plugin;

import java.util.List;
import java.util.Locale;

/**
 * %jcoin_value% (the player's balance, 0 when none), %jcoin_top% (rank, empty for
 * admins and players without coins), %jcoin_name% (the currency's name),
 * %jcoin_top_N_name% / %jcoin_top_N_value% (N = 1–10). Values come from the
 * cache module_jcoin pushes; registered only when PlaceholderAPI is present.
 */
public final class JcoinExpansion extends PlaceholderExpansion {
    private final Plugin plugin;
    private final Jcoin jcoin;

    public JcoinExpansion(Plugin plugin, Jcoin jcoin) {
        this.plugin = plugin;
        this.jcoin = jcoin;
    }

    @Override
    public String getIdentifier() {
        return "jcoin";
    }

    @Override
    public String getAuthor() {
        return "serverchatbot";
    }

    @Override
    public String getVersion() {
        return plugin.getDescription().getVersion();
    }

    @Override
    public boolean persist() {
        return true;
    }

    @Override
    public String onRequest(OfflinePlayer player, String params) {
        String key = params.toLowerCase(Locale.ROOT);
        if (key.equals("name")) {
            return jcoin.coin();
        }
        if (key.equals("value") || key.equals("top")) {
            Jcoin.Entry entry = player == null ? null : jcoin.entry(player.getName());
            if (key.equals("value")) {
                return entry == null ? "0" : Long.toString(entry.balance());
            }
            return entry == null || entry.rank() <= 0 ? "" : Integer.toString(entry.rank());
        }
        if (key.startsWith("top_")) {
            String[] parts = key.split("_");
            if (parts.length == 3 && parts[1].matches("\\d{1,2}")) {
                int position = Integer.parseInt(parts[1]);
                List<Jcoin.Entry> top = jcoin.top();
                Jcoin.Entry entry = position >= 1 && position <= top.size() ? top.get(position - 1) : null;
                if (parts[2].equals("name")) {
                    return entry == null ? "" : entry.name();
                }
                if (parts[2].equals("value")) {
                    return entry == null ? "" : Long.toString(entry.balance());
                }
            }
        }
        return null;
    }
}
