pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "BabaLiveStatsApp"
include(":app")
// shared with the prototype (mobile/android)
include(":core")
project(":core").projectDir = file("../core")
include(":ui-common")
project(":ui-common").projectDir = file("../ui-common")
