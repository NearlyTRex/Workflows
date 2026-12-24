// The one function Android calls to start a NativeActivity; it logs and finishes.
#include <android/log.h>
#include <android/native_activity.h>

#include <string>

extern "C" JNIEXPORT void ANativeActivity_onCreate(ANativeActivity* activity, void*, size_t)
{
    const std::string message = "Workflows Android fixture, API " + std::to_string(activity->sdkVersion);
    __android_log_write(ANDROID_LOG_INFO, "fixture", message.c_str());
    ANativeActivity_finish(activity);
}
