import java.util.Properties
import java.util.Base64
import java.net.URI

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
}

androidComponents {
    onVariants(selector().withBuildType("release")) { variant ->
        variant.applicationId.set("com.arborisgroup.workpulse")
    }
}

val signingFile = rootProject.file("key.properties")
val signing = Properties().apply {
    if (signingFile.isFile) signingFile.inputStream().use { load(it) }
}
val releaseApi = providers.gradleProperty("dart-defines").orNull
    ?.split(",")
    ?.mapNotNull { runCatching { String(Base64.getDecoder().decode(it)) }.getOrNull() }
    ?.lastOrNull { it.startsWith("API_BASE_URL=") }
    ?.substringAfter("=")

android {
    namespace = "com.arborisgroup.workpulse_mobile"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        // Preserve existing debug and profile installs on development phones.
        applicationId = "com.arborisgroup.workpulse_mobile"
        manifestPlaceholders["launcherName"] = "Arboris Group"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        create("production") {
            storeFile = signing.getProperty("storeFile")?.let { rootProject.file(it) }
            storePassword = signing.getProperty("storePassword")
            keyAlias = signing.getProperty("keyAlias")
            keyPassword = signing.getProperty("keyPassword")
        }
    }
    buildTypes {
        release {
            signingConfig = signingConfigs.getByName("production")
            manifestPlaceholders["launcherName"] = "WorkPulse"
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}


// Keep local debug builds independent of production signing credentials.
val verifyReleaseInputs = tasks.register("verifyReleaseInputs") {
    val complete = listOf("storeFile", "storePassword", "keyAlias", "keyPassword")
        .all { !signing.getProperty(it).isNullOrBlank() } &&
        rootProject.file(signing.getProperty("storeFile")).isFile
    val validApi = runCatching {
        val api = URI(releaseApi.orEmpty())
        api.scheme == "https" && !api.host.isNullOrBlank() && api.userInfo == null &&
            api.query == null && api.fragment == null &&
            api.path in listOf("", "/", "/api/v1", "/api/v1/")
    }.getOrDefault(false)
    doLast {
        check(complete) { "Configure android/key.properties with an existing release keystore." }
        check(validApi) { "Supply --dart-define=API_BASE_URL=https://your-server/api/v1 for release." }
    }
}
tasks.matching { it.name == "preReleaseBuild" }.configureEach {
    dependsOn(verifyReleaseInputs)
}
