package dev.serverchatbot.matrixbridge.web.fawe;

import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class FaweRegistryTest {
    @Test
    void propertyNamesOfABlockState() {
        assertEquals("[\"facing\",\"half\",\"shape\",\"waterlogged\"]", FaweRegistry.propertyNames(
                "minecraft:oak_stairs[facing=north,half=bottom,shape=straight,waterlogged=false]").toString());
        assertEquals("[]", FaweRegistry.propertyNames("minecraft:stone").toString());
    }
}
