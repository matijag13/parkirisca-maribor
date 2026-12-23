import java.util.Properties

plugins {
    id("com.android.application")
    id("dev.flutter.flutter-gradle-plugin")
}

// Prijava in potisna obvestila; brez te datoteke (ni v gitu) se aplikacija zgradi brez Firebase.
if (file("google-services.json").exists()) {
    apply(plugin = "com.google.gms.google-services")
}

// android/key.properties in ključ za podpis nista v gitu; brez njiju se podpiše z razvojnim ključem.
val podpis = Properties().apply {
    val f = rootProject.file("key.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}

android {
    namespace = "si.parkiranjemb.app"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "si.parkiranjemb.app"
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        versionCode = flutter.versionCode
        versionName = flutter.versionName
    }

    signingConfigs {
        if (!podpis.isEmpty) {
            create("izdaja") {
                storeFile = rootProject.file(podpis.getProperty("storeFile"))
                storePassword = podpis.getProperty("storePassword")
                keyAlias = podpis.getProperty("keyAlias")
                keyPassword = podpis.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.getByName(if (podpis.isEmpty) "debug" else "izdaja")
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
