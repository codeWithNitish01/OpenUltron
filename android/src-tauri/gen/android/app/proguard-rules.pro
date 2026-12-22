# Add project specific ProGuard rules here.
# You can control the set of applied configuration files using the
# proguardFiles setting in build.gradle.
#
# For more details, see
#   http://developer.android.com/guide/developing/tools/proguard.html

# If your project uses WebView with JS, uncomment the following
# and specify the fully qualified class name to the JavaScript interface
# class:
#-keepclassmembers class fqcn.of.javascript.interface.for.webview {
#   public *;
#}

# Uncomment this to preserve the line number information for
# debugging stack traces.
#-keepattributes SourceFile,LineNumberTable

# If you keep the line number information, uncomment this to
# hide the original source file name.
#-renamesourcefileattribute SourceFile
# Gemma: its native code looks these classes up by name.
-keep class com.google.ai.edge.litertlm.** { *; }
# "Hey Ultron": sherpa-onnx's native code reads these by name. The rest of its classes aren't used and go.
-keep class com.k2fsa.sherpa.onnx.KeywordSpotter* { *; }
-keep class com.k2fsa.sherpa.onnx.OnlineStream { *; }
-keep class com.k2fsa.sherpa.onnx.Online*ModelConfig { *; }
-keep class com.k2fsa.sherpa.onnx.FeatureConfig { *; }
-keep class com.k2fsa.sherpa.onnx.QnnConfig { *; }
