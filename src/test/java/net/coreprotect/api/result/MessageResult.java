package net.coreprotect.api.result;

/** Test stand-in (getters of CoreProtect CE 25.0). */
public final class MessageResult {
    private final String player;
    private final String message;

    public MessageResult(String player, String message) {
        this.player = player;
        this.message = message;
    }

    public int getActionId() { return 6; }
    public String getActionString() { return "command"; }
    public String getMessage() { return message; }
    public String getPlayer() { return player; }
    public long getTimestamp() { return 1_700_000_000_000L; }
    public int getX() { return 1; }
    public int getY() { return 64; }
    public int getZ() { return -3; }
    public String worldName() { return "world"; }
}
