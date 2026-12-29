plugins {
    java
    id("com.gradleup.shadow") version "9.2.1"
}

group = "dev.serverchatbot"
version = "2.12.0-beta.22"

repositories {
    mavenCentral()
    maven("https://hub.spigotmc.org/nexus/content/repositories/snapshots/") {
        name = "spigotmc"
    }
    maven("https://oss.sonatype.org/content/repositories/snapshots/") {
        name = "sonatype"
    }
    maven("https://repo.papermc.io/repository/maven-public/") {
        name = "papermc"
    }
    maven("https://repo.extendedclip.com/releases/") {
        name = "placeholderapi"
    }
    maven("https://repo.codemc.org/repository/maven-public/") {
        name = "codemc"
    }
}

// Common code is compiled against the Spigot API, so it cannot touch a
// Paper-only method by accident. Paper-specific code lives in src/paper and
// is loaded only when the server is Paper (or a fork: Purpur, Leaf, …).
val adventureVersion = "4.17.0"
val paper: SourceSet by sourceSets.creating {
    compileClasspath += sourceSets.main.get().output
}
// 2.6.0: the BungeeCord / Waterfall proxy edition, in the same jar (BungeeCord reads
// bungee.yml, Paper reads plugin.yml). It only uses the Bukkit-free shared classes
// (net, protocol, format, web.skin.SkinsRestorerSkins).
val bungee: SourceSet by sourceSets.creating {
    compileClasspath += sourceSets.main.get().output + sourceSets.main.get().runtimeClasspath
}

dependencies {
    compileOnly("org.spigotmc:spigot-api:1.21.1-R0.1-SNAPSHOT")
    compileOnly("me.clip:placeholderapi:2.11.6")
    // Only touched by web.SkinsRestorerSkins, which is loaded when SkinsRestorer is enabled.
    compileOnly("net.skinsrestorer:skinsrestorer-api:15.9.0")
    // Only touched by web.player.LuckPermsGroups / LuckPermsOp, when LuckPerms is installed (Paper and the proxy).
    compileOnly("net.luckperms:api:5.4")
    // Only touched by web.perf.WindowsCores, on Windows: the Minecraft server ships JNA (1.21.1: 5.14.0,
    // 26.x: 5.19.1-mojang), so the plugin does not bundle it.
    compileOnly("net.java.dev.jna:jna:5.14.0")
    implementation("com.google.code.gson:gson:2.13.2")
    // Spigot has no Adventure; Paper ships its own, which wins because the
    // plugin class loader asks the server first.
    implementation("net.kyori:adventure-api:$adventureVersion")
    implementation("net.kyori:adventure-text-minimessage:$adventureVersion")
    implementation("net.kyori:adventure-text-serializer-gson:$adventureVersion")
    implementation("net.kyori:adventure-text-serializer-legacy:$adventureVersion")
    implementation("net.kyori:adventure-text-serializer-plain:$adventureVersion")

    "paperCompileOnly"("io.papermc.paper:paper-api:1.21.1-R0.1-SNAPSHOT")
    "bungeeCompileOnly"("net.md-5:bungeecord-api:1.21-R0.4")
    "bungeeCompileOnly"("net.skinsrestorer:skinsrestorer-api:15.9.0")
    "bungeeCompileOnly"("net.luckperms:api:5.4")

    testImplementation("org.spigotmc:spigot-api:1.21.1-R0.1-SNAPSHOT")
    testImplementation("net.md-5:bungeecord-api:1.21-R0.4")
    testImplementation("net.java.dev.jna:jna:5.14.0")
    testImplementation(platform("org.junit:junit-bom:5.13.4"))
    testImplementation("org.junit.jupiter:junit-jupiter")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

sourceSets.test {
    compileClasspath += bungee.output
    runtimeClasspath += bungee.output
}

java {
    toolchain.languageVersion.set(JavaLanguageVersion.of(21))
}

tasks {
    withType<JavaCompile> {
        options.encoding = "UTF-8"
        options.release.set(21)
    }

    processResources {
        filteringCharset = "UTF-8"
        inputs.property("version", project.version)  // rebuild plugin.yml when the version changes
        filesMatching("plugin.yml") {
            expand("version" to project.version)
        }
    }

    named<ProcessResources>("processBungeeResources") {
        filteringCharset = "UTF-8"
        inputs.property("version", project.version)
        filesMatching("bungee.yml") {
            expand("version" to project.version)
        }
    }

    test {
        useJUnitPlatform()
    }

    jar {
        archiveClassifier.set("plain")
        from(paper.output)
        from(bungee.output)
    }

    shadowJar {
        archiveClassifier.set("")
        from(paper.output)
        from(bungee.output)
        relocate("com.google.gson", "dev.serverchatbot.matrixbridge.internal.gson")
        exclude("org/jetbrains/annotations/**", "org/intellij/lang/annotations/**")
        mergeServiceFiles()
    }

    assemble {
        dependsOn(shadowJar)
    }
}
