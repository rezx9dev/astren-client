plugins {
    java
    id("dev.architectury.loom") version "1.10-SNAPSHOT"
}

val mcVersion = property("deps.minecraft").toString()
val loader = property("loom.platform").toString().lowercase()
val loaderVersion = property("deps.loader_version").toString()
val modVersion = rootProject.property("mod_version").toString()
val isNextGen = mcVersion.startsWith("26.") || (mcVersion.substringBefore(".").toIntOrNull() ?: 0) >= 26

version = "$modVersion+$mcVersion-$loader"
group = rootProject.property("maven_group").toString()

repositories {
    mavenCentral()
    maven("https://maven.architectury.dev/")
    maven("https://maven.fabricmc.net/")
    maven("https://maven.neoforged.net/releases/")
    maven("https://maven.minecraftforge.net/")
}

base {
    archivesName.set("astren-shifter")
}

java {
    val targetJava = if (mcVersion.startsWith("1.20")) JavaVersion.VERSION_17 else JavaVersion.VERSION_21
    sourceCompatibility = targetJava
    targetCompatibility = targetJava
    withSourcesJar()
}

sourceSets {
    main {
        val adapterSrc = if (isNextGen) {
            rootProject.file("src/main/java")
        } else {
            rootProject.file("versions/1.20-1.21/src/main/java")
        }
        java.setSrcDirs(listOf(adapterSrc))
        if (loader != "fabric") java.exclude("**/FabricEntrypoint.java")
        if (loader != "forge") java.exclude("**/ForgeEntrypoint.java")
        if (loader != "neoforge") java.exclude("**/NeoForgeEntrypoint.java")
        resources.setSrcDirs(listOf(rootProject.file("src/main/resources")))
    }
}

dependencies {
    implementation(project(":core"))
    minecraft("com.mojang:minecraft:$mcVersion")
    mappings(loom.officialMojangMappings())

    when (loader) {
        "fabric" -> {
            modImplementation("net.fabricmc:fabric-loader:$loaderVersion")
            if (hasProperty("deps.fabric_api")) {
                modImplementation("net.fabricmc.fabric-api:fabric-api:${property("deps.fabric_api")}")
            }
        }
        "forge" -> {
            "forge"("net.minecraftforge:forge:$mcVersion-$loaderVersion")
        }
        "neoforge" -> {
            "neoForge"("net.neoforged:neoforge:$loaderVersion")
        }
    }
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
    dependsOn(":core:jar")
    from({
        zipTree(project(":core").tasks.named<org.gradle.api.tasks.bundling.Jar>("jar").get().archiveFile.get().asFile)
    })
    from(rootProject.file("LICENSE")) {
        rename { "${it}_astren_shifter" }
    }
}

tasks.withType<JavaCompile>().configureEach {
    options.encoding = "UTF-8"
    options.release.set(if (mcVersion.startsWith("1.20")) 17 else 21)
}
