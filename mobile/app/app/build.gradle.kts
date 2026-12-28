import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

// =====================================================================================
//  APPLICATION ID = the package name on Google Play.
//  It can NEVER be changed after the first upload to the Play Console. Decide it before
//  the first upload (store/RELEASE_CHECKLIST.md); this is the only place it is set.
// =====================================================================================
val playApplicationId = "baba.ai"

// Raise versionCode by one for every upload to the Play Console.
val appVersionCode = 11
val appVersionName = "0.9.7"

// ---- upload key (README.md, "Signing") ----------------------------------------------
// keystore.properties (storeFile, storePassword, keyAlias, keyPassword) lives outside the
// repository. Its path comes from the Gradle property `babaUploadKeystoreProperties`
// (~/.gradle/gradle.properties or $GRADLE_USER_HOME/gradle.properties) or the environment
// variable BABA_UPLOAD_KEYSTORE_PROPERTIES. Without it the release build is signed with the
// debug key: installable for testing, but the Play Console rejects it.
fun userGradleProperty(name: String): String? {
    val f = File(System.getProperty("user.home"), ".gradle/gradle.properties")
    if (!f.isFile) return null
    return Properties().apply { f.inputStream().use { load(it) } }.getProperty(name)
}
val keystorePropsPath: String? = (findProperty("babaUploadKeystoreProperties") as String?)
    ?: System.getenv("BABA_UPLOAD_KEYSTORE_PROPERTIES")
    ?: userGradleProperty("babaUploadKeystoreProperties")
val keystoreProps: Properties? = keystorePropsPath?.let { File(it) }?.takeIf { it.isFile }?.let { f ->
    Properties().apply { f.inputStream().use { load(it) } }
}
if (keystoreProps == null) {
    logger.warn("BABA: no upload keystore (babaUploadKeystoreProperties); release builds are signed with the debug key")
}

android {
    namespace = "org.babaai.livestats.app"
    compileSdk = 36
    buildToolsVersion = "36.0.0"

    defaultConfig {
        applicationId = playApplicationId
        minSdk = 26
        targetSdk = 36 // Google Play: new apps and updates must target API 36 from August 2026
        versionCode = appVersionCode
        versionName = appVersionName
    }

    signingConfigs {
        if (keystoreProps != null) {
            create("upload") {
                storeFile = File(keystoreProps.getProperty("storeFile"))
                storePassword = keystoreProps.getProperty("storePassword")
                keyAlias = keystoreProps.getProperty("keyAlias")
                keyPassword = keystoreProps.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        debug {
            // installs next to the release build
            applicationIdSuffix = ".debug"
            versionNameSuffix = "-debug"
        }
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfig = signingConfigs.findByName("upload") ?: signingConfigs.getByName("debug")
        }
    }

    androidResources {
        // German (default) and English; drops the other languages of the libraries
        localeFilters += listOf("de", "en")
        // the detector is memory-mapped from the APK: must be stored uncompressed
        noCompress += "tflite"
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures {
        compose = true
        buildConfig = true
    }
    lint {
        abortOnError = true
        checkReleaseBuilds = true
        // newer library versions exist all the time; not an error for a release
        disable += listOf("GradleDependency", "NewerVersionAvailable", "AndroidGradlePluginVersion")
    }
    testOptions {
        unitTests.isReturnDefaultValues = true
        // Robolectric (screenshot tests) needs the merged resources
        unitTests.isIncludeAndroidResources = true
        unitTests.all { t ->
            // Play Store screenshots (src/test/.../screenshots): only with -PbabaScreenshots, see README
            if (!project.hasProperty("babaScreenshots")) t.exclude("**/screenshots/**")
            else t.systemProperty("roborazzi.test.record", "true")
            t.maxHeapSize = "2g"
            t.systemProperty("baba.screenshotDir", rootProject.file("store/graphics/screenshots").absolutePath)
            // Robolectric downloads its Android jars into the Gradle user home, not ~/.m2
            t.systemProperty("robolectric.localRepositoryDir", File(gradle.gradleUserHomeDir, "robolectric").absolutePath)
        }
    }
}

kotlin {
    jvmToolchain(17)
}

dependencies {
    implementation(project(":core"))
    implementation(project(":ui-common"))

    val composeBom = platform("androidx.compose:compose-bom:2025.06.01")
    implementation(composeBom)
    implementation("androidx.core:core-ktx:1.16.0")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.9.1")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.1")
    implementation("androidx.lifecycle:lifecycle-service:2.9.1")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-core")
    // glyph-based menus (record, pause, undo, swap, zoom, ...); R8 keeps only the icons used
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui")

    val camerax = "1.5.3"
    implementation("androidx.camera:camera-core:$camerax")
    implementation("androidx.camera:camera-camera2:$camerax")
    implementation("androidx.camera:camera-lifecycle:$camerax")
    implementation("androidx.camera:camera-video:$camerax")
    implementation("androidx.camera:camera-view:$camerax")

    // on-device detection (live boxes): LiteRT interpreter + GPU delegate (CPU fallback)
    val litert = "1.4.2"
    implementation("com.google.ai.edge.litert:litert:$litert")
    implementation("com.google.ai.edge.litert:litert-gpu:$litert")
    implementation("com.google.ai.edge.litert:litert-gpu-api:$litert")

    testImplementation("junit:junit:4.13.2")
    // screenshot tests only (JVM rendering with Robolectric + Roborazzi); not in the app
    testImplementation(composeBom)
    testImplementation("androidx.compose.ui:ui-test-junit4")
    testImplementation("org.robolectric:robolectric:4.16")
    testImplementation("io.github.takahirom.roborazzi:roborazzi:1.46.1")
    testImplementation("io.github.takahirom.roborazzi:roborazzi-compose:1.46.1")
    // the empty test activity of createAndroidComposeRule; debug manifest only, not in release
    debugImplementation(composeBom)
    debugImplementation("androidx.compose.ui:ui-test-manifest")
}
