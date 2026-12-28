// Shared, Android-free code of the live-stats apps: event model, action log, box score,
// pipeline JSONL import/export, game files. Used by mobile/android (prototype) and
// mobile/app (store app); each of the two Gradle projects includes it as ":core".
plugins {
    id("org.jetbrains.kotlin.jvm")
}

// one build directory per including project, so the two projects never share outputs
layout.buildDirectory.set(rootProject.layout.buildDirectory.dir("shared/core"))

kotlin {
    jvmToolchain(17)
}

dependencies {
    // JsonObject keeps the field order and unknown pipeline fields; no compiler plugin needed
    api("org.jetbrains.kotlinx:kotlinx-serialization-json:1.9.0")
    testImplementation("junit:junit:4.13.2")
}
