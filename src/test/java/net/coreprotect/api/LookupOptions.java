package net.coreprotect.api;

import org.bukkit.Location;
import org.bukkit.Material;
import org.bukkit.World;
import org.bukkit.entity.EntityType;

import java.util.List;

/** Test stand-in with the builder methods of CoreProtect CE 25.0 (javap of the real jar); it only keeps values. */
public final class LookupOptions {
    public String user;
    public int time;
    public int radius;
    public Location location;
    public World world;
    public int offset = -1;
    public int count = -1;
    public List<Material> includeMaterials = List.of();
    public List<Material> excludeMaterials = List.of();
    public List<String> users = List.of();
    public List<String> excludeUsers = List.of();
    public List<String> textStartsWithAny = List.of();
    public List<String> textStartsWithNone = List.of();
    public List<ContainerAction> containerActions = List.of();
    public List<ItemAction> itemActions = List.of();
    public List<InventoryAction> inventoryActions = List.of();
    public List<BlockAction> blockActions = List.of();
    public List<SessionAction> sessionActions = List.of();
    public List<EntityAction> entityActions = List.of();
    public List<EntityType> includeEntities = List.of();
    public List<EntityType> excludeEntities = List.of();

    public static Builder builder() {
        return new Builder();
    }

    public static final class Builder {
        private final LookupOptions o = new LookupOptions();

        public Builder user(String value) { o.user = value; return this; }
        public Builder time(int value) { o.time = value; return this; }
        public Builder location(Location value) { o.location = value; return this; }
        public Builder radius(Location at, int value) { o.location = at; o.radius = value; return this; }
        public Builder world(World value) { o.world = value; return this; }
        public Builder limit(int offset, int count) { o.offset = offset; o.count = count; return this; }
        public Builder includeMaterials(List<Material> v) { o.includeMaterials = List.copyOf(v); return this; }
        public Builder excludeMaterials(List<Material> v) { o.excludeMaterials = List.copyOf(v); return this; }
        public Builder users(List<String> v) { o.users = List.copyOf(v); return this; }
        public Builder excludeUsers(List<String> v) { o.excludeUsers = List.copyOf(v); return this; }
        public Builder textStartsWithAny(List<String> v) { check(v); o.textStartsWithAny = List.copyOf(v); return this; }
        public Builder textStartsWithNone(List<String> v) { check(v); o.textStartsWithNone = List.copyOf(v); return this; }
        public Builder containerActions(List<ContainerAction> v) { o.containerActions = List.copyOf(v); return this; }
        public Builder itemActions(List<ItemAction> v) { o.itemActions = List.copyOf(v); return this; }
        public Builder inventoryActions(List<InventoryAction> v) { o.inventoryActions = List.copyOf(v); return this; }
        public Builder blockActions(List<BlockAction> v) { o.blockActions = List.copyOf(v); return this; }
        public Builder sessionActions(List<SessionAction> v) { o.sessionActions = List.copyOf(v); return this; }
        public Builder entityActions(List<EntityAction> v) { o.entityActions = List.copyOf(v); return this; }
        public Builder includeEntities(List<EntityType> v) { o.includeEntities = List.copyOf(v); return this; }
        public Builder excludeEntities(List<EntityType> v) { o.excludeEntities = List.copyOf(v); return this; }
        public LookupOptions build() { return o; }

        private static void check(List<String> values) {
            for (String value : values) {
                if (value.codePointCount(0, value.length()) < 3) {
                    throw new IllegalArgumentException("Text filter prefixes must contain at least three code points");
                }
            }
        }
    }
}
