package dev.serverchatbot.matrixbridge.placeholder;

import java.util.function.UnaryOperator;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Resolves each {@code %placeholder%} on its own. A placeholder that is
 * misspelled, belongs to a missing expansion, returns null or throws keeps
 * its original text, and the rest of the line still resolves.
 */
public final class PlaceholderTokens {
    public static final Pattern TOKEN = Pattern.compile("%[^%\\s]{1,100}%");

    private PlaceholderTokens() {
    }

    /** {@code resolver} gets one "%name%" at a time; null or an exception keeps it as is. */
    public static String resolveEach(String text, UnaryOperator<String> resolver) {
        if (text == null || text.indexOf('%') < 0) {
            return text;
        }
        Matcher matcher = TOKEN.matcher(text);
        StringBuilder result = new StringBuilder(text.length());
        int last = 0;
        while (matcher.find()) {
            String token = matcher.group();
            String value;
            try {
                value = resolver.apply(token);
            } catch (RuntimeException | LinkageError error) {
                value = null;
            }
            result.append(text, last, matcher.start()).append(value == null ? token : value);
            last = matcher.end();
        }
        return result.append(text, last, text.length()).toString();
    }
}
