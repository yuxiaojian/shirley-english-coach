import java.util.Properties

plugins {
    id("com.android.application")
}

// The default base URL is not committed: it comes from private/android.properties (git-ignored) at the
// repo root, key `shirleyUrl`. Without that file the app points at http://localhost:8000 (adb reverse).
val privateProps = Properties().apply {
    val f = rootDir.resolve("../private/android.properties")
    if (f.isFile) f.inputStream().use { load(it) }
}
val shirleyUrl: String = (privateProps.getProperty("shirleyUrl") ?: "http://localhost:8000").trim().trimEnd('/')

android {
    namespace = "app.shirley.coach"
    compileSdk = 37
    buildToolsVersion = "37.0.0"

    defaultConfig {
        applicationId = "app.shirley.coach"
        minSdk = 29
        targetSdk = 37
        versionCode = 1
        versionName = "0.1"
        buildConfigField("String", "DEFAULT_BASE_URL", "\"$shirleyUrl\"")
    }

    buildFeatures {
        buildConfig = true
    }

    buildTypes {
        release {
            isMinifyEnabled = false
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}
