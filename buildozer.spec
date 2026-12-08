[app]

title = CW Keyer Movil
package.name = cwkeyermovil
package.domain = org.ea1frz
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 0.1

requirements = python3,kivy,numpy==1.26.4,charset-normalizer==3.3.2,cython==3.1.0

orientation = portrait
osx.kivy_version = 2.2.0
fullscreen = 0
android.permissions = android.permission.INTERNET, (name=android.permission.WRITE_EXTERNAL_STORAGE;maxSdkVersion=18)
android.api = 33
android.minapi = 24
android.sdk = 33
android.build_tools_version = 33.0.2
android.ndk = 25c
android.ndk_api = 24
android.skip_update = False
android.accept_sdk_license = True
android.archs = arm64-v8a, armeabi-v7a
android.allow_backup = True
android.release_artifact = aab
android.debug_artifact = apk

[buildozer]

log_level = 2
warn_on_root = 1
