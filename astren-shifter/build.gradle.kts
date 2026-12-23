plugins {
    java
    id("dev.architectury.loom") version "1.10-SNAPSHOT" apply false
}

val mcVersion = property("deps.minecraft").toString()
val loader = property("loom.platform").toString()
val modVersion = rootProject.property("mod_version").toString()

version = "$modVersion+$mcVersion-$loader"
group = rootProject.property("maven_group").toString()

repositories {
    mavenCentral()
    maven("https://maven.architectury.dev/")
    maven("https://maven.fabricmc.net/")
    maven("https://maven.neoforged.net/releases/")
    maven("https://maven.minecraftforge.net/")
}

java {
    val targetJava = if (mcVersion.startsWith("1.20")) JavaVersion.VERSION_17 else JavaVersion.VERSION_21
    sourceCompatibility = targetJava
    targetCompatibility = targetJava
    withSourcesJar()
}

dependencies {
    implementation(project(":core"))
}

tasks.processResources {
    val props = mapOf(
        "version" to modVersion,
        "mc_version" to mcVersion,
        "loader" to loader
    )
    inputs.properties(props)
    filesMatching(listOf("fabric.mod.json", "META-INF/neoforge.mods.toml", "META-INF/mods.toml")) {
        expand(props)
    }
}

tasks.jar {
    archiveBaseName.set("astren-shifter")
    from(rootProject.file("LICENSE")) {
        rename { "${it}_astren_shifter" }
    }
}
