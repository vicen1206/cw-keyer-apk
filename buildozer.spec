[app]

title = CW Keyer Movil
package.name = cwkeyermovil
package.domain = org.ea1frz
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 0.1

requirements = python3,kivy,pyjnius,cython<3.0

orientation = portrait
fullscreen = 0
android.permissions = INTERNET
android.api = 33
android.minapi = 24
android.build_tools_version = 33.0.2
android.ndk = 25c
android.ndk_api = 24
android.skip_update = False
android.accept_sdk_license = True
android.archs = arm64-v8a
android.allow_backup = True
android.debug_artifact = apk
android.build_tools_version = 33.0.2
[buildozer]

log_level = 2
warn_on_root = 1
