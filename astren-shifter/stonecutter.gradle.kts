plugins {
    id("dev.kikugie.stonecutter")
}

stonecutter active "1.21.4-fabric"

stonecutter registerChiseled tasks.register("chiseledBuild", stonecutter.chiseled) {
    group = "astren"
    ofTask("build")
}

stonecutter registerChiseled tasks.register("chiseledClean", stonecutter.chiseled) {
    group = "astren"
    ofTask("clean")
}
