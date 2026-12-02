package dev.serverchatbot.matrixbridge.register;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.function.Function;

/**
 * A small boolean expression over PlaceholderAPI values, used by
 * {@code registration.condition}:
 *
 * <pre>
 *   %player_level% &gt;= 50 and not %player_gamemode% == "CREATIVE"
 *   (%statistic_hours_played% &gt; 10 or %luckperms_in_group_vip% == yes)
 * </pre>
 *
 * Operators: {@code and / &&}, {@code or / ||}, {@code not / !}, brackets,
 * and {@code > >= < <= == = !=}. Two numbers compare as numbers, anything
 * else as case-insensitive text (only {@code == !=}). A lone value is true
 * when it is "true"/"yes" or a non-zero number. An empty condition is always
 * true.
 */
public final class Condition {
    private final Node root;

    private Condition(Node root) {
        this.root = root;
    }

    public static Condition parse(String text) {
        List<String> tokens = tokenize(text == null ? "" : text);
        if (tokens.isEmpty()) {
            return new Condition(resolve -> "true");
        }
        Parser parser = new Parser(tokens);
        Node node = parser.or();
        if (parser.position != tokens.size()) {
            throw new IllegalArgumentException("多余的内容: " + tokens.get(parser.position));
        }
        return new Condition(node);
    }

    /** {@code placeholders} turns "%name%" into its value for the player. */
    public boolean test(Function<String, String> placeholders) {
        return truthy(root.value(placeholders));
    }

    private interface Node {
        String value(Function<String, String> placeholders);
    }

    private static boolean truthy(String value) {
        String text = value == null ? "" : value.trim().toLowerCase(Locale.ROOT);
        if (text.equals("true") || text.equals("yes")) {
            return true;
        }
        Double number = number(text);
        return number != null && number != 0;
    }

    private static Double number(String text) {
        try {
            return Double.parseDouble(text.trim().replace(",", ""));
        } catch (NumberFormatException | NullPointerException notANumber) {
            return null;
        }
    }

    private static String bool(boolean value) {
        return value ? "true" : "false";
    }

    private static boolean compare(String left, String operator, String right) {
        Double a = number(left);
        Double b = number(right);
        if (a != null && b != null) {
            int order = Double.compare(a, b);
            return switch (operator) {
                case ">" -> order > 0;
                case ">=" -> order >= 0;
                case "<" -> order < 0;
                case "<=" -> order <= 0;
                case "!=" -> order != 0;
                default -> order == 0;
            };
        }
        boolean equal = left.trim().equalsIgnoreCase(right.trim());
        return switch (operator) {
            case "==", "=" -> equal;
            case "!=" -> !equal;
            default -> false; // ordering on text (or an unresolved placeholder)
        };
    }

    // ------------------------------------------------------------------ parser

    private static List<String> tokenize(String text) {
        List<String> tokens = new ArrayList<>();
        int i = 0;
        while (i < text.length()) {
            char c = text.charAt(i);
            if (Character.isWhitespace(c)) {
                i++;
            } else if (c == '"' || c == '\'') {
                int end = text.indexOf(c, i + 1);
                if (end < 0) {
                    throw new IllegalArgumentException("引号没有闭合");
                }
                tokens.add("\"" + text.substring(i + 1, end));
                i = end + 1;
            } else if (c == '%') {
                int end = text.indexOf('%', i + 1);
                if (end < 0) {
                    throw new IllegalArgumentException("占位符缺少结尾的 %");
                }
                tokens.add(text.substring(i, end + 1));
                i = end + 1;
            } else if ("()".indexOf(c) >= 0) {
                tokens.add(String.valueOf(c));
                i++;
            } else if ("<>=!&|".indexOf(c) >= 0) {
                String two = i + 1 < text.length() ? text.substring(i, i + 2) : "";
                if (List.of(">=", "<=", "==", "!=", "&&", "||").contains(two)) {
                    tokens.add(two);
                    i += 2;
                } else if (c == '&' || c == '|') {
                    throw new IllegalArgumentException("请使用 && 或 ||");
                } else {
                    tokens.add(String.valueOf(c));
                    i++;
                }
            } else {
                int start = i;
                while (i < text.length() && !Character.isWhitespace(text.charAt(i))
                        && "()<>=!&|\"'%".indexOf(text.charAt(i)) < 0) {
                    i++;
                }
                tokens.add(text.substring(start, i));
            }
        }
        return tokens;
    }

    private static final class Parser {
        private final List<String> tokens;
        private int position;

        Parser(List<String> tokens) {
            this.tokens = tokens;
        }

        private String peek() {
            return position < tokens.size() ? tokens.get(position) : null;
        }

        private boolean accept(String... options) {
            String next = peek();
            if (next == null) {
                return false;
            }
            for (String option : options) {
                if (next.equalsIgnoreCase(option)) {
                    position++;
                    return true;
                }
            }
            return false;
        }

        Node or() {
            Node left = and();
            while (accept("or", "||")) {
                Node a = left;
                Node b = and();
                left = resolve -> bool(truthy(a.value(resolve)) || truthy(b.value(resolve)));
            }
            return left;
        }

        Node and() {
            Node left = not();
            while (accept("and", "&&")) {
                Node a = left;
                Node b = not();
                left = resolve -> bool(truthy(a.value(resolve)) && truthy(b.value(resolve)));
            }
            return left;
        }

        Node not() {
            if (accept("not", "!")) {
                Node inner = not();
                return resolve -> bool(!truthy(inner.value(resolve)));
            }
            return comparison();
        }

        Node comparison() {
            Node left = value();
            String operator = peek();
            if (operator != null && List.of(">", ">=", "<", "<=", "==", "=", "!=").contains(operator)) {
                position++;
                Node right = value();
                return resolve -> bool(compare(left.value(resolve), operator, right.value(resolve)));
            }
            return left;
        }

        Node value() {
            String token = peek();
            if (token == null) {
                throw new IllegalArgumentException("表达式不完整");
            }
            position++;
            if (token.equals("(")) {
                Node inner = or();
                if (!accept(")")) {
                    throw new IllegalArgumentException("缺少 )");
                }
                return inner;
            }
            if (token.equals(")") || List.of(">", ">=", "<", "<=", "==", "=", "!=", "&&", "||")
                    .contains(token) || token.equalsIgnoreCase("and") || token.equalsIgnoreCase("or")) {
                throw new IllegalArgumentException("此处不应出现 " + token);
            }
            if (token.startsWith("\"")) {
                String literal = token.substring(1);
                return resolve -> literal;
            }
            if (token.startsWith("%")) {
                return resolve -> {
                    String value = resolve.apply(token);
                    return value == null ? token : value;
                };
            }
            return resolve -> token;
        }
    }
}
