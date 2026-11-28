# MudaFork R8 rules (SIZE BLOCK B, see build.gradle.kts).

# Python (Chaquopy) calls these classes and methods by name through reflection:
# UiHost from android_bridge._VaultStore/_ServiceRuntime, and anything else of the app a future
# Python module may reach. Keeping the app's own small package costs little; R8 still shrinks
# Kotlin, androidx and the rest.
-keep class com.mudaremote.android.** { *; }

# Chaquopy's Java runtime (its AAR ships consumer rules too; this keeps it safe either way).
-keep class com.chaquo.python.** { *; }
-dontwarn com.chaquo.python.**

# org.json is part of Android; nothing to keep. WebView JavaScript interfaces are not used
# (the page talks through WebViewCompat.addWebMessageListener).
