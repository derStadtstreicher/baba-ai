# R8 rules of the release build (minify + resource shrinking).
#
# The app uses no reflection of its own: JSON goes through kotlinx-serialization's
# JsonElement API (no @Serializable classes, no compiler plugin), Compose, CameraX and
# AndroidX ship their own consumer rules, and the activity, service, application and
# FileProvider are kept through the manifest.

# Readable stack traces from Play Console crash reports: upload
# app/build/outputs/mapping/release/mapping.txt with every release (the Play Console takes
# it from the bundle automatically).
-keepattributes SourceFile,LineNumberTable
-renamesourcefileattribute SourceFile

# LiteRT (on-device detection): the native interpreter and the GPU delegate call back into
# their Java classes through JNI and load the interpreter / delegate factories by name; the
# library's consumer rules keep only the @UsedByReflection members. The classes are small.
-keep class org.tensorflow.lite.** { *; }
-dontwarn org.tensorflow.lite.**
