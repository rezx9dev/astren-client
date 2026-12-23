pluginManagement {
    repositories {
        mavenCentral()
        gradlePluginPortal()
        maven("https://maven.architectury.dev/")
        maven("https://maven.fabricmc.net/")
        maven("https://maven.neoforged.net/releases/")
        maven("https://maven.minecraftforge.net/")
        maven("https://maven.kikugie.dev/snapshots")
        maven("https://maven.kikugie.dev/releases")
    }
}

plugins {
    id("dev.kikugie.stonecutter") version "0.6.1"
}

rootProject.name = "astren-shifter"

include(":core")

stonecutter {
    centralScript = "build.gradle.kts"
    kotlinController = true
    create(rootProject) {
        // Wave 1 (v1.0.0): MC 1.20.1 through 26.4 across Fabric, NeoForge & Forge
        versions(
            "1.20.1-fabric",
            "1.20.1-forge",
            "1.20.4-fabric",
            "1.21.1-fabric",
            "1.21.1-neoforge",
            "1.21.4-fabric",
            "1.21.4-neoforge",
            "1.21.5-fabric",
            "1.21.5-neoforge",
            "26.4-fabric",
            "26.4-neoforge"
        )
        vcsVersion = "1.21.4-fabric"
    }
}
