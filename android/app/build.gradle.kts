import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

val generatedPythonDir = layout.buildDirectory.dir("generated/mudaremote-python")
val generatedAndroidAssetsDir = layout.buildDirectory.dir("generated/android-assets")
// 6.1 interface: ui/shared + ui/android are packed as assets under ui/ (never ui/pc or ui/tools).
val generatedUiAssetsDir = layout.buildDirectory.dir("generated/ui-assets")

// Stable release signing. The keystore lives outside git (android/keystore.properties,
// gitignored) locally, and is materialized from GitHub secrets in CI. When absent,
// builds fall back to the debug key so contributor environments still compile.
val keystoreProperties = Properties().apply {
    val file = rootProject.file("keystore.properties")
    if (file.exists()) file.inputStream().use { load(it) }
}
val hasReleaseSigning = keystoreProperties.isNotEmpty()

// ABIs packaged into the APK (Chaquopy takes them from ndk.abiFilters). The default keeps both the
// phone ABI and x86_64 so the debug build runs in the CI emulator; the release workflow passes
// -PmudaAbis=arm64-v8a to ship a phone-only APK (the x86_64 Python runtime is the bulk of the saving).
val mudaAbis: List<String> = (findProperty("mudaAbis") as String?)
    ?.split(",")?.map { it.trim() }?.filter { it.isNotEmpty() }
    ?.takeIf { it.isNotEmpty() }
    ?: listOf("arm64-v8a", "x86_64")
val preparePythonRuntime by tasks.registering(Sync::class) {
    from(projectDir.parentFile.parentFile) {
        include("mudae_bot.py", "mudae_core/**/*.py")
    }
    from("src/main/python") { include("**/*.py") }
    into(generatedPythonDir)
}
val prepareUiAssets by tasks.registering(Sync::class) {
    from(projectDir.parentFile.parentFile.resolve("ui")) {
        include("shared/**", "android/**")
        // The fake bridge and its fixture are for development and screenshots only: a phone
        // must never show made-up profiles, so the page fails loudly instead.
        exclude("shared/bridge.fake.js", "shared/fixture.schema.js")
    }
    into(generatedUiAssetsDir.map { it.dir("ui") })
}
val generateAndroidSchema by tasks.registering(Exec::class) {
    commandLine(
        "python",
        projectDir.parentFile.parentFile.resolve("android/generate_schema.py").absolutePath,
        projectDir.parentFile.parentFile.absolutePath,
        generatedAndroidAssetsDir.get().asFile.absolutePath,
    )
}

android {
    namespace = "com.mudaremote.android"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.mudafork.android"
        minSdk = 26
        targetSdk = 35
        versionCode = 6
        versionName = "6.1.0"

        ndk {
            abiFilters += mudaAbis
        }

        // ---- SIZE BLOCK D (6.1): keep only English app resources (androidx brings ~80 locales of
        // its own strings). Expected saving: tens of KB. Revert: delete this line.
        resourceConfigurations += listOf("en")
    }

    signingConfigs {
        if (hasReleaseSigning) {
            create("mudaremote") {
                storeFile = rootProject.file(keystoreProperties["storeFile"] as String)
                storePassword = keystoreProperties["storePassword"] as String
                keyAlias = keystoreProperties["keyAlias"] as String
                keyPassword = keystoreProperties["keyPassword"] as String
            }
        }
    }

    buildTypes {
        create("mobile") {
            initWith(getByName("debug"))
            if (hasReleaseSigning) signingConfig = signingConfigs.getByName("mudaremote") else signingConfig = signingConfigs.getByName("debug")
            matchingFallbacks += listOf("debug")
        }
        create("ux") {
            initWith(getByName("mobile"))
            if (hasReleaseSigning) signingConfig = signingConfigs.getByName("mudaremote") else signingConfig = signingConfigs.getByName("debug")
            matchingFallbacks += listOf("mobile", "debug")
        }
        release {
            // ---- SIZE BLOCK B (6.1): R8 code shrinking + resource shrinking. Keep rules for the
            // Python bridge (UiHost and everything Python reaches by name) are in proguard-rules.pro.
            // Expected saving: classes*.dex 2.6 MB -> about 1 MB compressed. Revert: set both to false.
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            if (hasReleaseSigning) signingConfig = signingConfigs.getByName("mudaremote")
        }
    }
    // SIZE BLOCK B, part 2: the published APK is the «ux» build type (android-release.yml runs
    // assembleUx), which starts from debug. It shrinks only when the release job passes
    // -PmudaMinify=true, so the CI emulator (assembleDebug) never runs an untested shrunk build.
    if ((findProperty("mudaMinify") as String?) == "true") {
        buildTypes.getByName("ux") {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }

    // ---- SIZE BLOCK A (6.1): store native libraries compressed in the APK (libpython, libcrypto,
    // libssl, libsqlite3 are about 11 MB stored per ABI). Android extracts them at install time, so
    // the download and APK shrink by about 5-6 MB (arm64) while the installed size grows by the same
    // libraries once. Revert: delete this packaging block.
    packaging {
        jniLibs {
            useLegacyPackaging = true
            // ---- SIZE BLOCK E (6.1): the SQLite library (about 1.1 MB stored, ~0.5 MB compressed per
            // ABI). Nothing on the Android path imports sqlite3 (only mudae_core/worker_outbox.py of the
            // Cloud worker, which Android never loads; discord.py-self and requests do not use it).
            // If the emulator walk says «Python engine did not start», revert this line first.
            excludes += listOf("**/libsqlite3_python.so")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    sourceSets.getByName("main") {
        assets.srcDir(generatedAndroidAssetsDir)
        assets.srcDir(generatedUiAssetsDir)
    }
}

chaquopy {
    defaultConfig {
        version = "3.11"
        // Only what the Android engine imports (the desktop-only inquirer and keyring packages of
        // requirements.txt are imported lazily by desktop code paths and are not needed here).
        pip {
            install("discord.py-self==2.0.1")
            install("requests>=2.31,<3")
        }
        // ---- SIZE BLOCK C (6.1): compile the app's own Python to .pyc at build time and ship no
        // .py source for it (assets/chaquopy/app.imy). Chaquopy then needs the build machine's Python
        // to be 3.11, which both workflows set up (actions/setup-python 3.11). Saving: small in bytes
        // (pyc and py compress alike), but no compile on the first start. If the build stops with a
        // «buildPython» version message, revert this block. The engine code updater is not affected
        // (it downloads .py files into the app's storage and compiles them there).
        // Standard-library trimming (tkinter, test, idlelib, lib2to3, ensurepip, distutils) has no
        // supported Chaquopy setting: its stdlib-*.imy files are prebuilt, so nothing is excluded.
        pyc {
            src = true
        }
    }
    // Package the proven desktop engine directly. Android-only glue lives in
    // src/main/python, while this directory supplies mudae_bot.py and mudae_core.
    sourceSets {
        getByName("main") {
            setSrcDirs(listOf(generatedPythonDir.get().asFile))
        }
    }
}

tasks.matching { it.name.endsWith("PythonSources") }.configureEach {
    dependsOn(preparePythonRuntime)
}
tasks.matching { it.name.endsWith("Assets") && it.name != "prepareUiAssets" }.configureEach {
    dependsOn(generateAndroidSchema)
    dependsOn(prepareUiAssets)
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.activity:activity-ktx:1.10.0")
    // 6.1 interface host: WebViewAssetLoader + the origin-restricted WebMessage listener.
    implementation("androidx.webkit:webkit:1.12.1")

    testImplementation("junit:junit:4.13.2")
    testImplementation("com.vaadin.external.google:android-json:0.0.20131108.vaadin1")
}
