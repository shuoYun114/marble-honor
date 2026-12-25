#include <android/log.h>
#include <dirent.h>
#include <fcntl.h>
#include <jni.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/system_properties.h>
#include <unistd.h>

#include <atomic>
#include <cerrno>
#include <cstring>
#include <mutex>
#include <string>
#include <string_view>
#include <vector>

#include "dobby.h"
#include "lsplant.hpp"
#include "xdl.h"

extern "C" void *marble_xdl_dsym_prefix(void *handle, const char *symbol, size_t *symbol_size);

namespace {

constexpr const char *kTag = "MarbleHook";
constexpr const char *kDisableFile = "/data/adb/marblehook_disable";
constexpr const char *kDisableProp = "persist.sys.marblehook.disable";
constexpr const char *kCoreDexPath = "/system/framework/marblehook/marblehook-core.dex";
constexpr const char *kModulesDir = "/system/etc/marblehook/modules.d";
constexpr const char *kUserScopesFile = "/data/system/marblehook/scopes.json";
constexpr size_t kMaxUserScopesBytes = 512 * 1024;

constexpr const char *kSymAndroidRuntimeStart =
    "_ZN7android14AndroidRuntime5startEPKcRKNS_6VectorINS_7String8EEEb";
constexpr const char *kSymAndroidRuntimeStartVm =
    "_ZN7android14AndroidRuntime7startVmEPP7_JavaVMPP7_JNIEnvbb";

// MagicOS 11 (Android 17 / API 37) exact JNI signatures verified against framework.jar
constexpr const char *kSigForkSystemServer = "(II[II[[IJJ)I";
constexpr const char *kSigForkAndSpecialize =
    "(II[II[[IILjava/lang/String;Ljava/lang/String;[I[IZLjava/lang/String;Ljava/lang/String;"
    "ZZ[Ljava/lang/String;[Ljava/lang/String;ZZZ)I";
constexpr const char *kSigSpecializeAppProcess =
    "(II[II[[IILjava/lang/String;Ljava/lang/String;ZLjava/lang/String;Ljava/lang/String;"
    "Z[Ljava/lang/String;[Ljava/lang/String;ZZZ)V";

#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, kTag, __VA_ARGS__)
#define LOGW(...) __android_log_print(ANDROID_LOG_WARN, kTag, __VA_ARGS__)
#define LOGE(...) __android_log_print(ANDROID_LOG_ERROR, kTag, __VA_ARGS__)

bool is_killswitch_active() {
    if (access(kDisableFile, F_OK) == 0) {
        return true;
    }
    char prop[PROP_VALUE_MAX] = {0};
    if (__system_property_get(kDisableProp, prop) > 0 && strcmp(prop, "1") == 0) {
        return true;
    }
    return false;
}

bool read_file_all(const char *path, std::string &out, size_t max_bytes = 16 * 1024 * 1024) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return false;
    struct stat st {};
    if (fstat(fd, &st) != 0 || st.st_size <= 0 || static_cast<size_t>(st.st_size) > max_bytes) {
        close(fd);
        return false;
    }
    out.resize(static_cast<size_t>(st.st_size));
    size_t done = 0;
    while (done < out.size()) {
        ssize_t n = read(fd, out.data() + done, out.size() - done);
        if (n <= 0) {
            close(fd);
            return false;
        }
        done += static_cast<size_t>(n);
    }
    close(fd);
    return true;
}

// /system is immutable. Read system module scopes once in zygote.
std::vector<std::string> &system_scopes() {
    static std::vector<std::string> scopes;
    return scopes;
}

void read_system_scopes() {
    DIR *dir = opendir(kModulesDir);
    if (!dir) {
        LOGE("modules.d open failed errno=%d", errno);
        return;
    }

    struct dirent *ent = nullptr;
    while ((ent = readdir(dir)) != nullptr) {
        size_t len = strlen(ent->d_name);
        if (len < 6 || strcmp(ent->d_name + len - 5, ".json") != 0) continue;
        std::string full = std::string(kModulesDir) + "/" + ent->d_name;
        std::string content;
        if (!read_file_all(full.c_str(), content)) continue;
        auto en_pos = content.find("\"enabled\"");
        if (en_pos != std::string::npos) {
            size_t p = content.find(':', en_pos + 9);
            if (p != std::string::npos) {
                p++;
                while (p < content.size() && (content[p] == ' ' || content[p] == '\t' || content[p] == '\r' || content[p] == '\n')) p++;
                if (p + 5 <= content.size() && content.compare(p, 5, "false") == 0) {
                    continue;
                }
            }
        }
        auto scopes_pos = content.find("\"scopes\"");
        if (scopes_pos == std::string::npos) continue;
        std::string_view scopes_view(content.data() + scopes_pos, content.size() - scopes_pos);
        auto end = scopes_view.find(']');
        if (end != std::string_view::npos) system_scopes().emplace_back(scopes_view.substr(0, end));
    }
    closedir(dir);
}

bool should_activate_for_system_process(const std::string &process_name) {
    if (process_name.empty()) return false;
    const auto process = "\"" + process_name + "\"";
    const auto package = "\"" + process_name.substr(0, process_name.find(':')) + "\"";
    for (const auto &scopes : system_scopes()) {
        if (scopes.find(process) != std::string::npos || scopes.find(package) != std::string::npos ||
            scopes.find("\"*\"") != std::string::npos) return true;
    }
    return false;
}

// =========================================================================
// User third-party Xposed module registry reader (read in zygote before
// specializing, while still u:r:zygote:s0 with SELinux access to
// system_data_file /data/system/marblehook/scopes.json).
// =========================================================================
struct UserModuleEntry {
    std::string raw_object;
    std::vector<std::string> scopes;
};

struct UserScopesCache {
    std::mutex mu;
    bool loaded = false;
    ino_t ino = 0;
    off_t size = 0;
    time_t mtime_sec = 0;
    long mtime_nsec = 0;
    std::vector<UserModuleEntry> entries;
};

UserScopesCache &user_scopes_cache() {
    static UserScopesCache cache;
    return cache;
}

void skip_ws(std::string_view s, size_t &i) {
    while (i < s.size() && (s[i] == ' ' || s[i] == '\t' || s[i] == '\r' || s[i] == '\n')) ++i;
}

bool parse_json_string(std::string_view s, size_t &i, std::string &out) {
    skip_ws(s, i);
    if (i >= s.size() || s[i] != '"') return false;
    ++i;
    out.clear();
    while (i < s.size()) {
        char c = s[i++];
        if (c == '"') return true;
        if (c == '\\') {
            if (i >= s.size()) return false;
            char esc = s[i++];
            switch (esc) {
                case '"': case '\\': case '/': out.push_back(esc); break;
                case 'b': out.push_back('\b'); break;
                case 'f': out.push_back('\f'); break;
                case 'n': out.push_back('\n'); break;
                case 'r': out.push_back('\r'); break;
                case 't': out.push_back('\t'); break;
                case 'u':
                    if (i + 4 > s.size()) return false;
                    i += 4;
                    out.push_back('?');
                    break;
                default:
                    return false;
            }
        } else {
            out.push_back(c);
        }
    }
    return false;
}

// Skips any JSON value starting at index i.
bool skip_json_value(std::string_view s, size_t &i, int depth = 0) {
    if (depth > 16) return false;
    skip_ws(s, i);
    if (i >= s.size()) return false;
    char c = s[i];
    if (c == '"') {
        std::string dummy;
        return parse_json_string(s, i, dummy);
    }
    if (c == '{') {
        ++i;
        skip_ws(s, i);
        if (i < s.size() && s[i] == '}') { ++i; return true; }
        while (i < s.size()) {
            std::string key;
            if (!parse_json_string(s, i, key)) return false;
            skip_ws(s, i);
            if (i >= s.size() || s[i] != ':') return false;
            ++i;
            if (!skip_json_value(s, i, depth + 1)) return false;
            skip_ws(s, i);
            if (i < s.size() && s[i] == ',') { ++i; continue; }
            if (i < s.size() && s[i] == '}') { ++i; return true; }
            return false;
        }
        return false;
    }
    if (c == '[') {
        ++i;
        skip_ws(s, i);
        if (i < s.size() && s[i] == ']') { ++i; return true; }
        while (i < s.size()) {
            if (!skip_json_value(s, i, depth + 1)) return false;
            skip_ws(s, i);
            if (i < s.size() && s[i] == ',') { ++i; continue; }
            if (i < s.size() && s[i] == ']') { ++i; return true; }
            return false;
        }
        return false;
    }
    // primitive (number / true / false / null)
    size_t start = i;
    while (i < s.size() && s[i] != ',' && s[i] != '}' && s[i] != ']' &&
           s[i] != ' ' && s[i] != '\t' && s[i] != '\r' && s[i] != '\n') {
        ++i;
    }
    return i > start;
}

bool extract_scopes_from_object(std::string_view obj, std::vector<std::string> &scopes) {
    size_t i = 0;
    skip_ws(obj, i);
    if (i >= obj.size() || obj[i] != '{') return false;
    ++i;
    skip_ws(obj, i);
    if (i < obj.size() && obj[i] == '}') return true;
    while (i < obj.size()) {
        std::string key;
        if (!parse_json_string(obj, i, key)) return false;
        skip_ws(obj, i);
        if (i >= obj.size() || obj[i] != ':') return false;
        ++i;
        skip_ws(obj, i);
        if (key == "scopes" && i < obj.size() && obj[i] == '[') {
            ++i;
            skip_ws(obj, i);
            if (i < obj.size() && obj[i] == ']') {
                ++i;
            } else {
                while (i < obj.size()) {
                    std::string item;
                    if (!parse_json_string(obj, i, item)) return false;
                    // Never allow wildcard scopes for third-party user modules.
                    if (!item.empty() && item != "*") {
                        scopes.push_back(std::move(item));
                    }
                    skip_ws(obj, i);
                    if (i < obj.size() && obj[i] == ',') { ++i; continue; }
                    if (i < obj.size() && obj[i] == ']') { ++i; break; }
                    return false;
                }
            }
        } else {
            if (!skip_json_value(obj, i)) return false;
        }
        skip_ws(obj, i);
        if (i < obj.size() && obj[i] == ',') { ++i; continue; }
        if (i < obj.size() && obj[i] == '}') { ++i; return true; }
        return false;
    }
    return false;
}

std::vector<UserModuleEntry> parse_user_scopes_json(std::string_view doc) {
    std::vector<UserModuleEntry> out;
    size_t i = 0;
    skip_ws(doc, i);
    if (i >= doc.size() || doc[i] != '{') return out;
    ++i;
    skip_ws(doc, i);
    if (i < doc.size() && doc[i] == '}') return out;
    while (i < doc.size()) {
        std::string key;
        if (!parse_json_string(doc, i, key)) return {};
        skip_ws(doc, i);
        if (i >= doc.size() || doc[i] != ':') return {};
        ++i;
        skip_ws(doc, i);
        if (key == "modules" && i < doc.size() && doc[i] == '[') {
            ++i;
            skip_ws(doc, i);
            if (i < doc.size() && doc[i] == ']') {
                ++i;
            } else {
                while (i < doc.size()) {
                    skip_ws(doc, i);
                    size_t obj_start = i;
                    if (i >= doc.size() || doc[i] != '{') return {};
                    if (!skip_json_value(doc, i)) return {};
                    size_t obj_end = i;
                    std::string_view slice = doc.substr(obj_start, obj_end - obj_start);
                    UserModuleEntry entry;
                    if (extract_scopes_from_object(slice, entry.scopes) && !entry.scopes.empty()) {
                        entry.raw_object.assign(slice.data(), slice.size());
                        out.push_back(std::move(entry));
                    }
                    skip_ws(doc, i);
                    if (i < doc.size() && doc[i] == ',') { ++i; continue; }
                    if (i < doc.size() && doc[i] == ']') { ++i; break; }
                    return {};
                }
            }
        } else {
            if (!skip_json_value(doc, i)) return {};
        }
        skip_ws(doc, i);
        if (i < doc.size() && doc[i] == ',') { ++i; continue; }
        if (i < doc.size() && doc[i] == '}') { ++i; return out; }
        return {};
    }
    return {};
}

std::string match_user_modules_from_entries(const std::vector<UserModuleEntry> &entries,
                                            const std::string &process_name) {
    if (process_name.empty() || entries.empty()) return {};
    const std::string pkg = process_name.substr(0, process_name.find(':'));
    std::string out;
    for (const auto &entry : entries) {
        bool matched = false;
        for (const auto &s : entry.scopes) {
            if (s == process_name || s == pkg) {
                matched = true;
                break;
            }
        }
        if (!matched) continue;
        if (out.empty()) {
            out.push_back('[');
        } else {
            out.push_back(',');
        }
        out.append(entry.raw_object);
    }
    if (!out.empty()) out.push_back(']');
    return out;
}

std::string match_user_modules_for_process(const std::string &process_name) {
    if (process_name.empty()) return {};
    auto &cache = user_scopes_cache();
    std::lock_guard<std::mutex> lock(cache.mu);
    struct stat st {};
    if (stat(kUserScopesFile, &st) != 0) {
        cache.entries.clear();
        cache.loaded = false;
        return {};
    }
    if (!cache.loaded || cache.ino != st.st_ino || cache.size != st.st_size ||
        cache.mtime_sec != st.st_mtim.tv_sec || cache.mtime_nsec != st.st_mtim.tv_nsec) {
        std::string content;
        if (read_file_all(kUserScopesFile, content, kMaxUserScopesBytes)) {
            cache.entries = parse_user_scopes_json(content);
            cache.ino = st.st_ino;
            cache.size = st.st_size;
            cache.mtime_sec = st.st_mtim.tv_sec;
            cache.mtime_nsec = st.st_mtim.tv_nsec;
            cache.loaded = true;
        } else {
            cache.entries.clear();
            cache.loaded = false;
            return {};
        }
    }
    return match_user_modules_from_entries(cache.entries, process_name);
}

// Dobby <-> LSPlant adapter
static void *dobby_inline_hook(void *target, void *hooker) {
    if (!target || !hooker) return nullptr;
    const uintptr_t page_size = static_cast<uintptr_t>(sysconf(_SC_PAGESIZE));
    const uintptr_t start = reinterpret_cast<uintptr_t>(target) & ~(page_size - 1);
    const uintptr_t end = (reinterpret_cast<uintptr_t>(target) + 32 + page_size - 1) & ~(page_size - 1);
    if (mprotect(reinterpret_cast<void *>(start), end - start,
                 PROT_READ | PROT_WRITE | PROT_EXEC) != 0) {
        LOGW("mprotect(RWX) failed at page=%p len=%zu errno=%d",
             reinterpret_cast<void *>(start), static_cast<size_t>(end - start), errno);
        return nullptr;  // Dobby 1.2 CodePatch writes even if mprotect failed.
    }
    void *orig = nullptr;
    int result = DobbyHook(target, hooker, &orig);
    if (mprotect(reinterpret_cast<void *>(start), end - start, PROT_READ | PROT_EXEC) != 0) {
        LOGE("restore RX failed errno=%d", errno);
    }
    if (result == RS_SUCCESS) {
        return orig;
    }
    LOGE("DobbyHook failed target=%p hooker=%p", target, hooker);
    return nullptr;
}

bool lsplant_inline_unhooker(void *target) {
    if (!target) return false;
    return DobbyDestroy(target) == RT_SUCCESS;
}

// JNI bridge exposed to cn.syhx.marblehook.core.MarbleHookRuntime
jobject JNICALL native_hook_method(JNIEnv *env, jclass, jobject target, jobject hooker, jobject callback) {
    if (!target || !hooker || !callback) return nullptr;
    return lsplant::Hook(env, target, hooker, callback);
}

jboolean JNICALL native_unhook_method(JNIEnv *env, jclass, jobject target) {
    if (!target) return JNI_FALSE;
    return lsplant::UnHook(env, target) ? JNI_TRUE : JNI_FALSE;
}

jboolean JNICALL native_deoptimize(JNIEnv *env, jclass, jobject target) {
    if (!target) return JNI_FALSE;
    return lsplant::Deoptimize(env, target) ? JNI_TRUE : JNI_FALSE;
}

// Process-lifetime DEX buffer so InMemoryDexClassLoader never sees freed memory.
std::string *g_core_dex_buf = nullptr;
std::atomic<bool> g_activated{false};

void clear_exception(JNIEnv *env, const char *where) {
    if (env->ExceptionCheck()) {
        LOGE("JNI exception at %s", where);
        env->ExceptionDescribe();
        env->ExceptionClear();
    }
}

void activate_marblehook(JNIEnv *env, const std::string &process_name, bool is_system_server,
                         const std::string &user_modules_json) {
    if (!env) return;
    if (is_killswitch_active()) {
        LOGW("killswitch active, skipping %s", process_name.c_str());
        return;
    }
    if (g_activated.exchange(true)) {
        return;
    }

    LOGI("activating process=%s uid=%d user_mods=%zu",
         process_name.c_str(), getuid(), user_modules_json.size());
    void *art = xdl_open("libart.so", XDL_DEFAULT);
    if (!art) {
        art = xdl_open("libart.so", XDL_TRY_FORCE_LOAD);
    }
    if (!art) {
        LOGE("xdl_open(libart.so) failed in %s", process_name.c_str());
        return;
    }

    auto resolve = [art](std::string_view symbol, bool prefix) -> void * {
        std::string sym(symbol);
        void *addr = xdl_sym(art, sym.c_str(), nullptr);
        if (!addr) addr = prefix ? marble_xdl_dsym_prefix(art, sym.c_str(), nullptr)
                                 : xdl_dsym(art, sym.c_str(), nullptr);
        // Same void JitCodeCache::(Thread*) adapter as upstream LSPlant jit_code_cache.cxx.
        if (!addr && symbol == "_ZN3art3jit12JitCodeCache19GarbageCollectCacheEPNS_6ThreadE") {
            addr = xdl_dsym(art, "_ZN3art3jit12JitCodeCache12DoCollectionEPNS_6ThreadE", nullptr);
            LOGI("ART JIT DoCollection resolved=%d", addr != nullptr);
        }
        return addr;
    };
    lsplant::InitInfo info{
        .inline_hooker = dobby_inline_hook,
        .inline_unhooker = lsplant_inline_unhooker,
        .art_symbol_resolver = [resolve](std::string_view s) { return resolve(s, false); },
        .art_symbol_prefix_resolver = [resolve](std::string_view s) { return resolve(s, true); },
        .generated_class_name = "MarbleHooker_",
        .generated_source_name = "MarbleHook",
        .generated_field_name = "hooker",
        .generated_method_name = "{target}",
    };

    if (!lsplant::Init(env, info)) {
        LOGE("lsplant::Init failed in %s", process_name.c_str());
        xdl_close(art);
        return;
    }
    // Keep art handle open for process lifetime in case of any deferred symbol lookup.

    LOGI("LSPlant initialized process=%s", process_name.c_str());
    auto *dex_buf = new std::string();
    if (!read_file_all(kCoreDexPath, *dex_buf)) {
        LOGE("failed to read core dex %s", kCoreDexPath);
        delete dex_buf;
        return;
    }
    g_core_dex_buf = dex_buf;

    jobject byte_buf = env->NewDirectByteBuffer(dex_buf->data(), static_cast<jlong>(dex_buf->size()));
    if (!byte_buf || env->ExceptionCheck()) {
        clear_exception(env, "NewDirectByteBuffer");
        return;
    }

    jclass cl_cls = env->FindClass("java/lang/ClassLoader");
    jmethodID get_sys_cl = env->GetStaticMethodID(cl_cls, "getSystemClassLoader", "()Ljava/lang/ClassLoader;");
    jobject parent_cl = env->CallStaticObjectMethod(cl_cls, get_sys_cl);
    if (env->ExceptionCheck()) {
        clear_exception(env, "getSystemClassLoader");
        return;
    }

    jclass dex_cl_cls = env->FindClass("dalvik/system/InMemoryDexClassLoader");
    jmethodID dex_cl_ctor = env->GetMethodID(
        dex_cl_cls, "<init>", "(Ljava/nio/ByteBuffer;Ljava/lang/ClassLoader;)V");
    jobject dex_cl = env->NewObject(dex_cl_cls, dex_cl_ctor, byte_buf, parent_cl);
    if (!dex_cl || env->ExceptionCheck()) {
        clear_exception(env, "InMemoryDexClassLoader.<init>");
        return;
    }

    jmethodID load_cls = env->GetMethodID(cl_cls, "loadClass", "(Ljava/lang/String;)Ljava/lang/Class;");
    jstring rt_name = env->NewStringUTF("cn.syhx.marblehook.core.MarbleHookRuntime");
    auto rt_cls = static_cast<jclass>(env->CallObjectMethod(dex_cl, load_cls, rt_name));
    if (!rt_cls || env->ExceptionCheck()) {
        clear_exception(env, "loadClass(MarbleHookRuntime)");
        return;
    }

    static const JNINativeMethod kBridgeMethods[] = {
        {"nativeHookMethod",
         "(Ljava/lang/reflect/Member;Ljava/lang/Object;Ljava/lang/reflect/Method;)Ljava/lang/reflect/Method;",
         reinterpret_cast<void *>(native_hook_method)},
        {"nativeUnhookMethod", "(Ljava/lang/reflect/Member;)Z",
         reinterpret_cast<void *>(native_unhook_method)},
        {"nativeDeoptimize", "(Ljava/lang/reflect/Member;)Z",
         reinterpret_cast<void *>(native_deoptimize)},
    };
    if (env->RegisterNatives(rt_cls, kBridgeMethods, 3) != JNI_OK) {
        clear_exception(env, "RegisterNatives(MarbleHookRuntime)");
        return;
    }

    jmethodID bootstrap = env->GetStaticMethodID(
        rt_cls, "bootstrap", "(Ljava/lang/String;ZLjava/lang/String;)V");
    if (!bootstrap || env->ExceptionCheck()) {
        clear_exception(env, "GetStaticMethodID(bootstrap)");
        return;
    }

    jstring jproc = env->NewStringUTF(process_name.c_str());
    jstring juser = user_modules_json.empty() ? nullptr : env->NewStringUTF(user_modules_json.c_str());
    env->CallStaticVoidMethod(rt_cls, bootstrap, jproc, is_system_server ? JNI_TRUE : JNI_FALSE, juser);
    if (env->ExceptionCheck()) {
        clear_exception(env, "MarbleHookRuntime.bootstrap");
        return;
    }
    LOGI("Java bootstrap returned in %s (system_server=%d)", process_name.c_str(), is_system_server ? 1 : 0);
}

// Zygote native method wrappers
using ForkSystemServerFn = jint (*)(JNIEnv *, jclass, jint, jint, jintArray, jint, jobjectArray, jlong, jlong);
using ForkAndSpecializeFn = jint (*)(JNIEnv *, jclass, jint, jint, jintArray, jint, jobjectArray, jint,
                                     jstring, jstring, jintArray, jintArray, jboolean,
                                     jstring, jstring, jboolean, jboolean,
                                     jobjectArray, jobjectArray, jboolean, jboolean, jboolean);
using SpecializeAppProcessFn = void (*)(JNIEnv *, jclass, jint, jint, jintArray, jint, jobjectArray, jint,
                                        jstring, jstring, jboolean, jstring, jstring, jboolean,
                                        jobjectArray, jobjectArray, jboolean, jboolean, jboolean);

ForkSystemServerFn g_orig_fork_system_server = nullptr;
ForkAndSpecializeFn g_orig_fork_and_specialize = nullptr;
SpecializeAppProcessFn g_orig_specialize_app_process = nullptr;

std::string jstring_to_utf8(JNIEnv *env, jstring jstr) {
    if (!env || !jstr) return {};
    const char *chars = env->GetStringUTFChars(jstr, nullptr);
    if (!chars) return {};
    std::string res(chars);
    env->ReleaseStringUTFChars(jstr, chars);
    return res;
}

jint hooked_fork_system_server(JNIEnv *env, jclass clazz, jint uid, jint gid, jintArray gids,
                               jint runtime_flags, jobjectArray rlimits,
                               jlong permitted_caps, jlong effective_caps) {
    std::string matched_user = match_user_modules_for_process("android");
    jint pid = g_orig_fork_system_server(
        env, clazz, uid, gid, gids, runtime_flags, rlimits, permitted_caps, effective_caps);
    if (pid == 0) {
        LOGI("nativeForkSystemServer child");
        activate_marblehook(env, "android", true, matched_user);
    }
    return pid;
}

jint hooked_fork_and_specialize(JNIEnv *env, jclass clazz, jint uid, jint gid, jintArray gids,
                                jint runtime_flags, jobjectArray rlimits, jint mount_external,
                                jstring se_info, jstring nice_name, jintArray fds_to_close,
                                jintArray fds_to_ignore, jboolean start_child_zygote,
                                jstring instruction_set, jstring app_data_dir, jboolean is_top_app,
                                jboolean extra_flag, jobjectArray pkg_data_info_list,
                                jobjectArray allowlisted_data_info_list,
                                jboolean bind_mount_app_data_dirs,
                                jboolean bind_mount_app_storage_dirs,
                                jboolean bind_mount_sysprop_overrides) {
    // Capture matched user modules BEFORE fork+specialize drops zygote's SELinux context.
    std::string proc;
    std::string matched_user;
    bool should_activate = false;
    if (!start_child_zygote) {
        proc = jstring_to_utf8(env, nice_name);
        bool sys_match = should_activate_for_system_process(proc);
        matched_user = match_user_modules_for_process(proc);
        should_activate = sys_match || !matched_user.empty();
    }
    jint pid = g_orig_fork_and_specialize(
        env, clazz, uid, gid, gids, runtime_flags, rlimits, mount_external,
        se_info, nice_name, fds_to_close, fds_to_ignore, start_child_zygote,
        instruction_set, app_data_dir, is_top_app, extra_flag, pkg_data_info_list,
        allowlisted_data_info_list, bind_mount_app_data_dirs, bind_mount_app_storage_dirs,
        bind_mount_sysprop_overrides);
    if (pid == 0 && !start_child_zygote && should_activate) {
        activate_marblehook(env, proc, false, matched_user);
    }
    return pid;
}

void hooked_specialize_app_process(JNIEnv *env, jclass clazz, jint uid, jint gid, jintArray gids,
                                   jint runtime_flags, jobjectArray rlimits, jint mount_external,
                                   jstring se_info, jstring nice_name, jboolean is_child_zygote,
                                   jstring instruction_set, jstring app_data_dir, jboolean is_top_app,
                                   jobjectArray pkg_data_info_list,
                                   jobjectArray allowlisted_data_info_list,
                                   jboolean bind_mount_app_data_dirs,
                                   jboolean bind_mount_app_storage_dirs,
                                   jboolean bind_mount_sysprop_overrides) {
    // USAP child is still u:r:zygote:s0 before specialization.
    std::string proc;
    std::string matched_user;
    bool should_activate = false;
    if (!is_child_zygote) {
        proc = jstring_to_utf8(env, nice_name);
        bool sys_match = should_activate_for_system_process(proc);
        matched_user = match_user_modules_for_process(proc);
        should_activate = sys_match || !matched_user.empty();
    }
    g_orig_specialize_app_process(
        env, clazz, uid, gid, gids, runtime_flags, rlimits, mount_external,
        se_info, nice_name, is_child_zygote, instruction_set, app_data_dir, is_top_app,
        pkg_data_info_list, allowlisted_data_info_list, bind_mount_app_data_dirs,
        bind_mount_app_storage_dirs, bind_mount_sysprop_overrides);
    if (!is_child_zygote && should_activate) {
        activate_marblehook(env, proc, false, matched_user);
    }
}

// AndroidRuntime & RegisterNatives interceptors (active ONLY during zygote64 startup)
using RegisterNativesFn = jint (*)(JNIEnv *, jclass, const JNINativeMethod *, jint);
RegisterNativesFn g_orig_register_natives = nullptr;
std::atomic<bool> g_zygote_table_hooked{false};

jint hooked_register_natives(JNIEnv *env, jclass clazz, const JNINativeMethod *methods, jint n_methods) {
    if (g_zygote_table_hooked.load(std::memory_order_acquire)) {
        return g_orig_register_natives(env, clazz, methods, n_methods);
    }
    bool is_zygote_table = false;
    if (methods && n_methods > 0) {
        for (jint i = 0; i < n_methods; ++i) {
            if (methods[i].name && strcmp(methods[i].name, "nativeForkSystemServer") == 0) {
                is_zygote_table = true;
                break;
            }
        }
    }

    if (!is_zygote_table) {
        return g_orig_register_natives(env, clazz, methods, n_methods);
    }

    std::vector<JNINativeMethod> patched(methods, methods + n_methods);
    int hooked_count = 0;
    for (auto &m : patched) {
        if (!m.name || !m.signature || !m.fnPtr) continue;
        if (strcmp(m.name, "nativeForkSystemServer") == 0 &&
            strcmp(m.signature, kSigForkSystemServer) == 0) {
            g_orig_fork_system_server = reinterpret_cast<ForkSystemServerFn>(m.fnPtr);
            m.fnPtr = reinterpret_cast<void *>(hooked_fork_system_server);
            hooked_count++;
        } else if (strcmp(m.name, "nativeForkAndSpecialize") == 0 &&
                   strcmp(m.signature, kSigForkAndSpecialize) == 0) {
            g_orig_fork_and_specialize = reinterpret_cast<ForkAndSpecializeFn>(m.fnPtr);
            m.fnPtr = reinterpret_cast<void *>(hooked_fork_and_specialize);
            hooked_count++;
        } else if (strcmp(m.name, "nativeSpecializeAppProcess") == 0 &&
                   strcmp(m.signature, kSigSpecializeAppProcess) == 0) {
            g_orig_specialize_app_process = reinterpret_cast<SpecializeAppProcessFn>(m.fnPtr);
            m.fnPtr = reinterpret_cast<void *>(hooked_specialize_app_process);
            hooked_count++;
        }
    }

    g_zygote_table_hooked.store(true, std::memory_order_release);
    LOGI("Intercepted Zygote native table: %d/3 methods hooked", hooked_count);
    return g_orig_register_natives(env, clazz, patched.data(), n_methods);
}

std::atomic<bool> g_is_zygote_process{false};

using AndroidRuntimeStartFn = void (*)(void *, const char *, const void *, bool);
using AndroidRuntimeStartVmFn = int (*)(void *, JavaVM **, JNIEnv **, bool, bool);

AndroidRuntimeStartFn g_orig_runtime_start = nullptr;
AndroidRuntimeStartVmFn g_orig_runtime_start_vm = nullptr;

void hooked_runtime_start(void *self, const char *class_name, const void *options, bool zygote) {
    if (zygote && class_name && strcmp(class_name, "com.android.internal.os.ZygoteInit") == 0) {
        g_is_zygote_process.store(true);
        LOGI("AndroidRuntime::start detected ZygoteInit");
    }
    g_orig_runtime_start(self, class_name, options, zygote);
}

int hooked_runtime_start_vm(void *self, JavaVM **p_vm, JNIEnv **p_env, bool zygote, bool primary_zygote) {
    int rc = g_orig_runtime_start_vm(self, p_vm, p_env, zygote, primary_zygote);
    LOGI("startVm rc=%d zygote=%d detected=%d", rc, zygote, g_is_zygote_process.load());
    if (rc == 0 && zygote && g_is_zygote_process.load() && p_env && *p_env && (*p_env)->functions) {
        void *reg_addr = reinterpret_cast<void *>((*p_env)->functions->RegisterNatives);
        if (reg_addr) {
            void *orig = dobby_inline_hook(reg_addr, reinterpret_cast<void *>(hooked_register_natives));
            if (orig) {
                g_orig_register_natives = reinterpret_cast<RegisterNativesFn>(orig);
                LOGI("Hooked JNI RegisterNatives for Zygote bootstrap");
            } else {
                LOGE("Failed to hook JNI RegisterNatives (DobbyHook)");
            }
        }
    }
    return rc;
}

// Only install native hooks in real zygote processes (or explicit test override),
// so ordinary app_process64 tools (settings/am/pm/cmd) stay completely untouched.
bool should_install_native_hooks() {
    const char *force = getenv("MARBLEHOOK_FORCE_TEST");
    if (force && strcmp(force, "1") == 0) {
        return true;
    }
    int fd = open("/proc/self/cmdline", O_RDONLY | O_CLOEXEC);
    if (fd < 0) {
        return false;
    }
    std::string cmdline;
    char buf[512];
    ssize_t n = 0;
    while ((n = read(fd, buf, sizeof(buf))) > 0 && cmdline.size() < 4096) {
        cmdline.append(buf, static_cast<size_t>(n));
    }
    close(fd);
    size_t pos = 0;
    while (pos < cmdline.size()) {
        size_t end = cmdline.find('\0', pos);
        if (end == std::string::npos) end = cmdline.size();
        std::string_view arg(cmdline.data() + pos, end - pos);
        if (arg == "--zygote") {
            return true;
        }
        pos = end + 1;
    }
    return false;
}

__attribute__((constructor)) void marblehook_init() {
    if (is_killswitch_active()) {
        LOGW("killswitch active at constructor, disabled");
        return;
    }
    if (!should_install_native_hooks()) {
        return;
    }

    // Only yield to an enabled framework, never to a manager APK alone.
    for (const char *id : {"zygisk_lsposed", "riru_lsposed", "zygisk_lsposed_mod"}) {
        std::string dir = std::string("/data/adb/modules/") + id;
        if (access((dir + "/module.prop").c_str(), F_OK) == 0 &&
            access((dir + "/disable").c_str(), F_OK) != 0 &&
            access((dir + "/remove").c_str(), F_OK) != 0) {
            LOGI("Yielding to enabled LSPosed module %s", id);
            return;
        }
    }
    read_system_scopes();
    LOGI("zygote constructor gate passed");
    void *rt = xdl_open("libandroid_runtime.so", XDL_DEFAULT);
    if (!rt) {
        LOGE("xdl_open(libandroid_runtime.so) failed");
        return;
    }
    void *start_addr = xdl_sym(rt, kSymAndroidRuntimeStart, nullptr);
    if (!start_addr) start_addr = xdl_dsym(rt, kSymAndroidRuntimeStart, nullptr);
    void *start_vm_addr = xdl_sym(rt, kSymAndroidRuntimeStartVm, nullptr);
    if (!start_vm_addr) start_vm_addr = xdl_dsym(rt, kSymAndroidRuntimeStartVm, nullptr);
    xdl_close(rt);

    if (!start_addr) {
        LOGE("Failed to resolve %s", kSymAndroidRuntimeStart);
        return;
    }
    if (!start_vm_addr) {
        LOGE("Failed to resolve %s", kSymAndroidRuntimeStartVm);
        return;
    }

    void *orig_start = dobby_inline_hook(start_addr, reinterpret_cast<void *>(hooked_runtime_start));
    if (orig_start) {
        g_orig_runtime_start = reinterpret_cast<AndroidRuntimeStartFn>(orig_start);
        LOGI("Hooked AndroidRuntime::start addr=%p orig=%p", start_addr, orig_start);
    } else {
        LOGE("Failed to hook AndroidRuntime::start addr=%p", start_addr);
        return;
    }

    void *orig_vm = dobby_inline_hook(start_vm_addr, reinterpret_cast<void *>(hooked_runtime_start_vm));
    if (orig_vm) {
        g_orig_runtime_start_vm = reinterpret_cast<AndroidRuntimeStartVmFn>(orig_vm);
        LOGI("Hooked AndroidRuntime::startVm addr=%p orig=%p", start_vm_addr, orig_vm);
    } else {
        LOGE("Failed to hook AndroidRuntime::startVm addr=%p", start_vm_addr);
    }
}

}  // namespace
