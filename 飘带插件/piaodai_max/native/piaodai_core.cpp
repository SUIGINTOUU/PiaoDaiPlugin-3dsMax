// piaodai_core.cpp - PiaoDaiPlugin v2.6.2 Native C++17 Collision & Physics Core
// Zero external dependencies (Pure C++17 + Win32 Persistent Thread Pool + optional AVX2/FMA).
// Works on Windows (MSVC / MinGW-w64) & Linux (GCC / Clang).

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <limits>
#include <numeric>
#include <type_traits>
#include <unordered_map>
#include <vector>

#ifdef _WIN32
  #ifndef NOMINMAX
    #define NOMINMAX
  #endif
  #ifndef WIN32_LEAN_AND_MEAN
    #define WIN32_LEAN_AND_MEAN
  #endif
  #include <windows.h>
  #include <process.h>
#else
  #include <condition_variable>
  #include <mutex>
  #include <thread>
#endif

#if defined(__AVX2__) && defined(__FMA__)
  #include <immintrin.h>
  #define PD_HAS_AVX2 1
#else
  #define PD_HAS_AVX2 0
#endif

#ifdef _WIN32
  #define PD_API extern "C" __declspec(dllexport)
#else
  #define PD_API extern "C" __attribute__((visibility("default")))
#endif

namespace pd {

static constexpr double PD_EPS = 1e-12;
static constexpr double PD_PI = 3.14159265358979323846;
static constexpr int PD_BVH_MAX_DEPTH = 28;

// ============================================================
// Persistent Lightweight Thread Pool (zero per-substep spawn)
// Never touches 3ds Max / MAXScript / Qt -- pure C++ math only.
// ============================================================
static std::atomic<int> g_max_threads_override{0};
static thread_local bool g_in_pool_worker = false;

class PersistentThreadPool {
public:
    using TaskFn = void(*)(void*, int, int);

    PersistentThreadPool() {
#ifdef _WIN32
        InitializeCriticalSection(&cs_);
        InitializeConditionVariable(&cv_work_);
        InitializeConditionVariable(&cv_done_);
        SYSTEM_INFO si;
        GetSystemInfo(&si);
        hw_threads_ = std::max(1, std::min(8, static_cast<int>(si.dwNumberOfProcessors ? si.dwNumberOfProcessors : 4)));
#else
        unsigned int hw = std::thread::hardware_concurrency();
        hw_threads_ = std::max(1, std::min(8, hw ? static_cast<int>(hw) : 4));
#endif
    }

    int effective_threads() const {
        int ov = g_max_threads_override.load(std::memory_order_relaxed);
        if (ov == 1) return 1;
        if (ov > 1) return std::min(8, std::min(ov, std::max(1, hw_threads_)));
        return hw_threads_;
    }

    template <typename Fn>
    void parallel_for(int count, int min_parallel, Fn&& fn) {
        int n_t = effective_threads();
        if (count <= 0) return;
        if (g_in_pool_worker || n_t <= 1 || count < min_parallel) {
            fn(0, count);
            return;
        }
        int k = std::min(n_t, count);
        if (k <= 1) {
            fn(0, count);
            return;
        }
        ensure_workers(k - 1);
        int actual_workers = std::min(k - 1, worker_count_);
        if (actual_workers <= 0) {
            fn(0, count);
            return;
        }
        int total_shards = actual_workers + 1;
        int chunk = (count + total_shards - 1) / total_shards;

        using RawFn = std::remove_reference_t<Fn>;
        struct Invoker {
            static void call(void* ctx, int b, int e) {
                (*static_cast<RawFn*>(ctx))(b, e);
            }
        };

#ifdef _WIN32
        EnterCriticalSection(&cs_);
        cur_fn_ = &Invoker::call;
        cur_ctx_ = static_cast<void*>(&fn);
        cur_count_ = count;
        cur_chunk_ = chunk;
        cur_active_workers_ = actual_workers;
        cur_remaining_ = actual_workers;
        ++epoch_;
        WakeAllConditionVariable(&cv_work_);
        LeaveCriticalSection(&cs_);

        // Main thread runs shard 0
        int b0 = 0, e0 = std::min(count, chunk);
        if (b0 < e0) fn(b0, e0);

        EnterCriticalSection(&cs_);
        while (cur_remaining_ > 0) {
            SleepConditionVariableCS(&cv_done_, &cs_, INFINITE);
        }
        LeaveCriticalSection(&cs_);
#else
        {
            std::lock_guard<std::mutex> lk(mtx_);
            cur_fn_ = &Invoker::call;
            cur_ctx_ = static_cast<void*>(&fn);
            cur_count_ = count;
            cur_chunk_ = chunk;
            cur_active_workers_ = actual_workers;
            cur_remaining_ = actual_workers;
            ++epoch_;
        }
        cv_work_.notify_all();

        int b0 = 0, e0 = std::min(count, chunk);
        if (b0 < e0) fn(b0, e0);

        {
            std::unique_lock<std::mutex> lk(mtx_);
            cv_done_.wait(lk, [&]() { return cur_remaining_ == 0; });
        }
#endif
    }

private:
    struct WorkerArg {
        PersistentThreadPool* pool;
        int worker_idx; // 1..N-1
    };

    void worker_loop(int worker_idx) {
        g_in_pool_worker = true;
        uint64_t seen_epoch = 0;
        for (;;) {
            TaskFn fn = nullptr;
            void* ctx = nullptr;
            int cnt = 0, chk = 0;
            bool run_me = false;
#ifdef _WIN32
            EnterCriticalSection(&cs_);
            while (epoch_ == seen_epoch) {
                SleepConditionVariableCS(&cv_work_, &cs_, INFINITE);
            }
            seen_epoch = epoch_;
            if (worker_idx <= cur_active_workers_) {
                fn = cur_fn_;
                ctx = cur_ctx_;
                cnt = cur_count_;
                chk = cur_chunk_;
                run_me = true;
            }
            LeaveCriticalSection(&cs_);
#else
            {
                std::unique_lock<std::mutex> lk(mtx_);
                cv_work_.wait(lk, [&]() { return epoch_ != seen_epoch; });
                seen_epoch = epoch_;
                if (worker_idx <= cur_active_workers_) {
                    fn = cur_fn_;
                    ctx = cur_ctx_;
                    cnt = cur_count_;
                    chk = cur_chunk_;
                    run_me = true;
                }
            }
#endif
            if (run_me) {
                int b = worker_idx * chk;
                int e = std::min(cnt, b + chk);
                if (b < e && fn) fn(ctx, b, e);
#ifdef _WIN32
                EnterCriticalSection(&cs_);
                if (--cur_remaining_ == 0) {
                    WakeConditionVariable(&cv_done_);
                }
                LeaveCriticalSection(&cs_);
#else
                {
                    std::lock_guard<std::mutex> lk(mtx_);
                    if (--cur_remaining_ == 0) {
                        cv_done_.notify_one();
                    }
                }
#endif
            }
        }
    }

#ifdef _WIN32
    static unsigned __stdcall win_worker_entry(void* raw) {
        WorkerArg* a = static_cast<WorkerArg*>(raw);
        a->pool->worker_loop(a->worker_idx);
        return 0u;
    }
#endif

    void ensure_workers(int needed) {
        if (worker_count_ >= needed) return;
#ifdef _WIN32
        EnterCriticalSection(&cs_);
        while (worker_count_ < needed && worker_count_ < 7) {
            int wid = worker_count_ + 1;
            WorkerArg* arg = new WorkerArg{this, wid};
            uintptr_t h = _beginthreadex(nullptr, 0, &win_worker_entry, arg, 0, nullptr);
            if (h != 0) {
                CloseHandle(reinterpret_cast<HANDLE>(h));
                ++worker_count_;
            } else {
                delete arg;
                break;
            }
        }
        LeaveCriticalSection(&cs_);
#else
        std::lock_guard<std::mutex> lk(mtx_);
        while (worker_count_ < needed && worker_count_ < 7) {
            int wid = worker_count_ + 1;
            std::thread(&PersistentThreadPool::worker_loop, this, wid).detach();
            ++worker_count_;
        }
#endif
    }

    int hw_threads_ = 1;
    int worker_count_ = 0;
    uint64_t epoch_ = 0;
    TaskFn cur_fn_ = nullptr;
    void* cur_ctx_ = nullptr;
    int cur_count_ = 0;
    int cur_chunk_ = 0;
    int cur_active_workers_ = 0;
    int cur_remaining_ = 0;
#ifdef _WIN32
    CRITICAL_SECTION cs_;
    CONDITION_VARIABLE cv_work_;
    CONDITION_VARIABLE cv_done_;
#else
    std::mutex mtx_;
    std::condition_variable cv_work_;
    std::condition_variable cv_done_;
#endif
};

// Leaked-by-design singleton avoids Windows DllMain/process-exit thread-join deadlocks.
inline PersistentThreadPool& global_thread_pool() {
    static PersistentThreadPool* pool = new PersistentThreadPool();
    return *pool;
}

struct Vec3 {
    double x = 0.0, y = 0.0, z = 0.0;
    Vec3() = default;
    Vec3(double x_, double y_, double z_) : x(x_), y(y_), z(z_) {}
    Vec3 operator+(const Vec3& o) const { return {x + o.x, y + o.y, z + o.z}; }
    Vec3 operator-(const Vec3& o) const { return {x - o.x, y - o.y, z - o.z}; }
    Vec3 operator*(double s) const { return {x * s, y * s, z * s}; }
};

inline double v_dot(const Vec3& a, const Vec3& b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
inline double v_len2(const Vec3& a) { return v_dot(a, a); }
inline double v_len(const Vec3& a) { return std::sqrt(v_len2(a)); }
inline Vec3 v_norm(const Vec3& a, const Vec3& fallback = {0.0, 0.0, 1.0}) {
    double l = v_len(a);
    return (l > PD_EPS) ? Vec3{a.x / l, a.y / l, a.z / l} : fallback;
}
inline Vec3 v_cross(const Vec3& a, const Vec3& b) {
    return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x};
}
inline Vec3 v_lerp(const Vec3& a, const Vec3& b, double t) {
    return {a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t, a.z + (b.z - a.z) * t};
}
inline double smoothstep01(double x) {
    if (x <= 0.0) return 0.0;
    if (x >= 1.0) return 1.0;
    return x * x * (3.0 - 2.0 * x);
}
inline double quintic_smooth01(double x) {
    double t = std::max(0.0, std::min(1.0, x));
    return t * t * t * (t * (t * 6.0 - 15.0) + 10.0);
}

struct AABB {
    double minx = 1e30, miny = 1e30, minz = 1e30;
    double maxx = -1e30, maxy = -1e30, maxz = -1e30;
    inline bool valid() const { return minx <= maxx; }
    inline void expand(double x, double y, double z) {
        if (x < minx) minx = x;
        if (y < miny) miny = y;
        if (z < minz) minz = z;
        if (x > maxx) maxx = x;
        if (y > maxy) maxy = y;
        if (z > maxz) maxz = z;
    }
    inline void expand(const AABB& o) {
        if (o.minx < minx) minx = o.minx;
        if (o.miny < miny) miny = o.miny;
        if (o.minz < minz) minz = o.minz;
        if (o.maxx > maxx) maxx = o.maxx;
        if (o.maxy > maxy) maxy = o.maxy;
        if (o.maxz > maxz) maxz = o.maxz;
    }
    inline double dist2_point(const Vec3& p) const {
        double dx = (p.x < minx) ? (minx - p.x) : ((p.x > maxx) ? (p.x - maxx) : 0.0);
        double dy = (p.y < miny) ? (miny - p.y) : ((p.y > maxy) ? (p.y - maxy) : 0.0);
        double dz = (p.z < minz) ? (minz - p.z) : ((p.z > maxz) ? (p.z - maxz) : 0.0);
        return dx * dx + dy * dy + dz * dz;
    }
    inline bool contains_padded(const Vec3& p, double pad) const {
        return (p.x >= minx - pad && p.x <= maxx + pad &&
                p.y >= miny - pad && p.y <= maxy + pad &&
                p.z >= minz - pad && p.z <= maxz + pad);
    }
    inline bool near_segment(const Vec3& p0, const Vec3& p1, double pad) const {
        double sx0 = std::min(p0.x, p1.x), sx1 = std::max(p0.x, p1.x);
        double sy0 = std::min(p0.y, p1.y), sy1 = std::max(p0.y, p1.y);
        double sz0 = std::min(p0.z, p1.z), sz1 = std::max(p0.z, p1.z);
        return !(sx1 < minx - pad || sx0 > maxx + pad ||
                 sy1 < miny - pad || sy0 > maxy + pad ||
                 sz1 < minz - pad || sz0 > maxz + pad);
    }
};

struct Mat3 {
    Vec3 r0{1.0, 0.0, 0.0};
    Vec3 r1{0.0, 1.0, 0.0};
    Vec3 r2{0.0, 0.0, 1.0};
};

inline Vec3 vm_mul(const Vec3& v, const Mat3& m) {
    return {
        v.x * m.r0.x + v.y * m.r1.x + v.z * m.r2.x,
        v.x * m.r0.y + v.y * m.r1.y + v.z * m.r2.y,
        v.x * m.r0.z + v.y * m.r1.z + v.z * m.r2.z
    };
}
inline Mat3 m_mul(const Mat3& a, const Mat3& b) {
    return {vm_mul(a.r0, b), vm_mul(a.r1, b), vm_mul(a.r2, b)};
}
inline Mat3 m_orthonormalize_frame(const Vec3& side_v, const Vec3& dir_v) {
    Vec3 z = v_norm(dir_v, {0.0, 0.0, 1.0});
    Vec3 x_raw = side_v - z * v_dot(side_v, z);
    Vec3 x;
    if (v_len(x_raw) < 1e-8) {
        Vec3 alt = (std::abs(z.x) < 0.8) ? Vec3{1.0, 0.0, 0.0} : Vec3{0.0, 1.0, 0.0};
        x = v_norm(alt - z * v_dot(alt, z), {1.0, 0.0, 0.0});
    } else {
        x = v_norm(x_raw, {1.0, 0.0, 0.0});
    }
    Vec3 y = v_norm(v_cross(z, x), {0.0, 1.0, 0.0});
    return {x, y, z};
}
inline Mat3 m_axis_angle(const Vec3& axis, double angle) {
    if (std::abs(angle) < PD_EPS) return {};
    Vec3 k = v_norm(axis, {0.0, 0.0, 1.0});
    double c = std::cos(angle), s = std::sin(angle), t = 1.0 - c;
    double x = k.x, y = k.y, z = k.z;
    return {
        {t * x * x + c,     t * x * y + s * z, t * x * z - s * y},
        {t * x * y - s * z, t * y * y + c,     t * y * z + s * x},
        {t * x * z + s * y, t * y * z - s * x, t * z * z + c}
    };
}
inline Mat3 m_min_rotation(const Vec3& u_from, const Vec3& u_to) {
    Vec3 a = v_norm(u_from, {0.0, 0.0, 1.0});
    Vec3 b = v_norm(u_to, a);
    double d = std::max(-1.0, std::min(1.0, v_dot(a, b)));
    if (d > 1.0 - 1e-12) return {};
    if (d < -1.0 + 1e-10) {
        Vec3 alt = (std::abs(a.x) < 0.8) ? Vec3{1.0, 0.0, 0.0} : Vec3{0.0, 1.0, 0.0};
        return m_axis_angle(v_norm(v_cross(a, alt), {1.0, 0.0, 0.0}), PD_PI);
    }
    return m_axis_angle(v_cross(a, b), std::acos(d));
}
inline Mat3 min_rotation_safe(const Vec3& u_from, const Vec3& u_to, const Vec3* fallback_axis = nullptr) {
    Vec3 a = v_norm(u_from, {0.0, 0.0, 1.0});
    Vec3 b = v_norm(u_to, a);
    if (v_dot(a, b) < -0.995) {
        Vec3 ax = fallback_axis ? *fallback_axis : Vec3{1.0, 0.0, 0.0};
        Vec3 proj = ax - a * v_dot(ax, a);
        if (v_len(proj) < 1e-4) {
            Vec3 alt = (std::abs(a.x) > 0.8) ? Vec3{0.0, 1.0, 0.0} : Vec3{1.0, 0.0, 0.0};
            proj = alt - a * v_dot(alt, a);
        }
        return m_axis_angle(v_norm(proj, {1.0, 0.0, 0.0}), PD_PI);
    }
    return m_min_rotation(a, b);
}
inline Mat3 m_transpose(const Mat3& m) {
    return {
        {m.r0.x, m.r1.x, m.r2.x},
        {m.r0.y, m.r1.y, m.r2.y},
        {m.r0.z, m.r1.z, m.r2.z}
    };
}
inline Mat3 m_slerp_approx(const Mat3& m_a, const Mat3& m_b, double t) {
    if (t <= 0.0) return m_a;
    if (t >= 1.0) return m_b;
    Mat3 rel = m_mul(m_transpose(m_a), m_b);
    double trace = rel.r0.x + rel.r1.y + rel.r2.z;
    double cos_ang = std::max(-1.0, std::min(1.0, (trace - 1.0) * 0.5));
    double angle = std::acos(cos_ang);
    if (angle < 1e-8) return m_a;
    double s = 2.0 * std::sin(angle);
    if (std::abs(s) < 1e-5) {
        Vec3 c0{rel.r0.x + 1.0, rel.r1.x, rel.r2.x};
        Vec3 c1{rel.r0.y, rel.r1.y + 1.0, rel.r2.y};
        Vec3 c2{rel.r0.z, rel.r1.z, rel.r2.z + 1.0};
        Vec3 best_c = c0;
        double best_n2 = v_len2(c0);
        if (v_len2(c1) > best_n2) { best_c = c1; best_n2 = v_len2(c1); }
        if (v_len2(c2) > best_n2) { best_c = c2; best_n2 = v_len2(c2); }
        if (best_n2 > 1e-12) {
            return m_mul(m_a, m_axis_angle(v_norm(best_c), angle * t));
        }
        Vec3 z = v_norm(v_lerp(m_a.r2, m_b.r2, t), m_b.r2);
        Vec3 x = v_lerp(m_a.r0, m_b.r0, t);
        return m_orthonormalize_frame(x, z);
    }
    Vec3 ax{(rel.r1.z - rel.r2.y) / s, (rel.r2.x - rel.r0.z) / s, (rel.r0.y - rel.r1.x) / s};
    return m_mul(m_a, m_axis_angle(ax, angle * t));
}

inline Vec3 tangent_hint(const Vec3& normal, const Vec3* prefer_dir = nullptr) {
    if (prefer_dir != nullptr) {
        Vec3 proj = *prefer_dir - normal * v_dot(*prefer_dir, normal);
        if (v_len(proj) > 1e-5) return v_norm(proj);
    }
    Vec3 alt = (std::abs(normal.x) < 0.8) ? Vec3{1.0, 0.0, 0.0} : Vec3{0.0, 1.0, 0.0};
    return v_norm(alt - normal * v_dot(alt, normal), {1.0, 0.0, 0.0});
}

inline double substep_rate(double rate_per_frame, int subs, double min_rate = 0.002) {
    double r = std::max(min_rate, std::min(1.0, rate_per_frame));
    if (subs <= 1 || r >= 0.9999) return r;
    return 1.0 - std::pow(1.0 - r, 1.0 / static_cast<double>(subs));
}

inline Vec3 spring_magic_twist_first(
    const Vec3& prev_dir, const Vec3& prev_side,
    const Vec3& target_dir, const Vec3& target_side,
    double xsp_sub
) {
    Mat3 rot_align = min_rotation_safe(prev_dir, target_dir, &prev_side);
    Vec3 aligned_side = v_norm(vm_mul(prev_side, rot_align), target_side);
    aligned_side = v_norm(aligned_side - target_dir * v_dot(aligned_side, target_dir), target_side);

    double xs = std::max(0.02, std::min(1.0, xsp_sub));
    if (xs >= 0.999) return target_side;

    double cos_a = std::max(-1.0, std::min(1.0, v_dot(aligned_side, target_side)));
    double sin_a = v_dot(v_cross(aligned_side, target_side), target_dir);
    double ang = std::atan2(sin_a, cos_a);
    if (std::abs(ang) < 1e-6) return aligned_side;
    Mat3 rot_tw = m_axis_angle(target_dir, ang * xs);
    return v_norm(vm_mul(aligned_side, rot_tw), aligned_side);
}

inline Mat3 apply_true_gravity_to_frame(const Mat3& frame, double gravity, double pin_env, int joint_idx, int joint_count) {
    if (std::abs(gravity) <= 1e-5 || pin_env <= 1e-5) return frame;
    const Vec3& t_dir = frame.r2;
    const Vec3& side_v = frame.r0;
    double catenary_w = 1.0;
    if (joint_count > 1) {
        double u = static_cast<double>(joint_idx) / static_cast<double>(joint_count - 1);
        catenary_w = 0.35 + 0.65 * std::pow(u, 0.85);
    }
    double g_eff = std::abs(gravity) * pin_env * catenary_w;
    Vec3 g_axis = (gravity >= 0.0) ? Vec3{0.0, 0.0, -1.0} : Vec3{0.0, 0.0, 1.0};
    double pull_mag = g_eff * 2.4 + (g_eff * g_eff) * 3.8;
    Vec3 raw_g = t_dir + g_axis * pull_mag;
    if (v_len(raw_g) < 1e-3) raw_g = raw_g + side_v * 0.12;
    Vec3 g_dir = v_norm(raw_g, g_axis);
    Mat3 rot_g = min_rotation_safe(t_dir, g_dir, &side_v);
    return m_orthonormalize_frame(vm_mul(side_v, rot_g), g_dir);
}

inline Mat3 apply_world_wind_to_frame(
    const Mat3& frame,
    double wind_strength, double wind_dir_deg, double wind_gust,
    double pin_env, int joint_idx, int joint_count,
    int chain_idx, double time_frame, bool loop_mode, double loop_span
) {
    double ws = std::max(0.0, wind_strength);
    if (ws <= 1e-5 || pin_env <= 1e-5) return frame;

    const Vec3& t_dir = frame.r2;
    const Vec3& side_v = frame.r0;
    double w_env = 1.0;
    if (joint_count > 1) {
        double u = static_cast<double>(joint_idx) / static_cast<double>(joint_count - 1);
        w_env = 0.25 + 0.75 * std::pow(u, 0.9);
    }
    double rad = wind_dir_deg * (PD_PI / 180.0);
    double wx = std::cos(rad), wy = std::sin(rad);
    Vec3 w_dir{wx, wy, 0.0};
    Vec3 w_lat{-wy, wx, 0.0};

    double gust = std::max(0.0, std::min(1.0, wind_gust));
    double joint_lag = static_cast<double>(joint_idx) * 0.55 + static_cast<double>(chain_idx) * 0.35;

    double omega1 = 0.0, omega2 = 0.0;
    if (loop_mode && loop_span > 1e-4) {
        int k_cycles = std::max(1, static_cast<int>(std::floor(loop_span / 24.0 + 0.5)));
        double base_phase = 2.0 * PD_PI * (time_frame / loop_span) * static_cast<double>(k_cycles);
        omega1 = base_phase;
        omega2 = base_phase * 2.0;
    } else {
        omega1 = time_frame * (2.0 * PD_PI / 26.0);
        omega2 = omega1 * 1.73;
    }

    double gust_wave = 1.0 + gust * (
        0.55 * std::sin(omega1 - joint_lag) +
        0.28 * std::sin(omega2 - joint_lag * 1.4 + 1.1)
    );
    double flutter = gust * 0.22 * std::sin(omega1 + joint_lag * 0.95 + static_cast<double>(chain_idx) * 0.7);
    double pull_mag = ws * pin_env * w_env * std::max(0.05, gust_wave) * 1.45;
    Vec3 wind_vec{
        w_dir.x * pull_mag + w_lat.x * (pull_mag * flutter),
        w_dir.y * pull_mag + w_lat.y * (pull_mag * flutter),
        0.10 * pull_mag * (0.5 + 0.5 * gust)
    };
    Vec3 raw_w = t_dir + wind_vec;
    if (v_len(raw_w) < 1e-3) raw_w = raw_w + side_v * 0.12;
    Vec3 out_dir = v_norm(raw_w, t_dir);
    Mat3 rot_w = min_rotation_safe(t_dir, out_dir, &side_v);
    return m_orthonormalize_frame(vm_mul(side_v, rot_w), out_dir);
}

inline Mat3 apply_rel_wind_to_frame(
    const Mat3& frame,
    const Vec3& rel_wind_vec, double wind_gust,
    double pin_env, int joint_idx, int joint_count,
    int chain_idx, double time_frame, bool loop_mode, double loop_span
) {
    double ws = v_len(rel_wind_vec);
    if (ws <= 1e-5 || pin_env <= 1e-5) return frame;

    const Vec3& t_dir = frame.r2;
    const Vec3& side_v = frame.r0;
    double w_env = 1.0;
    if (joint_count > 1) {
        double u = static_cast<double>(joint_idx) / static_cast<double>(joint_count - 1);
        w_env = 0.25 + 0.75 * std::pow(u, 0.9);
    }
    Vec3 w_dir = rel_wind_vec * (1.0 / ws);
    Vec3 w_lat = tangent_hint(w_dir, nullptr);

    double gust = std::max(0.18, std::min(1.0, wind_gust * 0.75 + 0.12));
    double joint_lag = static_cast<double>(joint_idx) * 0.52 + static_cast<double>(chain_idx) * 0.37;

    double omega1 = 0.0, omega2 = 0.0;
    if (loop_mode && loop_span > 1e-4) {
        int k_cycles = std::max(1, static_cast<int>(std::floor(loop_span / 20.0 + 0.5)));
        double base_phase = 2.0 * PD_PI * (time_frame / loop_span) * static_cast<double>(k_cycles);
        omega1 = base_phase;
        omega2 = base_phase * 2.0;
    } else {
        omega1 = time_frame * (2.0 * PD_PI / 20.0);
        omega2 = omega1 * 1.67;
    }

    double gust_wave = 1.0 + gust * (
        0.32 * std::sin(omega1 - joint_lag) +
        0.18 * std::sin(omega2 - joint_lag * 1.3 + 0.8)
    );
    double flutter = gust * 0.20 * std::sin(omega1 + joint_lag * 0.9 + static_cast<double>(chain_idx) * 0.65);
    double pull_mag = ws * pin_env * w_env * std::max(0.08, gust_wave) * 1.35;
    Vec3 wind_vec = w_dir * pull_mag + w_lat * (pull_mag * flutter);
    Vec3 raw_w = t_dir + wind_vec;
    if (v_len(raw_w) < 1e-3) raw_w = raw_w + side_v * 0.12;
    Vec3 out_dir = v_norm(raw_w, t_dir);
    Mat3 rot_w = min_rotation_safe(t_dir, out_dir, &side_v);
    return m_orthonormalize_frame(vm_mul(side_v, rot_w), out_dir);
}

inline double apply_stiffness_profile(double sp_base, int profile, int k_sim, int n_sim) {
    if (profile == 0 || n_sim <= 1) return sp_base;
    double u = static_cast<double>(k_sim - 1) / static_cast<double>(n_sim - 1);
    double sp_stiff = std::min(0.98, sp_base + (1.0 - sp_base) * 0.55);
    double sp_soft = std::max(0.02, sp_base * 0.65);
    if (profile == 1) { // root_stiff
        return sp_stiff + (sp_soft - sp_stiff) * u;
    }
    if (profile == 2) { // tip_stiff
        return sp_soft + (sp_stiff - sp_soft) * u;
    }
    return sp_base;
}

struct TriHit { Vec3 hp; double u = 1.0, v = 0.0, w = 0.0; int feat = 1; };
inline TriHit closest_point_on_tri(const Vec3& p, const Vec3& a, const Vec3& b, const Vec3& c) {
    Vec3 ab = b - a, ac = c - a, ap = p - a;
    double d1 = v_dot(ab, ap), d2 = v_dot(ac, ap);
    if (d1 <= 0.0 && d2 <= 0.0) return {a, 1.0, 0.0, 0.0, 1};
    Vec3 bp = p - b;
    double d3 = v_dot(ab, bp), d4 = v_dot(ac, bp);
    if (d3 >= 0.0 && d4 <= d3) return {b, 0.0, 1.0, 0.0, 2};
    double vc = d1 * d4 - d3 * d2;
    if (vc <= 0.0 && d1 >= 0.0 && d3 <= 0.0) {
        double denom = d1 - d3;
        double v = (denom > 1e-12 || denom < -1e-12) ? (d1 / denom) : 0.0;
        return {a + ab * v, 1.0 - v, v, 0.0, 3};
    }
    Vec3 cp = p - c;
    double d5 = v_dot(ab, cp), d6 = v_dot(ac, cp);
    if (d6 >= 0.0 && d5 <= d6) return {c, 0.0, 0.0, 1.0, 4};
    double vb = d5 * d2 - d1 * d6;
    if (vb <= 0.0 && d2 >= 0.0 && d6 <= 0.0) {
        double denom = d2 - d6;
        double w = (denom > 1e-12 || denom < -1e-12) ? (d2 / denom) : 0.0;
        return {a + ac * w, 1.0 - w, 0.0, w, 5};
    }
    double va = d3 * d6 - d5 * d4, d43 = d4 - d3, d56 = d5 - d6;
    if (va <= 0.0 && d43 >= 0.0 && d56 >= 0.0) {
        double denom = d43 + d56;
        double w = (denom > 1e-12 || denom < -1e-12) ? (d43 / denom) : 0.0;
        return {b + (c - b) * w, 0.0, 1.0 - w, w, 6};
    }
    double denom = va + vb + vc;
    if (denom > -1e-12 && denom < 1e-12) return {a, 1.0, 0.0, 0.0, 1};
    double inv = 1.0 / denom, v = vb * inv, w = vc * inv;
    return {a + ab * v + ac * w, 1.0 - v - w, v, w, 7};
}

inline void sdf_tapered_capsule_ext(const Vec3& p, const Vec3& p0, const Vec3& p1, double r0, double r1, double& out_sd, Vec3& out_n) {
    r0 = std::max(1e-4, r0);
    r1 = std::max(1e-4, r1);
    Vec3 ba = p1 - p0;
    double l2 = v_len2(ba);
    if (l2 < PD_EPS) {
        Vec3 d = p - p0;
        double dist = v_len(d);
        out_n = (dist > PD_EPS) ? d * (1.0 / dist) : Vec3{0.0, 0.0, 1.0};
        out_sd = dist - std::max(r0, r1);
        return;
    }
    double L = std::sqrt(l2), inv_l = 1.0 / L;
    Vec3 u = ba * inv_l;
    double dr = r0 - r1;
    if (std::abs(dr) >= L - 1e-6) {
        const Vec3& c = (r0 >= r1) ? p0 : p1;
        double r = (r0 >= r1) ? r0 : r1;
        Vec3 d = p - c;
        double dist = v_len(d);
        out_n = (dist > PD_EPS) ? d * (1.0 / dist) : Vec3{0.0, 0.0, 1.0};
        out_sd = dist - r;
        return;
    }
    Vec3 pa = p - p0;
    double h = v_dot(pa, u);
    Vec3 rad_v = pa - u * h;
    double rho = v_len(rad_v);
    double s = std::sqrt(std::max(0.0, l2 - dr * dr));
    double cos_a = s * inv_l, sin_a = dr * inv_l;
    double k = cos_a * h - sin_a * rho;
    if (k <= 0.0) {
        double dist = v_len(pa);
        out_n = (dist > PD_EPS) ? pa * (1.0 / dist) : (u * -1.0);
        out_sd = dist - r0;
        return;
    }
    if (k >= s) {
        Vec3 pb = p - p1;
        double dist = v_len(pb);
        out_n = (dist > PD_EPS) ? pb * (1.0 / dist) : u;
        out_sd = dist - r1;
        return;
    }
    Vec3 r_dir = (rho > PD_EPS) ? rad_v * (1.0 / rho) : tangent_hint(u);
    out_n = v_norm(r_dir * cos_a + u * sin_a, r_dir);
    out_sd = rho * cos_a + h * sin_a - r0;
}

inline void closest_ellipse_2d(double e0, double e1, double y0, double y1, double& x0, double& x1) {
    if (y1 > 1e-12) {
        if (y0 > 1e-12) {
            double z0 = y0 / e0, z1 = y1 / e1;
            double g = z0 * z0 + z1 * z1 - 1.0;
            if (std::abs(g) <= 1e-12) { x0 = y0; x1 = y1; return; }
            double r0 = (e0 / e1) * (e0 / e1);
            double t_min = -1.0 + z1;
            double t_max = (g < 0.0) ? 0.0 : (std::hypot(r0 * z0, z1) - 1.0);
            double sbar = 0.5 * (t_min + t_max);
            for (int it = 0; it < 18; ++it) {
                double q0 = (r0 * z0) / (sbar + r0), q1 = z1 / (sbar + 1.0);
                double fval = q0 * q0 + q1 * q1 - 1.0;
                if (std::abs(fval) <= 1e-12) break;
                if (fval > 0.0) t_min = sbar; else t_max = sbar;
                sbar = 0.5 * (t_min + t_max);
            }
            x0 = (r0 * y0) / (sbar + r0);
            x1 = y1 / (sbar + 1.0);
            return;
        }
        x0 = 0.0;
        x1 = e1;
        return;
    }
    double num = e0 * y0, den = e0 * e0 - e1 * e1;
    if (den > 1e-12 && num < den) {
        double xde0 = num / den;
        x0 = e0 * xde0;
        x1 = e1 * std::sqrt(std::max(0.0, 1.0 - xde0 * xde0));
        return;
    }
    x0 = e0;
    x1 = 0.0;
}

inline void closest_ellipsoid_3d(double e0, double e1, double e2, double y0, double y1, double y2, double& x0, double& x1, double& x2) {
    if (y2 > 1e-12) {
        if (y1 > 1e-12) {
            if (y0 > 1e-12) {
                double z0 = y0 / e0, z1 = y1 / e1, z2 = y2 / e2;
                double g = z0 * z0 + z1 * z1 + z2 * z2 - 1.0;
                if (std::abs(g) <= 1e-12) { x0 = y0; x1 = y1; x2 = y2; return; }
                double r0 = (e0 / e2) * (e0 / e2), r1 = (e1 / e2) * (e1 / e2);
                double t_min = -1.0 + z2;
                double t_max = (g < 0.0) ? 0.0 : (std::sqrt((r0 * z0) * (r0 * z0) + (r1 * z1) * (r1 * z1) + z2 * z2) - 1.0);
                double sbar = 0.5 * (t_min + t_max);
                for (int it = 0; it < 22; ++it) {
                    double q0 = (r0 * z0) / (sbar + r0), q1 = (r1 * z1) / (sbar + r1), q2 = z2 / (sbar + 1.0);
                    double fval = q0 * q0 + q1 * q1 + q2 * q2 - 1.0;
                    if (std::abs(fval) <= 1e-12) break;
                    if (fval > 0.0) t_min = sbar; else t_max = sbar;
                    sbar = 0.5 * (t_min + t_max);
                }
                x0 = (r0 * y0) / (sbar + r0);
                x1 = (r1 * y1) / (sbar + r1);
                x2 = y2 / (sbar + 1.0);
                return;
            }
            closest_ellipse_2d(e1, e2, y1, y2, x1, x2);
            x0 = 0.0;
            return;
        }
        if (y0 > 1e-12) {
            closest_ellipse_2d(e0, e2, y0, y2, x0, x2);
            x1 = 0.0;
            return;
        }
        x0 = 0.0; x1 = 0.0; x2 = e2;
        return;
    }
    double den0 = e0 * e0 - e2 * e2, den1 = e1 * e1 - e2 * e2;
    if (den0 > 1e-12 && den1 > 1e-12) {
        double xde0 = (e0 * y0) / den0, xde1 = (e1 * y1) / den1;
        double discr = 1.0 - xde0 * xde0 - xde1 * xde1;
        if (discr > 0.0) { x0 = e0 * xde0; x1 = e1 * xde1; x2 = e2 * std::sqrt(discr); return; }
    } else if (den0 > 1e-12 && y1 <= 1e-12) {
        double xde0 = (e0 * y0) / den0;
        if (xde0 < 1.0) { x0 = e0 * xde0; x1 = 0.0; x2 = e2 * std::sqrt(std::max(0.0, 1.0 - xde0 * xde0)); return; }
    }
    closest_ellipse_2d(e0, e1, y0, y1, x0, x1);
    x2 = 0.0;
}

inline void sdf_ellipsoid_ext(const Vec3& p, const Vec3& center, const Mat3& axes, const Vec3& radii, double& out_sd, Vec3& out_n) {
    Vec3 d = p - center;
    double lx = v_dot(d, axes.r0), ly = v_dot(d, axes.r1), lz = v_dot(d, axes.r2);
    double ra = std::max(1e-4, radii.x), rb = std::max(1e-4, radii.y), rc = std::max(1e-4, radii.z);
    struct AxisSort { double r, y, s; int idx; };
    AxisSort it[3] = {
        {ra, std::abs(lx), (lx >= 0.0) ? 1.0 : -1.0, 0},
        {rb, std::abs(ly), (ly >= 0.0) ? 1.0 : -1.0, 1},
        {rc, std::abs(lz), (lz >= 0.0) ? 1.0 : -1.0, 2}
    };
    std::stable_sort(it, it + 3, [](const AxisSort& a, const AxisSort& b) { return a.r > b.r; });
    double c0 = 0.0, c1 = 0.0, c2 = 0.0;
    closest_ellipsoid_3d(it[0].r, it[1].r, it[2].r, it[0].y, it[1].y, it[2].y, c0, c1, c2);
    double cl[3]{0.0, 0.0, 0.0};
    cl[it[0].idx] = c0 * it[0].s;
    cl[it[1].idx] = c1 * it[1].s;
    cl[it[2].idx] = c2 * it[2].s;
    double dx = lx - cl[0], dy = ly - cl[1], dz = lz - cl[2];
    double dist = std::sqrt(dx * dx + dy * dy + dz * dz);
    double g0 = (lx / ra) * (lx / ra) + (ly / rb) * (ly / rb) + (lz / rc) * (lz / rc);
    out_sd = (g0 >= 1.0) ? dist : -dist;
    Vec3 grad_l{cl[0] / (ra * ra), cl[1] / (rb * rb), cl[2] / (rc * rc)};
    Vec3 nl = v_norm(grad_l, {0.0, 0.0, 1.0});
    out_n = v_norm(axes.r0 * nl.x + axes.r1 * nl.y + axes.r2 * nl.z, {0.0, 0.0, 1.0});
}

struct BVHNode { AABB bounds; int left = -1, right = -1, count = 0; };

struct TriMeshData {
    std::vector<Vec3> verts, verts_next, normals, normals_next;
    std::vector<int> faces, tri_indices;
    std::vector<uint8_t> open_flags;
    std::vector<AABB> tri_aabbs;
    std::vector<BVHNode> nodes;
    double interp_t = 0.0;
    bool has_next = false, has_norm_next = false;

    void refit_bvh_recursive(int ni) {
        BVHNode& nd = nodes[ni];
        if (nd.count > 0) {
            AABB bb;
            for (int k = 0; k < nd.count; ++k) {
                int ti = tri_indices[nd.left + k];
                int i0 = faces[ti * 3], i1 = faces[ti * 3 + 1], i2 = faces[ti * 3 + 2];
                AABB tbb;
                const Vec3& a = verts[i0];
                const Vec3& b = verts[i1];
                const Vec3& c = verts[i2];
                tbb.expand(a.x, a.y, a.z);
                tbb.expand(b.x, b.y, b.z);
                tbb.expand(c.x, c.y, c.z);
                if (has_next) {
                    const Vec3& a2 = verts_next[i0];
                    const Vec3& b2 = verts_next[i1];
                    const Vec3& c2 = verts_next[i2];
                    tbb.expand(a2.x, a2.y, a2.z);
                    tbb.expand(b2.x, b2.y, b2.z);
                    tbb.expand(c2.x, c2.y, c2.z);
                }
                tri_aabbs[ti] = tbb;
                bb.expand(tbb);
            }
            nd.bounds = bb;
            return;
        }
        AABB bb;
        if (nd.left >= 0) {
            refit_bvh_recursive(nd.left);
            bb.expand(nodes[nd.left].bounds);
        }
        if (nd.right >= 0) {
            refit_bvh_recursive(nd.right);
            bb.expand(nodes[nd.right].bounds);
        }
        nd.bounds = bb;
    }

    void refit_bvh() {
        if (!nodes.empty()) refit_bvh_recursive(0);
    }

    void build_bvh() {
        int n_faces = static_cast<int>(faces.size() / 3);
        tri_aabbs.resize(n_faces);
        tri_indices.resize(n_faces);
        std::vector<Vec3> centroids(n_faces);
        for (int ti = 0; ti < n_faces; ++ti) {
            tri_indices[ti] = ti;
            int i0 = faces[ti * 3], i1 = faces[ti * 3 + 1], i2 = faces[ti * 3 + 2];
            AABB bb;
            const Vec3& a = verts[i0];
            const Vec3& b = verts[i1];
            const Vec3& c = verts[i2];
            bb.expand(a.x, a.y, a.z);
            bb.expand(b.x, b.y, b.z);
            bb.expand(c.x, c.y, c.z);
            if (has_next) {
                const Vec3& a2 = verts_next[i0];
                const Vec3& b2 = verts_next[i1];
                const Vec3& c2 = verts_next[i2];
                bb.expand(a2.x, a2.y, a2.z);
                bb.expand(b2.x, b2.y, b2.z);
                bb.expand(c2.x, c2.y, c2.z);
            }
            tri_aabbs[ti] = bb;
            centroids[ti] = {(bb.minx + bb.maxx) * 0.5, (bb.miny + bb.maxy) * 0.5, (bb.minz + bb.maxz) * 0.5};
        }
        nodes.clear();
        if (n_faces == 0) return;
        nodes.reserve(n_faces * 2);
        build_recursive(0, n_faces, centroids, 0);
    }

    int build_recursive(int start, int end, const std::vector<Vec3>& centroids, int depth) {
        int node_idx = static_cast<int>(nodes.size());
        nodes.emplace_back();
        AABB bb, cbb;
        for (int i = start; i < end; ++i) {
            int ti = tri_indices[i];
            bb.expand(tri_aabbs[ti]);
            const Vec3& ct = centroids[ti];
            cbb.expand(ct.x, ct.y, ct.z);
        }
        nodes[node_idx].bounds = bb;
        int cnt = end - start;
        if (cnt <= 4 || depth >= PD_BVH_MAX_DEPTH) {
            nodes[node_idx].left = start;
            nodes[node_idx].right = -1;
            nodes[node_idx].count = cnt;
            return node_idx;
        }
        double ex = cbb.maxx - cbb.minx, ey = cbb.maxy - cbb.miny, ez = cbb.maxz - cbb.minz;
        int axis = (ey > ex && ey >= ez) ? 1 : ((ez > ex && ez > ey) ? 2 : 0);
        double max_ext = (axis == 0) ? ex : ((axis == 1) ? ey : ez);
        if (max_ext < 1e-9) {
            nodes[node_idx].left = start;
            nodes[node_idx].right = -1;
            nodes[node_idx].count = cnt;
            return node_idx;
        }
        int mid = start + cnt / 2;
        std::nth_element(tri_indices.begin() + start, tri_indices.begin() + mid, tri_indices.begin() + end,
            [&](int a, int b) {
                return (axis == 0) ? (centroids[a].x < centroids[b].x)
                                   : ((axis == 1) ? (centroids[a].y < centroids[b].y)
                                                  : (centroids[a].z < centroids[b].z));
            });
        int lc = build_recursive(start, mid, centroids, depth + 1);
        int rc = build_recursive(mid, end, centroids, depth + 1);
        nodes[node_idx].left = lc;
        nodes[node_idx].right = rc;
        nodes[node_idx].count = 0;
        return node_idx;
    }

    bool query_closest(const Vec3& p, double search_pad, Vec3& out_hp, Vec3& out_hn, double& out_dist, bool& out_open, bool unbounded_search = false) const {
        if (nodes.empty()) return false;
        double best_d2 = unbounded_search ? 1e30 : (search_pad * search_pad * 1.44);
        bool found = false;
        Vec3 best_hp, best_hn{0.0, 0.0, 1.0};
        bool best_open = false;
        bool use_interp = (has_next && interp_t > 1e-4);
        bool use_norm_interp = (use_interp && has_norm_next);
        double t = interp_t, omt = 1.0 - t;
        int stack[64], sp = 0;
        if (nodes[0].bounds.dist2_point(p) < best_d2) stack[sp++] = 0;
        while (sp > 0) {
            int ni = stack[--sp];
            const BVHNode& nd = nodes[ni];
            if (nd.bounds.dist2_point(p) >= best_d2) continue;
            if (nd.count > 0) {
                for (int k = 0; k < nd.count; ++k) {
                    int ti = tri_indices[nd.left + k];
                    if (tri_aabbs[ti].dist2_point(p) >= best_d2) continue;
                    int i0 = faces[ti * 3], i1 = faces[ti * 3 + 1], i2 = faces[ti * 3 + 2];
                    Vec3 a = use_interp ? (verts[i0] * omt + verts_next[i0] * t) : verts[i0];
                    Vec3 b = use_interp ? (verts[i1] * omt + verts_next[i1] * t) : verts[i1];
                    Vec3 c = use_interp ? (verts[i2] * omt + verts_next[i2] * t) : verts[i2];
                    TriHit th = closest_point_on_tri(p, a, b, c);
                    double d2 = v_len2(p - th.hp);
                    if (d2 < best_d2) {
                        best_d2 = d2;
                        best_hp = th.hp;
                        found = true;
                        Vec3 hn_raw = use_norm_interp
                            ? ((normals[i0] * omt + normals_next[i0] * t) * th.u +
                               (normals[i1] * omt + normals_next[i1] * t) * th.v +
                               (normals[i2] * omt + normals_next[i2] * t) * th.w)
                            : (normals[i0] * th.u + normals[i1] * th.v + normals[i2] * th.w);
                        best_hn = v_norm(hn_raw, {0.0, 0.0, 1.0});
                        uint8_t fl = open_flags[ti];
                        if (fl) {
                            if (th.feat == 3) best_open = (fl & 1) != 0;
                            else if (th.feat == 5) best_open = (fl & 2) != 0;
                            else if (th.feat == 6) best_open = (fl & 4) != 0;
                            else if (th.feat == 1) best_open = (fl & 8) != 0;
                            else if (th.feat == 2) best_open = (fl & 16) != 0;
                            else if (th.feat == 4) best_open = (fl & 32) != 0;
                            else best_open = false;
                        } else {
                            best_open = false;
                        }
                    }
                }
            } else {
                int lc = nd.left, rc = nd.right;
                double dl = nodes[lc].bounds.dist2_point(p), dr = nodes[rc].bounds.dist2_point(p);
                if (dl < dr) {
                    if (dr < best_d2 && sp < 64) stack[sp++] = rc;
                    if (dl < best_d2 && sp < 64) stack[sp++] = lc;
                } else {
                    if (dl < best_d2 && sp < 64) stack[sp++] = lc;
                    if (dr < best_d2 && sp < 64) stack[sp++] = rc;
                }
            }
        }
        if (!found) return false;
        out_hp = best_hp;
        out_hn = best_hn;
        out_dist = std::sqrt(best_d2);
        out_open = best_open;
        return true;
    }
};

enum ColliderType : int {
    COL_SPHERE = 0,
    COL_CAPSULE = 1,
    COL_OBB = 2,
    COL_MESH_TRI = 3,
    COL_TAPERED_CAPSULE = 4,
    COL_ELLIPSOID = 5,
    COL_OPEN_SLEEVE = 6,
    COL_PLANE = 7,
    COL_ARC_SHELL = 8
};

struct Collider {
    int col_id = 0;
    ColliderType type = COL_SPHERE;
    double margin_offset = 0.0;
    bool margin_override = false;
    double margin_value = 0.5;
    bool inverted = false;
    bool repel_enabled = false;
    double repel_strength = 0.0;
    bool is_submesh = false;
    bool is_open_sheet = false;
    bool is_cloth_layer = false;
    bool bounded = true;
    Vec3 u_axis{1.0, 0.0, 0.0}, v_axis{0.0, 1.0, 0.0};
    double half_angle_rad = 1.7453292519943295;
    double max_radius = 6.0;
    AABB bb;

    Vec3 center;
    Vec3 p0, p1;
    double radius = 1.0, r0 = 1.0, r1 = 1.0;
    Mat3 axes;
    Vec3 ux, uy, uz, half_extents, radii;
    TriMeshData mesh;

    inline double base_margin(double global_margin) const {
        return margin_override ? margin_value : (global_margin + margin_offset);
    }
    inline bool unbounded_aabb() const {
        return inverted || type == COL_OPEN_SLEEVE || type == COL_ARC_SHELL || type == COL_PLANE;
    }
};

inline uint64_t pack_key(int col_id, int sample_id) {
    return (static_cast<uint64_t>(static_cast<uint32_t>(col_id)) << 32) |
           static_cast<uint64_t>(static_cast<uint32_t>(sample_id));
}

inline uint64_t pack_self_pair_key(int ca, int ja, int cb, int jb) {
    return (static_cast<uint64_t>(static_cast<uint16_t>(ca)) << 48) |
           (static_cast<uint64_t>(static_cast<uint16_t>(ja)) << 32) |
           (static_cast<uint64_t>(static_cast<uint16_t>(cb)) << 16) |
           static_cast<uint64_t>(static_cast<uint16_t>(jb));
}

inline void collider_repel_zone(const Collider& col, double margin, double& out_str, double& out_zone) {
    double rep_str = std::max(0.0, std::min(2.0, col.repel_strength));
    if (!col.repel_enabled || rep_str <= 1e-5) { out_str = 0.0; out_zone = 0.0; return; }
    double base_scale = 0.02;
    if (col.type == COL_SPHERE || col.type == COL_CAPSULE) base_scale = std::max(0.02, col.radius * 0.30);
    else if (col.type == COL_TAPERED_CAPSULE || col.type == COL_OPEN_SLEEVE || col.type == COL_ARC_SHELL) base_scale = std::max(0.02, std::max(col.r0, col.r1) * 0.30);
    else if (col.type == COL_ELLIPSOID) base_scale = std::max(0.02, std::min({col.radii.x, col.radii.y, col.radii.z}) * 0.32);
    else if (col.type == COL_OBB) base_scale = std::max(0.02, std::min({col.half_extents.x, col.half_extents.y, col.half_extents.z}) * 0.35);
    else base_scale = std::max(0.02, col.max_radius * 0.20);
    out_str = rep_str;
    out_zone = std::max(0.02, std::max(0.0, margin) * 0.35 + base_scale * (0.25 + 0.45 * rep_str));
}

inline bool eval_analytic_sdf(const Vec3& p, const Collider& col, double pad, double& out_sd, Vec3& out_n) {
    bool inv = col.inverted;
    if (col.type == COL_SPHERE) {
        Vec3 d = p - col.center;
        double dist = v_len(d);
        Vec3 n = (dist > PD_EPS) ? d * (1.0 / dist) : Vec3{0.0, 0.0, 1.0};
        double sd = dist - col.radius;
        out_sd = inv ? -sd : sd;
        out_n = inv ? (n * -1.0) : n;
        return true;
    }
    if (col.type == COL_CAPSULE) {
        Vec3 ab = col.p1 - col.p0;
        double l2 = v_len2(ab);
        Vec3 q = col.p0;
        if (l2 >= PD_EPS) {
            double t = std::max(0.0, std::min(1.0, v_dot(p - col.p0, ab) / l2));
            q = col.p0 + ab * t;
        }
        Vec3 d = p - q;
        double dist = v_len(d);
        Vec3 n = (dist > PD_EPS) ? d * (1.0 / dist) : Vec3{0.0, 0.0, 1.0};
        double sd = dist - col.radius;
        out_sd = inv ? -sd : sd;
        out_n = inv ? (n * -1.0) : n;
        return true;
    }
    if (col.type == COL_TAPERED_CAPSULE) {
        double sd = 0.0;
        Vec3 n;
        sdf_tapered_capsule_ext(p, col.p0, col.p1, col.r0, col.r1, sd, n);
        out_sd = inv ? -sd : sd;
        out_n = inv ? (n * -1.0) : n;
        return true;
    }
    if (col.type == COL_ELLIPSOID) {
        double sd = 0.0;
        Vec3 n;
        sdf_ellipsoid_ext(p, col.center, col.axes, col.radii, sd, n);
        out_sd = inv ? -sd : sd;
        out_n = inv ? (n * -1.0) : n;
        return true;
    }
    if (col.type == COL_OBB) {
        Vec3 d = p - col.center;
        double lx = v_dot(d, col.ux), ly = v_dot(d, col.uy), lz = v_dot(d, col.uz);
        double hx = col.half_extents.x, hy = col.half_extents.y, hz = col.half_extents.z;
        double cx_c = std::max(-hx, std::min(hx, lx));
        double cy_c = std::max(-hy, std::min(hy, ly));
        double cz_c = std::max(-hz, std::min(hz, lz));
        double dx = lx - cx_c, dy = ly - cy_c, dz = lz - cz_c;
        double out_dist = std::sqrt(dx * dx + dy * dy + dz * dz);
        Vec3 n_w;
        double sd = 0.0;
        if (out_dist > 1e-6) {
            n_w = v_norm(col.ux * (dx / out_dist) + col.uy * (dy / out_dist) + col.uz * (dz / out_dist), {0.0, 0.0, 1.0});
            sd = out_dist;
        } else {
            double px_d = hx - std::abs(lx), py_d = hy - std::abs(ly), pz_d = hz - std::abs(lz);
            if (px_d <= py_d && px_d <= pz_d) { n_w = col.ux * ((lx >= 0.0) ? 1.0 : -1.0); sd = -px_d; }
            else if (py_d <= px_d && py_d <= pz_d) { n_w = col.uy * ((ly >= 0.0) ? 1.0 : -1.0); sd = -py_d; }
            else { n_w = col.uz * ((lz >= 0.0) ? 1.0 : -1.0); sd = -pz_d; }
        }
        out_sd = inv ? -sd : sd;
        out_n = inv ? (n_w * -1.0) : n_w;
        return true;
    }
    if (col.type == COL_OPEN_SLEEVE) {
        Vec3 ba = col.p1 - col.p0;
        double l2 = v_len2(ba);
        if (l2 < PD_EPS) return false;
        double L = std::sqrt(l2), inv_l = 1.0 / L;
        Vec3 u = ba * inv_l;
        Vec3 pa = p - col.p0;
        double h = v_dot(pa, u);
        if (h < 0.0 || h > L) return false;
        double r_u = col.r0 + (col.r1 - col.r0) * (h * inv_l);
        Vec3 rad_v = pa - u * h;
        double rho = v_len(rad_v);
        Vec3 r_dir = (rho > PD_EPS) ? rad_v * (1.0 / rho) : tangent_hint(u);
        double dr = col.r0 - col.r1;
        double hyp = std::sqrt(l2 + dr * dr);
        double cos_a = L / hyp, sin_a = dr / hyp;
        Vec3 n_out = v_norm(r_dir * cos_a + u * sin_a, r_dir);
        double sd_out = (rho - r_u) * cos_a;
        out_sd = inv ? -sd_out : sd_out;
        out_n = inv ? (n_out * -1.0) : n_out;
        return true;
    }
    if (col.type == COL_ARC_SHELL) {
        Vec3 ba = col.p1 - col.p0;
        double l2 = v_dot(ba, ba);
        if (l2 < PD_EPS) return false;
        double L = std::sqrt(l2), inv_l = 1.0 / L;
        Vec3 u = ba * inv_l;
        Vec3 pa = p - col.p0;
        double h = v_dot(pa, u);
        if (h < 0.0 || h > L) return false;
        Vec3 rv = pa - u * h;
        double rho = v_len(rv);
        double half_ang = std::max(0.05, std::min(PD_PI, col.half_angle_rad));
        Vec3 r_dir;
        if (rho > PD_EPS) {
            double ang = std::atan2(v_dot(rv, col.v_axis), v_dot(rv, col.u_axis));
            if (std::fabs(ang) > half_ang) return false;
            r_dir = rv * (1.0 / rho);
        } else {
            r_dir = col.u_axis;
        }
        double r0 = std::max(1e-4, col.r0), r1 = std::max(1e-4, col.r1);
        double r_u = r0 + (r1 - r0) * (h * inv_l);
        double dr = r0 - r1;
        double hyp = std::sqrt(l2 + dr * dr);
        double cos_a = L / hyp, sin_a = dr / hyp;
        Vec3 n_out = v_norm(r_dir * cos_a + u * sin_a, r_dir);
        double sd_out = (rho - r_u) * cos_a;
        out_sd = col.inverted ? -sd_out : sd_out;
        out_n = col.inverted ? (n_out * -1.0) : n_out;
        return true;
    }
    if (col.type == COL_PLANE) {
        Vec3 n_eff = inv ? (col.axes.r2 * -1.0) : col.axes.r2;
        Vec3 d = p - col.center;
        double sd = v_dot(d, n_eff);
        if (col.bounded) {
            double lx = v_dot(d, col.axes.r0), ly = v_dot(d, col.axes.r1);
            double b_pad = std::max(0.0, pad);
            if (std::abs(lx) > col.half_extents.x + b_pad || std::abs(ly) > col.half_extents.y + b_pad) return false;
            double back_lim = std::max({col.half_extents.x, col.half_extents.y, 20.0}) * 1.5;
            if (sd < -back_lim) return false;
        }
        out_sd = sd;
        out_n = n_eff;
        return true;
    }
    return false;
}

struct ChainCollisionState {
    std::unordered_map<uint64_t, double> side_memory;
    std::unordered_map<uint64_t, double> rest_clearances;
    void clear() {
        side_memory.clear();
        rest_clearances.clear();
    }

    double resolve_effective_margin(const Collider& col, int sample_id, double base_margin, bool fit_rest_pose, double min_hard_gap) const {
        double m = base_margin;
        if (!fit_rest_pose || sample_id < 0 || rest_clearances.empty()) return m;
        auto it = rest_clearances.find(pack_key(col.col_id, sample_id));
        if (it == rest_clearances.end() || it->second >= m) return m;
        double d0 = it->second;
        bool is_weft = ((sample_id & 0x20000000) != 0);
        if (col.is_cloth_layer && m > 0.0) {
            if (d0 <= 0.0) return m;
            return std::min(m, d0);
        }
        if (m <= 0.0 || ((col.is_submesh || is_weft) && d0 <= 0.0) || d0 > min_hard_gap) return d0;
        return std::min(m, min_hard_gap);
    }
    void relax_rest_clearance(const Collider& col, int sample_id, double signed_d, double m_base) {
        if (sample_id < 0 || rest_clearances.empty()) return;
        uint64_t key = pack_key(col.col_id, sample_id);
        auto it = rest_clearances.find(key);
        if (it != rest_clearances.end() && signed_d > it->second + 1e-4) {
            if (col.is_cloth_layer) {
                double target = std::min(signed_d, m_base);
                double next_d = it->second + (target - it->second) * 0.22;
                if (next_d >= m_base - 1e-4) rest_clearances.erase(it);
                else it->second = next_d;
            } else {
                if (signed_d >= m_base) rest_clearances.erase(it);
                else it->second = signed_d;
            }
        }
    }
    double resolve_open_sheet_side(const Collider& col, const Vec3& hp, const Vec3& hn, double raw_signed, int sample_id, bool has_com, double com_x, double com_y, double margin) {
        uint64_t key = 0;
        if (sample_id >= 0) {
            key = pack_key(col.col_id, sample_id);
            auto it = side_memory.find(key);
            if (it != side_memory.end()) return it->second;
        }
        double side_sign = (raw_signed >= 0.0) ? 1.0 : -1.0;
        if (col.is_cloth_layer && !col.inverted) {
            // 里层布面碰撞体在首帧已完成朝向外层表皮定向，直接锁定外侧 (+1)，防止初始轻微顶透反锁到里侧
            side_sign = 1.0;
        } else if (col.inverted) {
            if (has_com) {
                double ox = hp.x - com_x, oy = hp.y - com_y, olen = std::hypot(ox, oy);
                if (olen > 1e-3) {
                    double dot_out = hn.x * (ox / olen) + hn.y * (oy / olen);
                    if (std::abs(dot_out) > 0.18) side_sign = (dot_out <= 0.0) ? 1.0 : -1.0;
                }
            }
        } else if (has_com && std::abs(raw_signed) < std::max(std::abs(margin) * 1.5, 1.5)) {
            double ox = hp.x - com_x, oy = hp.y - com_y, olen = std::hypot(ox, oy);
            if (olen > 1e-3) {
                double dot_out = hn.x * (ox / olen) + hn.y * (oy / olen);
                if (std::abs(dot_out) > 0.18) side_sign = (dot_out >= 0.0) ? 1.0 : -1.0;
                else if (std::abs(hn.z) > 0.65) side_sign = (hn.z >= 0.0) ? 1.0 : -1.0;
            }
        }
        if (sample_id >= 0) side_memory[key] = side_sign;
        return side_sign;
    }
};

struct CollisionScene {
    std::vector<Collider> colliders;
    ChainCollisionState default_state;
    std::vector<ChainCollisionState> chain_states;
    std::unordered_map<uint64_t, double> self_rest_dists;

    void ensure_chain_states(int n_chains) {
        if (static_cast<int>(chain_states.size()) < n_chains) {
            chain_states.resize(n_chains);
        }
    }

    struct PointResult { Vec3 p, hit_normal, repel_vec; bool has_hit_normal = false, soft_hit = false, hit_non_cloth = false, hit_cloth = false; double max_pen = 0.0; };

    PointResult resolve_point_soft(
        const Vec3& point, bool floor_enabled, double floor_z, double margin, double softness, double ref_scale,
        int sample_id, bool fit_rest_pose, bool has_com, double com_x, double com_y, bool allow_relax_rest,
        ChainCollisionState& state, const std::vector<int>* subset_indices = nullptr
    ) const {
        PointResult res;
        Vec3 p = point;
        double m_base = margin, m_floor = std::max(0.0, m_base);
        double soft_val = std::max(0.0, std::min(1.0, softness));

        if (floor_enabled) {
            double min_z = floor_z + m_floor;
            double fl_soft = (soft_val > 1e-4) ? (soft_val * std::min(std::max(m_floor * 0.65, 0.01), ref_scale * 0.16)) : 0.0;
            double dz_fl = p.z - min_z;
            if (dz_fl < -1e-9) {
                double pen = -dz_fl;
                p.z = min_z;
                res.hit_non_cloth = true;
                if (pen > res.max_pen) {
                    res.max_pen = pen;
                    res.hit_normal = {0.0, 0.0, 1.0};
                    res.has_hit_normal = true;
                }
            } else if (fl_soft > 1e-4 && dz_fl > 1e-6 && dz_fl < fl_soft) {
                double u = 1.0 - dz_fl / fl_soft;
                p.z += std::min((fl_soft - dz_fl) * 0.32, fl_soft * 0.22 * smoothstep01(u) * u);
                res.soft_hit = true;
                res.hit_non_cloth = true;
                if (!res.has_hit_normal) {
                    res.hit_normal = {0.0, 0.0, 1.0};
                    res.has_hit_normal = true;
                }
            }
        }

        size_t n_iter = subset_indices ? subset_indices->size() : colliders.size();
        for (size_t idx = 0; idx < n_iter; ++idx) {
            const Collider& col = colliders[subset_indices ? (*subset_indices)[idx] : idx];
            double col_m_base = col.base_margin(m_base);
            double min_hard = (col_m_base > 1e-5) ? std::min(col_m_base, std::max(0.005, ref_scale * 0.008)) : 0.0;
            double eff_m = state.resolve_effective_margin(col, sample_id, col_m_base, fit_rest_pose, min_hard);
            double rep_str = 0.0, rep_zone = 0.0;
            collider_repel_zone(col, eff_m, rep_str, rep_zone);
            double outer_lim = eff_m + ((rep_str > 1e-5) ? rep_zone : 0.0);

            double col_soft = col.is_cloth_layer ? std::max(soft_val, 0.72) : soft_val;
            double soft_span = 0.0, hard_d = eff_m, soft_outer = eff_m;
            if (col.is_cloth_layer && col_m_base >= 0.0) {
                hard_d = std::max(0.0, eff_m * 0.45);
                if (col_soft > 1e-4) {
                    if (eff_m < col_m_base - 1e-5) {
                        soft_outer = eff_m;
                        soft_span = std::max(0.0, soft_outer - hard_d);
                    } else {
                        double pad_out = std::min(std::max(eff_m * 1.5, 0.04), std::max(0.04, ref_scale * 0.04)) * col_soft;
                        soft_outer = eff_m + pad_out;
                        soft_span = std::max(0.0, soft_outer - hard_d);
                    }
                } else {
                    soft_outer = eff_m;
                }
            } else if (col_soft > 1e-4) {
                if (eff_m > 1e-5) {
                    soft_span = eff_m * col_soft * 0.52;
                } else {
                    soft_span = std::min(std::max({std::abs(eff_m) * 0.45, ref_scale * 0.04, 0.02}), ref_scale * 0.15) * col_soft;
                }
                hard_d = eff_m - soft_span;
                soft_outer = eff_m;
            }
            outer_lim = soft_outer + ((rep_str > 1e-5) ? rep_zone : 0.0);
            double inward_depth = std::max({0.0, -eff_m, -hard_d});
            bool has_rest_lock = (allow_relax_rest && fit_rest_pose && sample_id >= 0 &&
                                  state.rest_clearances.find(pack_key(col.col_id, sample_id)) != state.rest_clearances.end());
            if (!col.unbounded_aabb()) {
                double aabb_pad = std::max(0.0, outer_lim) + inward_depth +
                                  std::max({0.02, std::abs(eff_m) * 0.15, (col.type == COL_MESH_TRI) ? (ref_scale * 0.35) : 0.0});
                if (!col.bb.contains_padded(p, aabb_pad)) {
                    if (has_rest_lock && !col.bb.contains_padded(p, std::max(0.0, col_m_base) + inward_depth + std::max(0.02, std::abs(col_m_base) * 0.1))) {
                        state.rest_clearances.erase(pack_key(col.col_id, sample_id));
                    }
                    continue;
                }
            }

            if (col.type != COL_MESH_TRI) {
                double signed_d = 0.0;
                Vec3 n;
                if (!eval_analytic_sdf(p, col, std::max(0.0, outer_lim), signed_d, n)) continue;
                if (has_rest_lock) state.relax_rest_clearance(col, sample_id, signed_d, col_m_base);
                if (signed_d >= outer_lim) continue;
                if (signed_d < hard_d) {
                    double pen = hard_d - signed_d;
                    if (!col.inverted && (col.type == COL_SPHERE || col.type == COL_CAPSULE) && (col.radius + hard_d <= 0.0)) {
                        pen = 0.0;
                    }
                    if (col.is_cloth_layer) {
                        double max_step = std::max(ref_scale * 0.38, std::abs(col_m_base) * 3.0 + 0.25);
                        if (pen > max_step) pen = max_step;
                    }
                    if (pen > 1e-5) {
                        p = p + n * pen;
                        if (col.is_cloth_layer) res.hit_cloth = true;
                        else res.hit_non_cloth = true;
                    } else {
                        pen = 0.0;
                    }
                    if (pen > res.max_pen) {
                        res.max_pen = pen;
                        res.hit_normal = n;
                        res.has_hit_normal = true;
                    }
                    if (rep_str > 1e-5) {
                        double r_ref = std::max(0.05, (col.type == COL_SPHERE || col.type == COL_CAPSULE) ? col.radius : col.max_radius);
                        res.repel_vec = res.repel_vec + n * (rep_str * (1.0 + std::min(0.8, pen / r_ref)));
                    }
                } else if (signed_d < soft_outer && soft_span > 1e-5) {
                    double u = 1.0 - (signed_d - hard_d) / soft_span;
                    double k_lim = col.is_cloth_layer ? 0.36 : 0.48;
                    double k_cur = col.is_cloth_layer ? 0.26 : 0.38;
                    double push = std::min((soft_outer - signed_d) * k_lim, soft_span * k_cur * smoothstep01(u) * u);
                    if (push > 1e-5) {
                        p = p + n * push;
                        res.soft_hit = true;
                        if (col.is_cloth_layer) res.hit_cloth = true;
                        else res.hit_non_cloth = true;
                        if (!res.has_hit_normal) {
                            res.hit_normal = n;
                            res.has_hit_normal = true;
                        }
                    }
                }
                if (rep_str > 1e-5 && signed_d >= hard_d && (signed_d - eff_m) < rep_zone) {
                    double prox = std::max(0.0, 1.0 - std::max(0.0, signed_d - eff_m) / std::max(rep_zone, 1e-4));
                    res.repel_vec = res.repel_vec + n * (rep_str * prox * prox);
                }
            } else {
                double search_pad = std::max({std::abs(col_m_base), std::abs(outer_lim), inward_depth}) + std::max(0.02, ref_scale * 0.25);
                Vec3 hp, hn;
                double dist_hp = 0.0;
                bool on_open_edge = false;
                if (!col.mesh.query_closest(p, search_pad, hp, hn, dist_hp, on_open_edge, col.inverted)) {
                    if (has_rest_lock) state.rest_clearances.erase(pack_key(col.col_id, sample_id));
                    continue;
                }
                double raw_signed = v_dot(p - hp, hn);
                double side_sign = 1.0;
                if (col.is_open_sheet && (!col.is_submesh || col.is_cloth_layer)) {
                    side_sign = state.resolve_open_sheet_side(col, hp, hn, raw_signed, sample_id, has_com, com_x, com_y, std::max(std::abs(col_m_base), std::abs(m_base)));
                } else if (col.inverted) {
                    side_sign = -1.0;
                }
                Vec3 eff_n = (side_sign < 0.0) ? (hn * side_sign) : hn;
                double signed_d = raw_signed * side_sign;
                if (has_rest_lock) state.relax_rest_clearance(col, sample_id, signed_d, col_m_base);
                double back_limit = std::max({std::abs(eff_m) * 2.5 + inward_depth, ref_scale * 1.6, 0.05});
                if ((col.is_open_sheet || col.is_cloth_layer) && !col.inverted && signed_d < -back_limit && dist_hp > back_limit) continue;
                double edge_w = 1.0;
                if (on_open_edge && dist_hp > 1e-4) {
                    double nr = std::abs(signed_d) / dist_hp;
                    if (nr < 0.72 && signed_d > -(std::max(std::abs(eff_m), 0.1) * 0.6 + inward_depth)) {
                        edge_w = smoothstep01((nr - 0.15) / 0.57);
                        if (edge_w <= 1e-3) continue;
                    }
                }
                if (signed_d < hard_d) {
                    double pen = (hard_d - signed_d) * edge_w;
                    if (col.is_cloth_layer) {
                        double max_step = std::max(ref_scale * 0.38, std::abs(col_m_base) * 3.0 + 0.25);
                        if (pen > max_step) pen = max_step;
                    }
                    if (pen > 1e-5) {
                        p = p + eff_n * pen;
                        if (col.is_cloth_layer) res.hit_cloth = true;
                        else res.hit_non_cloth = true;
                        if (pen > res.max_pen) {
                            res.max_pen = pen;
                            res.hit_normal = eff_n;
                            res.has_hit_normal = true;
                        }
                        if (rep_str > 1e-5) res.repel_vec = res.repel_vec + eff_n * (rep_str * edge_w);
                    }
                } else if (signed_d < soft_outer && soft_span > 1e-5) {
                    double u = 1.0 - (signed_d - hard_d) / soft_span;
                    double k_lim = col.is_cloth_layer ? 0.36 : 0.48;
                    double k_cur = col.is_cloth_layer ? 0.26 : 0.38;
                    double push = std::min((soft_outer - signed_d) * k_lim, soft_span * k_cur * smoothstep01(u) * u) * edge_w;
                    if (push > 1e-5) {
                        p = p + eff_n * push;
                        res.soft_hit = true;
                        if (col.is_cloth_layer) res.hit_cloth = true;
                        else res.hit_non_cloth = true;
                        if (!res.has_hit_normal) {
                            res.hit_normal = eff_n;
                            res.has_hit_normal = true;
                        }
                    }
                }
                if (rep_str > 1e-5 && signed_d >= hard_d && (signed_d - eff_m) < rep_zone) {
                    double prox = std::max(0.0, 1.0 - std::max(0.0, signed_d - eff_m) / std::max(rep_zone, 1e-4));
                    res.repel_vec = res.repel_vec + eff_n * (rep_str * prox * prox * edge_w);
                }
            }
        }
        res.p = p;
        return res;
    }

    static bool project_tip_on_floor_sphere(const Vec3& joint_pos, const Vec3& tip_pos, double length, double min_z, const Vec3* side_hint, bool floor_spread, const Vec3* outward_dir, Vec3& out_tip) {
        if (tip_pos.z >= min_z) { out_tip = tip_pos; return false; }
        double dz = std::max(-length, std::min(length, min_z - joint_pos.z));
        double r_horiz = std::sqrt(std::max(0.0, length * length - dz * dz));
        double dx = tip_pos.x - joint_pos.x, dy = tip_pos.y - joint_pos.y, h_len = std::hypot(dx, dy);
        if (floor_spread && outward_dir != nullptr) {
            double ox = outward_dir->x, oy = outward_dir->y, o_len = std::hypot(ox, oy);
            if (o_len > 1e-5) {
                ox /= o_len;
                oy /= o_len;
                double vr = std::max(0.0, 1.0 - h_len / std::max(length * 0.58, 1e-4));
                if (vr > 1e-4) {
                    dx += ox * length * 0.52 * vr;
                    dy += oy * length * 0.52 * vr;
                    h_len = std::hypot(dx, dy);
                }
            }
        }
        double ux = 1.0, uy = 0.0;
        if (h_len > 1e-5) {
            ux = dx / h_len;
            uy = dy / h_len;
        } else {
            Vec3 td = tangent_hint({0.0, 0.0, 1.0}, (floor_spread && outward_dir) ? outward_dir : side_hint);
            ux = td.x;
            uy = td.y;
        }
        out_tip = {joint_pos.x + ux * r_horiz, joint_pos.y + uy * r_horiz, joint_pos.z + dz};
        return true;
    }

    struct SegResult { Vec3 tip, vel, push_vec; bool collided = false; };

    SegResult resolve_segment_ex(
        const Vec3& joint_pos, const Vec3& tip_pos, double length, const Vec3& vel,
        bool floor_enabled, double floor_z, double margin, double friction, const Vec3* side_hint,
        double softness, int seg_id, double floor_layer_offset, bool floor_spread, const Vec3* outward_dir,
        bool fit_rest_pose, bool has_com, double com_x, double com_y, bool allow_relax_rest, ChainCollisionState& state
    ) const {
        SegResult sr{tip_pos, vel, {0.0, 0.0, 0.0}, false};
        if (!floor_enabled && colliders.empty()) return sr;
        Vec3 orig_tip = tip_pos, cur_tip = tip_pos, cur_vel = vel;
        bool collided = false, hit_hard_floor = false, repel_applied = false;
        double m = margin, m_floor = std::max(0.0, m);
        double soft_val = std::max(0.0, std::min(1.0, softness));
        double fl_soft = (soft_val > 1e-4) ? (soft_val * std::min(std::max(m_floor * 0.65, 0.01), length * 0.16)) : 0.0;
        double min_z = floor_z + floor_layer_offset + m_floor;
        double damp_t = std::max(0.15, 1.0 - std::max(0.0, std::min(1.0, friction)) * 0.42);

        std::vector<int> near_cols;
        near_cols.reserve(colliders.size());
        for (int i = 0; i < static_cast<int>(colliders.size()); ++i) {
            const Collider& col = colliders[i];
            if (col.unbounded_aabb()) {
                near_cols.push_back(i);
                continue;
            }
            double col_m_eff = col.base_margin(m);
            double rs = 0.0, rz = 0.0;
            collider_repel_zone(col, col_m_eff, rs, rz);
            double seg_pad = std::max(0.0, col_m_eff) + std::max(0.0, -col_m_eff) + rz + std::max(0.02, length * 0.25);
            if (col.bb.near_segment(joint_pos, cur_tip, seg_pad)) near_cols.push_back(i);
        }
        if (near_cols.empty() && (!floor_enabled || cur_tip.z >= min_z + fl_soft)) return sr;

        int mid_id = (seg_id >= 0) ? (seg_id * 2) : -1;
        int tip_id = (seg_id >= 0) ? (seg_id * 2 + 1) : -1;
        Vec3 slide_pref_val;
        const Vec3* slide_pref = nullptr;
        if (v_len(vel) > 1e-4) {
            slide_pref_val = vel;
            slide_pref = &slide_pref_val;
        } else {
            slide_pref = side_hint;
        }

        int max_passes = near_cols.empty() ? 1 : 3;
        for (int pass = 0; pass < max_passes; ++pass) {
            bool pass_hit = false;
            if (!near_cols.empty()) {
                Vec3 mid = (joint_pos + cur_tip) * 0.5;
                auto r_mid = resolve_point_soft(mid, false, floor_z, (m > 0.0) ? (m * 0.92) : m, soft_val, length, mid_id, fit_rest_pose, has_com, com_x, com_y, allow_relax_rest, state, &near_cols);
                if ((r_mid.has_hit_normal && r_mid.max_pen > 1e-5) || r_mid.soft_hit) {
                    pass_hit = true;
                    double mid_gain = (r_mid.hit_cloth && !r_mid.hit_non_cloth) ? 1.15 : 1.35;
                    cur_tip = cur_tip + (r_mid.p - mid) * mid_gain;
                }
                auto r_tip = resolve_point_soft(cur_tip, false, floor_z, m, soft_val, length, tip_id, fit_rest_pose, has_com, com_x, com_y, allow_relax_rest, state, &near_cols);
                if (r_tip.has_hit_normal && r_tip.max_pen > 1e-5) {
                    pass_hit = true;
                    Vec3 tip_fixed = r_tip.p;
                    Vec3 seg_n = v_norm(tip_fixed - joint_pos, {0.0, 0.0, -1.0});
                    double ad = std::abs(v_dot(seg_n, r_tip.hit_normal));
                    if (ad > 0.78) {
                        double slide_gain = (r_tip.hit_cloth && !r_tip.hit_non_cloth) ? 0.35 : 0.65;
                        tip_fixed = tip_fixed + tangent_hint(r_tip.hit_normal, slide_pref) *
                                    (smoothstep01((ad - 0.78) / 0.22) * std::min(r_tip.max_pen * slide_gain + length * 0.02, length * 0.08));
                    }
                    cur_tip = tip_fixed;
                    double vn = v_dot(cur_vel, r_tip.hit_normal);
                    if (vn < 0.0) cur_vel = cur_vel - r_tip.hit_normal * vn;
                    cur_vel = cur_vel * damp_t;
                } else if (r_tip.soft_hit) {
                    pass_hit = true;
                    cur_tip = r_tip.p;
                    if (r_tip.has_hit_normal) {
                        double vn = v_dot(cur_vel, r_tip.hit_normal);
                        if (vn < 0.0) cur_vel = cur_vel - r_tip.hit_normal * (vn * 0.45);
                    }
                }
                if (!repel_applied) {
                    Vec3 rep_t = r_mid.repel_vec * 0.5 + r_tip.repel_vec;
                    double rm = v_len(rep_t);
                    if (rm > 1e-5) {
                        repel_applied = true;
                        pass_hit = true;
                        Vec3 rd = rep_t * (1.0 / rm);
                        double cm = std::min(2.0, rm);
                        cur_tip = cur_tip + rd * std::min(length * 0.22, cm * std::max(0.01, length * 0.11));
                        cur_vel = cur_vel + rd * std::min(length * 0.25, cm * std::max(0.01, length * 0.09));
                    }
                }
                cur_tip = joint_pos + v_norm(cur_tip - joint_pos, {0.0, 0.0, 1.0}) * length;
            }
            if (floor_enabled) {
                if (cur_tip.z < min_z - 1e-9) {
                    Vec3 nt;
                    if (project_tip_on_floor_sphere(joint_pos, cur_tip, length, min_z, side_hint, floor_spread, outward_dir, nt)) {
                        cur_tip = nt;
                        pass_hit = true;
                        hit_hard_floor = true;
                        if (cur_vel.z < 0.0) cur_vel.z = 0.0;
                        cur_vel = cur_vel * damp_t;
                    }
                } else if (!hit_hard_floor && fl_soft > 1e-4 && cur_tip.z >= min_z + 1e-9 && cur_tip.z < min_z + fl_soft) {
                    double dz_fl = cur_tip.z - min_z, u = 1.0 - dz_fl / fl_soft;
                    double pz_add = std::min((fl_soft - dz_fl) * 0.30, fl_soft * 0.20 * smoothstep01(u) * u);
                    if (pz_add > 1e-5) {
                        Vec3 nt;
                        project_tip_on_floor_sphere(joint_pos, cur_tip, length, cur_tip.z + pz_add, side_hint, floor_spread, outward_dir, nt);
                        cur_tip = nt;
                        pass_hit = true;
                    }
                }
            }
            if (pass_hit) collided = true;
            else break;
        }
        sr.tip = cur_tip;
        sr.vel = cur_vel;
        sr.collided = collided;
        sr.push_vec = collided ? (cur_tip - orig_tip) : Vec3{0.0, 0.0, 0.0};
        return sr;
    }
};

inline bool apply_max_bend_angle_limit(const Vec3& ref_dir, Vec3& io_dir, Vec3& io_side, double max_bend_deg) {
    if (max_bend_deg <= 1e-4 || max_bend_deg >= 179.5) return false;
    Vec3 r_d = v_norm(ref_dir, {0.0, 0.0, 1.0});
    Vec3 s_d = v_norm(io_dir, r_d);
    double cos_lim = std::cos(max_bend_deg * (PD_PI / 180.0));
    double dot_v = std::max(-1.0, std::min(1.0, v_dot(r_d, s_d)));
    if (dot_v >= cos_lim) return false;
    Vec3 perp = s_d - r_d * dot_v;
    perp = (v_len(perp) < 1e-6) ? tangent_hint(r_d, &io_side) : v_norm(perp, io_side);
    Vec3 clamped_dir = v_norm(r_d * cos_lim + perp * std::sqrt(std::max(0.0, 1.0 - cos_lim * cos_lim)), r_d);
    Mat3 rb = m_min_rotation(s_d, clamped_dir);
    io_side = v_norm(vm_mul(io_side, rb), io_side);
    io_dir = clamped_dir;
    return true;
}

inline double closest_points_segments(const Vec3& p0, const Vec3& p1, const Vec3& q0, const Vec3& q1, double& out_s, double& out_t, Vec3& out_cp, Vec3& out_cq) {
    Vec3 u = p1 - p0, v = q1 - q0, w = p0 - q0;
    double a = v_dot(u, u), b = v_dot(u, v), c = v_dot(v, v), d = v_dot(u, w), e = v_dot(v, w);
    double D = a * c - b * b, sN = 0.0, sD = D, tN = 0.0, tD = D;
    if (D < 1e-10) {
        sN = 0.0; sD = 1.0; tN = e; tD = c;
    } else {
        sN = b * e - c * d; tN = a * e - b * d;
        if (sN < 0.0) { sN = 0.0; tN = e; tD = c; }
        else if (sN > sD) { sN = sD; tN = e + b; tD = c; }
    }
    if (tN < 0.0) {
        tN = 0.0;
        if (-d < 0.0) sN = 0.0;
        else if (-d > a) sN = sD;
        else { sN = -d; sD = a; }
    } else if (tN > tD) {
        tN = tD;
        if (-d + b < 0.0) sN = 0.0;
        else if (-d + b > a) sN = sD;
        else { sN = -d + b; sD = a; }
    }
    out_s = std::max(0.0, std::min(1.0, (std::abs(sN) < 1e-12 || std::abs(sD) < 1e-12) ? 0.0 : (sN / sD)));
    out_t = std::max(0.0, std::min(1.0, (std::abs(tN) < 1e-12 || std::abs(tD) < 1e-12) ? 0.0 : (tN / tD)));
    out_cp = p0 + u * out_s;
    out_cq = q0 + v * out_t;
    return v_len(out_cp - out_cq);
}

inline bool resolve_chain_self_collision_impl(
    const std::unordered_map<uint64_t, double>* rest_pair_dists,
    int n_chains, const int* offsets, const int* clens, const double* lengths_flat, const Vec3* roots,
    double self_radius, int start_joint, Mat3* frames_flat, Vec3* tips_flat, Vec3* dirs_flat, Vec3* sides_flat
) {
    if (self_radius <= 1e-5 || n_chains < 2) return false;
    double min_d_full = self_radius * 2.0;
    int total_joints = 0;
    for (int c = 0; c < n_chains; ++c) total_joints += clens[c];

    std::vector<Vec3> prev_jpos(total_joints);
    for (int c = 0; c < n_chains; ++c) {
        int off = offsets[c], nc = clens[c];
        Vec3 acc = roots[c];
        for (int j = 0; j < nc; ++j) {
            prev_jpos[off + j] = acc;
            acc = acc + frames_flat[off + j].r2 * lengths_flat[off + j];
        }
    }

    std::vector<uint8_t> touched(total_joints, 0);
    bool any_hit = false;

    for (int pass = 0; pass < 2; ++pass) {
        std::vector<Vec3> seg_p0(total_joints), seg_p1(total_joints);
        std::vector<AABB> chain_bb(n_chains);
        for (int c = 0; c < n_chains; ++c) {
            int off = offsets[c], nc = clens[c];
            Vec3 acc = roots[c];
            chain_bb[c].expand(acc.x, acc.y, acc.z);
            for (int j = 0; j < nc; ++j) {
                Vec3 tip = acc + frames_flat[off + j].r2 * lengths_flat[off + j];
                seg_p0[off + j] = acc;
                seg_p1[off + j] = tip;
                chain_bb[c].expand(tip.x, tip.y, tip.z);
                acc = tip;
            }
        }

        std::vector<Vec3> push_acc(total_joints, {0.0, 0.0, 0.0});
        std::vector<int> hit_cnt(total_joints, 0);
        bool ph = false;

        for (int ca = 0; ca < n_chains; ++ca) {
            const AABB& ba = chain_bb[ca];
            for (int cb = ca + 1; cb < n_chains; ++cb) {
                const AABB& bb = chain_bb[cb];
                if (ba.maxx + min_d_full < bb.minx - min_d_full || ba.minx - min_d_full > bb.maxx + min_d_full ||
                    ba.maxy + min_d_full < bb.miny - min_d_full || ba.miny - min_d_full > bb.maxy + min_d_full ||
                    ba.maxz + min_d_full < bb.minz - min_d_full || ba.minz - min_d_full > bb.maxz + min_d_full) {
                    continue;
                }
                for (int ja = start_joint; ja < clens[ca]; ++ja) {
                    int ia = offsets[ca] + ja;
                    for (int jb = start_joint; jb < clens[cb]; ++jb) {
                        double eff_min = min_d_full;
                        if (rest_pair_dists != nullptr && !rest_pair_dists->empty()) {
                            auto it = rest_pair_dists->find(pack_self_pair_key(ca, ja, cb, jb));
                            if (it != rest_pair_dists->end() && it->second < eff_min) {
                                eff_min = std::max(0.0, it->second);
                            }
                        }
                        if (eff_min <= 1e-5) continue;
                        int ib = offsets[cb] + jb;
                        double sa = 0.0, sb = 0.0;
                        Vec3 cp, cq;
                        double dist = closest_points_segments(seg_p0[ia], seg_p1[ia], seg_p0[ib], seg_p1[ib], sa, sb, cp, cq);
                        if (dist >= eff_min) continue;
                        double pen = eff_min - dist;
                        if (pen <= 1e-5) continue;
                        ph = true;
                        any_hit = true;
                        Vec3 n_ab = (dist > 1e-6) ? ((cp - cq) * (1.0 / dist)) : tangent_hint(frames_flat[ia].r2, &frames_flat[ia].r0);
                        double hp = pen * 0.52;
                        push_acc[ia] = push_acc[ia] + n_ab * (hp * std::max(0.35, std::min(1.0, sa)));
                        hit_cnt[ia]++;
                        push_acc[ib] = push_acc[ib] + n_ab * (-hp * std::max(0.35, std::min(1.0, sb)));
                        hit_cnt[ib]++;
                    }
                }
            }
        }
        if (!ph) break;

        for (int c = 0; c < n_chains; ++c) {
            int off = offsets[c], nc = clens[c];
            for (int j = start_joint; j < nc; ++j) {
                int idx = off + j;
                if (hit_cnt[idx] <= 0) continue;
                double L = std::max(1e-4, lengths_flat[idx]);
                Vec3 disp = push_acc[idx] * (1.0 / static_cast<double>(hit_cnt[idx]));
                Vec3 old_dir = frames_flat[idx].r2, old_side = frames_flat[idx].r0;
                Vec3 new_dir = v_norm(old_dir * L + disp, old_dir);
                Mat3 rs = m_min_rotation(old_dir, new_dir);
                frames_flat[idx] = m_orthonormalize_frame(vm_mul(old_side, rs), new_dir);
                touched[idx] = 1;
            }
        }
    }

    if (any_hit) {
        for (int c = 0; c < n_chains; ++c) {
            int off = offsets[c], nc = clens[c];
            bool c_touched = false;
            for (int j = 0; j < nc; ++j) {
                if (touched[off + j]) { c_touched = true; break; }
            }
            if (!c_touched) continue;
            Vec3 jp = roots[c];
            for (int j = 0; j < nc; ++j) {
                int idx = off + j;
                Vec3 tip = jp + frames_flat[idx].r2 * lengths_flat[idx];
                if (touched[idx]) {
                    tips_flat[idx] = tip;
                    dirs_flat[idx] = frames_flat[idx].r2;
                    sides_flat[idx] = frames_flat[idx].r0;
                } else {
                    Vec3 delta_jp = jp - prev_jpos[idx];
                    if (v_len(delta_jp) > 1e-5) tips_flat[idx] = tips_flat[idx] + delta_jp;
                }
                jp = tip;
            }
        }
    }
    return any_hit;
}

struct SpringParams {
    double sp_base = 0.35, xsp_base = 0.35, sc_motion = 1.0, gravity = 0.0;
    int affect_root = 0, subs = 1;
    double pin_env = 1.0, approach_r = 0.0;
    int follow_mode_anchor = 0;
    double wind_strength = 0.0, wind_dir_deg = 0.0, wind_gust = 0.35, time_frame = 0.0;
    int loop_mode = 0; double loop_span = 0.0;
    int col_enabled = 0, col_floor_en = 0;
    double col_floor_z = 0.0, col_floor_layer_offset = 0.0;
    int col_floor_spread = 1;
    double col_floor_drag = 0.55, col_margin = 0.5, col_friction = 0.25, col_softness = 0.55;
    int col_start_joint = 1, col_fit_rest = 0, has_com = 0;
    double com_x = 0.0, com_y = 0.0;
    int allow_relax_rest = 1;
    double inertia_scale = 1.0, max_root_step = 0.0, max_bend_deg = 0.0, self_col_radius = 0.0;
    int stiffness_profile = 0; // 0=uniform, 1=root_stiff, 2=tip_stiff
    double guide_pull = 0.0;   // 0..1 smooth silhouette pose-guide pull
};

inline void load_mat3(const double* p9, Mat3& m) {
    m.r0 = {p9[0], p9[1], p9[2]};
    m.r1 = {p9[3], p9[4], p9[5]};
    m.r2 = {p9[6], p9[7], p9[8]};
}
inline void store_mat3(const Mat3& m, double* p9) {
    p9[0] = m.r0.x; p9[1] = m.r0.y; p9[2] = m.r0.z;
    p9[3] = m.r1.x; p9[4] = m.r1.y; p9[5] = m.r1.z;
    p9[6] = m.r2.x; p9[7] = m.r2.y; p9[8] = m.r2.z;
}

inline void spring_magic_step_chain_impl(
    const CollisionScene* sc, ChainCollisionState& cstate, int chain_idx, int n,
    const double* lengths, const Vec3& root_p, const Mat3* bf, const Mat3* rels,
    const Vec3& carry_root, const Vec3* outward_dir, const Vec3* rel_wind_vec, const SpringParams& prm,
    Vec3* tips, Vec3* dirs, Vec3* sides, Vec3* vels, Mat3* out_frames, Vec3* out_pushes,
    double& out_max_disp, bool& out_any_hit
) {
    int first_sim_idx = prm.affect_root ? 0 : ((n > 1) ? 1 : 0);
    int n_sim = std::max(1, n - first_sim_idx);
    bool has_anchor_steer = (prm.approach_r > 1e-4 && prm.follow_mode_anchor != 0);
    bool col_on = (prm.col_enabled != 0 && sc != nullptr);
    out_any_hit = false;
    out_max_disp = 0.0;
    Vec3 joint_pos = root_p;

    for (int i = 0; i < n; ++i) {
        double L = lengths[i];
        Mat3 kin_frame;
        if (i == 0) {
            kin_frame = bf[0];
        } else {
            Mat3 raw_k = m_mul(rels[i], out_frames[i - 1]);
            kin_frame = m_orthonormalize_frame(raw_k.r0, raw_k.r2);
        }
        Mat3 target_frame = kin_frame;
        if (std::abs(prm.gravity) > 1e-5 && prm.pin_env > 1e-5) {
            target_frame = apply_true_gravity_to_frame(target_frame, prm.gravity, prm.pin_env, i, n);
        }
        if (prm.wind_strength > 1e-5 && prm.pin_env > 1e-5) {
            target_frame = apply_world_wind_to_frame(
                target_frame, prm.wind_strength, prm.wind_dir_deg, prm.wind_gust,
                prm.pin_env, i, n, chain_idx, prm.time_frame, prm.loop_mode != 0, prm.loop_span);
        }
        if (rel_wind_vec != nullptr && prm.pin_env > 1e-5) {
            target_frame = apply_rel_wind_to_frame(
                target_frame, *rel_wind_vec, prm.wind_gust,
                prm.pin_env, i, n, chain_idx, prm.time_frame, prm.loop_mode != 0, prm.loop_span);
        }
        // v2.6.2 staggered soft look-ahead steering (root leads curve, tip follows smoothly)
        double steer_j = 0.0;
        if (has_anchor_steer) {
            int k_st = std::max(0, i - first_sim_idx);
            double u_j = (n_sim > 1) ? (static_cast<double>(k_st) / static_cast<double>(n_sim - 1)) : 0.0;
            double r_stag = std::max(0.0, (prm.approach_r - 0.16 * u_j) / std::max(0.25, 1.0 - 0.16 * u_j));
            steer_j = quintic_smooth01(r_stag);
            if (steer_j > 1e-5) {
                target_frame = m_slerp_approx(target_frame, bf[i], steer_j * 0.45);
            }
        }
        Vec3 target_dir = target_frame.r2, target_side = target_frame.r0, target_tip = joint_pos + target_dir * L;
        Vec3 joint_push{0.0, 0.0, 0.0}, joint_vel{0.0, 0.0, 0.0};
        bool hit = false;
        Mat3 solved_frame;
        Vec3 mem_tip;
        int seg_id = ((chain_idx & 0xFFF) << 11) | (i & 0x7FF);

        if (prm.pin_env <= 1e-6) {
            solved_frame = bf[i];
            mem_tip = joint_pos + solved_frame.r2 * L;
        } else if (i == 0 && !prm.affect_root) {
            solved_frame = target_frame;
            Vec3 cur_tip = target_tip;
            if (col_on && i >= prm.col_start_joint) {
                auto sr = sc->resolve_segment_ex(
                    joint_pos, cur_tip, L, {0.0, 0.0, 0.0}, prm.col_floor_en != 0, prm.col_floor_z,
                    prm.col_margin, prm.col_friction, &target_side, prm.col_softness, seg_id,
                    prm.col_floor_layer_offset, prm.col_floor_spread != 0, outward_dir,
                    prm.col_fit_rest != 0, prm.has_com != 0, prm.com_x, prm.com_y,
                    prm.allow_relax_rest != 0, cstate);
                cur_tip = sr.tip;
                hit = sr.collided;
                joint_push = sr.push_vec;
                if (hit) {
                    out_any_hit = true;
                    Vec3 c_dir = v_norm(cur_tip - joint_pos, target_dir);
                    solved_frame = m_orthonormalize_frame(vm_mul(target_side, min_rotation_safe(target_dir, c_dir, &target_side)), c_dir);
                }
            }
            mem_tip = cur_tip;
        } else {
            int k_sim = (i - first_sim_idx) + 1;
            double xsp_grad = prm.xsp_base + (static_cast<double>(n_sim - k_sim) / static_cast<double>(n_sim)) * (1.0 - prm.xsp_base);
            double xsp_sub = substep_rate(std::min(1.0, xsp_grad + (1.0 - xsp_grad) * steer_j * 0.16), prm.subs);
            Vec3 rolled_side = spring_magic_twist_first(dirs[i], sides[i], target_dir, target_side, xsp_sub);
            Vec3 pv_i = vels[i];
            double pv_mag = v_len(pv_i);
            Vec3 glide_off{0.0, 0.0, 0.0};
            if (pv_mag > 1e-4) {
                glide_off = pv_i * std::min(0.32 / static_cast<double>(std::max(1, prm.subs)), (L * 0.18) / std::max(pv_mag, 1e-5));
                joint_vel = pv_i * std::pow(0.62, 1.0 / static_cast<double>(std::max(1, prm.subs)));
            }
            Vec3 lagged_tip = tips[i] + carry_root + glide_off;
            double sp_prof = apply_stiffness_profile(prm.sp_base, prm.stiffness_profile, k_sim, n_sim);
            double eff_sp = std::min(1.0, sp_prof + (1.0 - sp_prof) * steer_j * 0.16);
            if (prm.guide_pull > 1e-4) {
                double gp_b = std::pow(std::min(1.0, prm.guide_pull), 1.35) * 0.72;
                eff_sp = std::min(1.0, eff_sp + (1.0 - eff_sp) * gp_b);
            }
            if (col_on && prm.col_floor_en && prm.col_floor_drag > 1e-4 && i >= prm.col_start_joint) {
                double m_fl_pos = std::max(0.0, prm.col_margin);
                double min_fl_z = prm.col_floor_z + prm.col_floor_layer_offset + m_fl_pos;
                double floor_band = std::max({m_fl_pos * 2.5, L * 0.45, 0.02});
                double dist_fl = lagged_tip.z - min_fl_z;
                if (dist_fl < floor_band) {
                    eff_sp = std::max(0.002, eff_sp * (1.0 - prm.col_floor_drag * 0.72 * quintic_smooth01(1.0 - std::max(0.0, dist_fl) / floor_band)));
                }
            }
            double sp_sub = substep_rate(eff_sp, prm.subs);
            Vec3 c_dir = v_norm(lagged_tip - joint_pos, target_dir);
            double dot_ct = std::max(-1.0, std::min(1.0, v_dot(target_dir, c_dir)));
            double full_ang = std::acos(dot_ct);
            Vec3 unscaled_dir, out_dir, out_side;
            if (full_ang < 1e-6) {
                unscaled_dir = target_dir;
                out_dir = target_dir;
                out_side = rolled_side;
            } else {
                Vec3 rot_axis;
                if (dot_ct < -0.995) {
                    Vec3 ax_raw = rolled_side - target_dir * v_dot(rolled_side, target_dir);
                    if (v_len(ax_raw) < 1e-4) {
                        Vec3 alt = (std::abs(target_dir.x) > 0.8) ? Vec3{0.0, 1.0, 0.0} : Vec3{1.0, 0.0, 0.0};
                        ax_raw = alt - target_dir * v_dot(alt, target_dir);
                    }
                    rot_axis = v_norm(ax_raw, {1.0, 0.0, 0.0});
                } else {
                    rot_axis = v_norm(v_cross(target_dir, c_dir), rolled_side);
                }
                double lag_ang = full_ang * (1.0 - sp_sub);
                unscaled_dir = v_norm(vm_mul(target_dir, m_axis_angle(rot_axis, lag_ang)), target_dir);
                double out_ang = (i == first_sim_idx && std::abs(prm.sc_motion - 1.0) > 1e-4) ? std::min(PD_PI * 0.95, lag_ang * prm.sc_motion) : lag_ang;
                Mat3 rot_out = m_axis_angle(rot_axis, out_ang);
                out_dir = v_norm(vm_mul(target_dir, rot_out), target_dir);
                out_side = v_norm(vm_mul(rolled_side, rot_out), rolled_side);
            }
            Vec3 unscaled_tip = joint_pos + unscaled_dir * L;
            Vec3 cur_tip = joint_pos + out_dir * L;
            if (steer_j > 1e-4) {
                Vec3 exact_tip = joint_pos + bf[i].r2 * L;
                double pull = substep_rate(std::min(0.45, steer_j * steer_j * 0.24), prm.subs);
                cur_tip = v_lerp(cur_tip, exact_tip, pull);
                Vec3 st_dir = v_norm(cur_tip - joint_pos, target_dir);
                out_side = v_norm(vm_mul(out_side, min_rotation_safe(out_dir, st_dir, &out_side)), out_side);
                out_dir = st_dir;
                cur_tip = joint_pos + out_dir * L;
                unscaled_tip = v_lerp(unscaled_tip, exact_tip, pull);
            }
            if (prm.guide_pull > 1e-4) {
                Vec3 guide_tip = joint_pos + bf[i].r2 * L;
                double gpull = substep_rate(std::min(0.95, prm.guide_pull * 0.65), prm.subs);
                cur_tip = v_lerp(cur_tip, guide_tip, gpull);
                Vec3 g_dir2 = v_norm(cur_tip - joint_pos, target_dir);
                out_side = v_norm(vm_mul(out_side, min_rotation_safe(out_dir, g_dir2, &out_side)), out_side);
                out_dir = g_dir2;
                cur_tip = joint_pos + out_dir * L;
                unscaled_tip = v_lerp(unscaled_tip, guide_tip, gpull);
            }
            if (col_on && i >= prm.col_start_joint) {
                auto sr = sc->resolve_segment_ex(
                    joint_pos, cur_tip, L, cur_tip - lagged_tip, prm.col_floor_en != 0, prm.col_floor_z,
                    prm.col_margin, prm.col_friction, &out_side, prm.col_softness, seg_id,
                    prm.col_floor_layer_offset, prm.col_floor_spread != 0, outward_dir,
                    prm.col_fit_rest != 0, prm.has_com != 0, prm.com_x, prm.com_y,
                    prm.allow_relax_rest != 0, cstate);
                if (sr.collided) {
                    hit = true;
                    out_any_hit = true;
                    joint_push = sr.push_vec;
                    Vec3 c_dir2 = v_norm(sr.tip - joint_pos, out_dir);
                    out_side = v_norm(vm_mul(out_side, min_rotation_safe(out_dir, c_dir2, &out_side)), out_side);
                    out_dir = c_dir2;
                    cur_tip = sr.tip;
                    joint_vel = sr.vel * 0.45;
                }
            }
            if (i > 0 && prm.max_bend_deg > 1e-4 && prm.max_bend_deg < 179.5) {
                if (apply_max_bend_angle_limit(kin_frame.r2, out_dir, out_side, prm.max_bend_deg)) {
                    cur_tip = joint_pos + out_dir * L;
                    unscaled_tip = cur_tip;
                }
            }
            solved_frame = m_orthonormalize_frame(out_side, out_dir);
            if (prm.pin_env < 0.9999 && !hit) {
                solved_frame = m_slerp_approx(bf[i], solved_frame, prm.pin_env);
                mem_tip = joint_pos + solved_frame.r2 * L;
                cur_tip = mem_tip;
            } else {
                mem_tip = hit ? cur_tip : unscaled_tip;
            }
            out_max_disp = std::max(out_max_disp, v_len(target_tip - cur_tip));
        }
        out_frames[i] = solved_frame;
        tips[i] = mem_tip;
        dirs[i] = solved_frame.r2;
        sides[i] = solved_frame.r0;
        vels[i] = joint_vel;
        if (out_pushes) out_pushes[i] = joint_push;
        joint_pos = joint_pos + solved_frame.r2 * L;
    }
}

inline bool resolve_weft_bridges_impl(
    const CollisionScene& sc, ChainCollisionState& weft_state, int n_chains,
    const int* chain_offsets, const int* chain_lens, const double* lengths_flat, const Vec3* roots,
    const int* weft_pairs, int n_weft_pairs, const SpringParams& prm, double weft_strength,
    Mat3* frames_flat, Vec3* tips_flat, Vec3* dirs_flat, Vec3* sides_flat
) {
    if (n_weft_pairs <= 0 || weft_strength <= 1e-4) return false;
    int total_joints = 0;
    for (int c = 0; c < n_chains; ++c) total_joints += chain_lens[c];
    std::vector<Vec3> tpos(total_joints), prev_jpos(total_joints);
    for (int c = 0; c < n_chains; ++c) {
        int off = chain_offsets[c], nc = chain_lens[c];
        Vec3 cur = roots[c];
        for (int j = 0; j < nc; ++j) {
            prev_jpos[off + j] = cur;
            cur = cur + frames_flat[off + j].r2 * lengths_flat[off + j];
            tpos[off + j] = cur;
        }
    }
    std::vector<Vec3> acc_push(total_joints, {0.0, 0.0, 0.0});
    std::vector<double> acc_w(total_joints, 0.0);
    bool any_hit = false;
    static constexpr double T_S[3] = {0.25, 0.50, 0.75};
    double w_str = std::max(0.0, std::min(1.5, weft_strength));

    for (int pi = 0; pi < n_weft_pairs; ++pi) {
        int ca = weft_pairs[pi * 2], cb = weft_pairs[pi * 2 + 1];
        if (ca < 0 || ca >= n_chains || cb < 0 || cb >= n_chains || ca == cb) continue;
        int n_common = std::min(chain_lens[ca], chain_lens[cb]);
        for (int j = prm.col_start_joint; j < n_common; ++j) {
            int ia = chain_offsets[ca] + j, ib = chain_offsets[cb] + j;
            double ref_L = 0.5 * (lengths_flat[ia] + lengths_flat[ib]);
            double d2s[3] = {0.0, 0.0, 0.0};
            Vec3 deltas[3];
            double max_d2 = 0.0;
            for (int si = 0; si < 3; ++si) {
                Vec3 pt = v_lerp(tpos[ia], tpos[ib], T_S[si]);
                auto pr = sc.resolve_point_soft(
                    pt, prm.col_floor_en != 0, prm.col_floor_z + prm.col_floor_layer_offset,
                    prm.col_margin, prm.col_softness, ref_L, (0x20000000 | ((pi & 0x1FFFF) << 12) | ((j & 0x3FF) << 2) | (si & 0x3)),
                    prm.col_fit_rest != 0, prm.has_com != 0, prm.com_x, prm.com_y,
                    prm.allow_relax_rest != 0, weft_state);
                if ((pr.has_hit_normal && pr.max_pen > 1e-5) || pr.soft_hit) {
                    Vec3 delta = (pr.p - pt) * w_str;
                    double d2 = v_len2(delta);
                    d2s[si] = d2;
                    deltas[si] = delta;
                    if (d2 > max_d2) max_d2 = d2;
                }
            }
            if (max_d2 > 1e-10) {
                any_hit = true;
                double w_sum = 0.0, t_acc = 0.0;
                Vec3 d_acc{0.0, 0.0, 0.0};
                for (int si = 0; si < 3; ++si) {
                    if (d2s[si] > 1e-10) {
                        double r = d2s[si] / max_d2;
                        double wk = r * r;
                        wk = wk * wk;
                        d_acc = d_acc + deltas[si] * wk;
                        t_acc += T_S[si] * wk;
                        w_sum += wk;
                    }
                }
                Vec3 eff_delta = d_acc * (1.0 / w_sum);
                double eff_t = t_acc / w_sum;
                acc_push[ia] = acc_push[ia] + eff_delta * (1.0 - eff_t);
                acc_w[ia] += (1.0 - eff_t);
                acc_push[ib] = acc_push[ib] + eff_delta * eff_t;
                acc_w[ib] += eff_t;
            }
        }
    }
    if (!any_hit) return false;
    for (int c = 0; c < n_chains; ++c) {
        int off = chain_offsets[c], nc = chain_lens[c];
        bool chain_touched = false;
        for (int j = 0; j < nc; ++j) {
            if (acc_w[off + j] > 1e-6) { chain_touched = true; break; }
        }
        if (!chain_touched) continue;
        Vec3 cur_j = roots[c];
        for (int j = 0; j < nc; ++j) {
            int idx = off + j;
            double L = lengths_flat[idx];
            if (acc_w[idx] > 1e-6) {
                Vec3 old_dir = frames_flat[idx].r2, old_side = frames_flat[idx].r0;
                Vec3 new_dir = v_norm((tpos[idx] + acc_push[idx] * (1.0 / std::max(1e-6, acc_w[idx]))) - cur_j, old_dir);
                frames_flat[idx] = m_orthonormalize_frame(v_norm(vm_mul(old_side, min_rotation_safe(old_dir, new_dir, &old_side)), old_side), new_dir);
                dirs_flat[idx] = frames_flat[idx].r2;
                sides_flat[idx] = frames_flat[idx].r0;
                tips_flat[idx] = cur_j + frames_flat[idx].r2 * L;
            } else {
                Vec3 delta_jp = cur_j - prev_jpos[idx];
                if (v_len(delta_jp) > 1e-5) tips_flat[idx] = tips_flat[idx] + delta_jp;
            }
            cur_j = cur_j + frames_flat[idx].r2 * L;
        }
    }
    return true;
}

inline void parse_params_36(const double* p, SpringParams& prm) {
    prm.sp_base = p[0]; prm.xsp_base = p[1]; prm.sc_motion = p[2]; prm.gravity = p[3];
    prm.affect_root = (p[4] > 0.5) ? 1 : 0; prm.subs = std::max(1, static_cast<int>(p[5]));
    prm.pin_env = p[6]; prm.approach_r = p[7]; prm.follow_mode_anchor = (p[8] > 0.5) ? 1 : 0;
    prm.wind_strength = p[9]; prm.wind_dir_deg = p[10]; prm.wind_gust = p[11]; prm.time_frame = p[12];
    prm.loop_mode = (p[13] > 0.5) ? 1 : 0; prm.loop_span = p[14];
    prm.col_enabled = (p[15] > 0.5) ? 1 : 0; prm.col_floor_en = (p[16] > 0.5) ? 1 : 0;
    prm.col_floor_z = p[17]; prm.col_floor_layer_offset = p[18]; prm.col_floor_spread = (p[19] > 0.5) ? 1 : 0;
    prm.col_floor_drag = std::max(0.0, std::min(1.0, p[20])); prm.col_margin = p[21]; prm.col_friction = p[22]; prm.col_softness = p[23];
    prm.col_start_joint = std::max(0, static_cast<int>(std::llround(p[24]))); prm.col_fit_rest = (p[25] > 0.5) ? 1 : 0;
    prm.has_com = (p[26] > 0.5) ? 1 : 0; prm.com_x = p[27]; prm.com_y = p[28];
    prm.allow_relax_rest = (p[29] > 0.5) ? 1 : 0;
    prm.inertia_scale = p[30]; prm.max_root_step = p[31]; prm.max_bend_deg = p[32]; prm.self_col_radius = p[33];
    prm.stiffness_profile = std::max(0, std::min(2, static_cast<int>(std::llround(p[34]))));
    prm.guide_pull = std::max(0.0, std::min(1.0, p[35]));
}

} // namespace pd

PD_API int pd_core_version() { return 262; }
PD_API void pd_set_max_threads(int max_t) { pd::g_max_threads_override.store(max_t, std::memory_order_relaxed); }
PD_API int pd_get_thread_count() { return pd::global_thread_pool().effective_threads(); }
PD_API void* pd_scene_create() { return new pd::CollisionScene(); }
PD_API void pd_scene_destroy(void* ptr) { if (ptr) delete static_cast<pd::CollisionScene*>(ptr); }
PD_API void pd_scene_clear(void* ptr) { if (ptr) static_cast<pd::CollisionScene*>(ptr)->colliders.clear(); }
PD_API void pd_scene_clear_memory(void* ptr) {
    if (!ptr) return;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    sc->default_state.clear();
    sc->chain_states.clear();
    sc->self_rest_dists.clear();
}
PD_API void pd_scene_set_rest_clearance(void* ptr, int col_id, int sample_id, double d0) {
    if (!ptr || sample_id < 0) return;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    uint64_t k = pd::pack_key(col_id, sample_id);
    sc->default_state.rest_clearances[k] = d0;
    if ((sample_id & 0x20000000) == 0) {
        int chain_idx = (sample_id >> 12) & 0xFFF;
        if (chain_idx >= 0 && chain_idx < 4096) {
            sc->ensure_chain_states(chain_idx + 1);
            sc->chain_states[chain_idx].rest_clearances[k] = d0;
        }
    }
}
PD_API void pd_scene_set_self_rest_dist(void* ptr, int ca, int ja, int cb, int jb, double d0) {
    if (!ptr) return;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    sc->self_rest_dists[pd::pack_self_pair_key(ca, ja, cb, jb)] = d0;
}

PD_API void pd_scene_set_collider_ext(void* ptr, int col_idx, int margin_override, double margin_value, int inverted) {
    if (!ptr) return;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    if (col_idx >= 0 && col_idx < static_cast<int>(sc->colliders.size())) {
        auto& c = sc->colliders[col_idx];
        c.margin_override = (margin_override != 0);
        c.margin_value = margin_value;
        c.inverted = (inverted != 0);
    }
}

PD_API void pd_scene_set_collider_cloth_layer(void* ptr, int col_idx, int is_cloth_layer) {
    if (!ptr) return;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    if (col_idx >= 0 && col_idx < static_cast<int>(sc->colliders.size())) {
        sc->colliders[col_idx].is_cloth_layer = (is_cloth_layer != 0);
    }
}

PD_API int pd_scene_add_sphere(void* ptr, int col_id, double cx, double cy, double cz, double radius, double margin_offset, int repel_enabled, double repel_strength) {
    if (!ptr) return -1;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    pd::Collider c;
    radius = std::max(1e-4, radius);
    c.col_id = col_id; c.type = pd::COL_SPHERE; c.center = {cx, cy, cz}; c.radius = radius; c.max_radius = radius;
    c.margin_offset = margin_offset; c.repel_enabled = repel_enabled != 0; c.repel_strength = repel_strength;
    c.bb = {cx - radius, cy - radius, cz - radius, cx + radius, cy + radius, cz + radius};
    sc->colliders.push_back(std::move(c));
    return static_cast<int>(sc->colliders.size()) - 1;
}

PD_API int pd_scene_add_capsule(void* ptr, int col_id, double ax, double ay, double az, double bx, double by, double bz, double radius, double margin_offset, int repel_enabled, double repel_strength) {
    if (!ptr) return -1;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    pd::Collider c;
    radius = std::max(1e-4, radius);
    c.col_id = col_id; c.type = pd::COL_CAPSULE; c.p0 = {ax, ay, az}; c.p1 = {bx, by, bz}; c.radius = radius; c.max_radius = radius;
    c.margin_offset = margin_offset; c.repel_enabled = repel_enabled != 0; c.repel_strength = repel_strength;
    c.bb = {std::min(ax, bx) - radius, std::min(ay, by) - radius, std::min(az, bz) - radius, std::max(ax, bx) + radius, std::max(ay, by) + radius, std::max(az, bz) + radius};
    sc->colliders.push_back(std::move(c));
    return static_cast<int>(sc->colliders.size()) - 1;
}

PD_API int pd_scene_add_tapered_capsule(void* ptr, int col_id, double ax, double ay, double az, double bx, double by, double bz, double r0, double r1, int is_open_sleeve, double margin_offset, int repel_enabled, double repel_strength) {
    if (!ptr) return -1;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    pd::Collider c;
    r0 = std::max(1e-4, r0); r1 = std::max(1e-4, r1);
    c.col_id = col_id; c.type = (is_open_sleeve != 0) ? pd::COL_OPEN_SLEEVE : pd::COL_TAPERED_CAPSULE;
    c.p0 = {ax, ay, az}; c.p1 = {bx, by, bz}; c.r0 = r0; c.r1 = r1; c.max_radius = std::max(r0, r1);
    c.inverted = (is_open_sleeve != 0);
    c.margin_offset = margin_offset; c.repel_enabled = repel_enabled != 0; c.repel_strength = repel_strength;
    double rm = c.max_radius;
    c.bb = {std::min(ax, bx) - rm, std::min(ay, by) - rm, std::min(az, bz) - rm, std::max(ax, bx) + rm, std::max(ay, by) + rm, std::max(az, bz) + rm};
    sc->colliders.push_back(std::move(c));
    return static_cast<int>(sc->colliders.size()) - 1;
}

PD_API int pd_scene_add_ellipsoid(void* ptr, int col_id, double cx, double cy, double cz, const double* axes9, double rx, double ry, double rz, double margin_offset, int repel_enabled, double repel_strength) {
    if (!ptr || !axes9) return -1;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    pd::Collider c;
    c.col_id = col_id; c.type = pd::COL_ELLIPSOID; c.center = {cx, cy, cz};
    rx = std::max(1e-4, rx); ry = std::max(1e-4, ry); rz = std::max(1e-4, rz);
    pd::load_mat3(axes9, c.axes); c.radii = {rx, ry, rz}; c.max_radius = std::max({rx, ry, rz});
    c.margin_offset = margin_offset; c.repel_enabled = repel_enabled != 0; c.repel_strength = repel_strength;
    double ex = std::sqrt((c.axes.r0.x * rx) * (c.axes.r0.x * rx) + (c.axes.r1.x * ry) * (c.axes.r1.x * ry) + (c.axes.r2.x * rz) * (c.axes.r2.x * rz));
    double ey = std::sqrt((c.axes.r0.y * rx) * (c.axes.r0.y * rx) + (c.axes.r1.y * ry) * (c.axes.r1.y * ry) + (c.axes.r2.y * rz) * (c.axes.r2.y * rz));
    double ez = std::sqrt((c.axes.r0.z * rx) * (c.axes.r0.z * rx) + (c.axes.r1.z * ry) * (c.axes.r1.z * ry) + (c.axes.r2.z * rz) * (c.axes.r2.z * rz));
    c.bb = {cx - ex, cy - ey, cz - ez, cx + ex, cy + ey, cz + ez};
    sc->colliders.push_back(std::move(c));
    return static_cast<int>(sc->colliders.size()) - 1;
}

PD_API int pd_scene_add_obb(void* ptr, int col_id, double cx, double cy, double cz, const double* axes9, double hx, double hy, double hz, double margin_offset, int repel_enabled, double repel_strength) {
    if (!ptr || !axes9) return -1;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    pd::Collider c;
    c.col_id = col_id; c.type = pd::COL_OBB; c.center = {cx, cy, cz};
    pd::load_mat3(axes9, c.axes); c.ux = c.axes.r0; c.uy = c.axes.r1; c.uz = c.axes.r2;
    hx = std::max(1e-4, hx); hy = std::max(1e-4, hy); hz = std::max(1e-4, hz);
    c.half_extents = {hx, hy, hz}; c.max_radius = std::sqrt(hx * hx + hy * hy + hz * hz);
    c.margin_offset = margin_offset; c.repel_enabled = repel_enabled != 0; c.repel_strength = repel_strength;
    double ex = std::abs(c.ux.x) * hx + std::abs(c.uy.x) * hy + std::abs(c.uz.x) * hz;
    double ey = std::abs(c.ux.y) * hx + std::abs(c.uy.y) * hy + std::abs(c.uz.y) * hz;
    double ez = std::abs(c.ux.z) * hx + std::abs(c.uy.z) * hy + std::abs(c.uz.z) * hz;
    c.bb = {cx - ex, cy - ey, cz - ez, cx + ex, cy + ey, cz + ez};
    sc->colliders.push_back(std::move(c));
    return static_cast<int>(sc->colliders.size()) - 1;
}

PD_API int pd_scene_add_arc_shell(void* ptr, int col_id, double ax, double ay, double az, double bx, double by, double bz, double r0, double r1, const double* uv6, double half_angle_rad, int inverted, double margin_offset, int repel_enabled, double repel_strength) {
    if (!ptr || !uv6) return -1;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    pd::Collider c;
    r0 = std::max(1e-4, r0); r1 = std::max(1e-4, r1);
    c.col_id = col_id; c.type = pd::COL_ARC_SHELL;
    c.p0 = {ax, ay, az}; c.p1 = {bx, by, bz}; c.r0 = r0; c.r1 = r1; c.max_radius = std::max(r0, r1);
    c.u_axis = {uv6[0], uv6[1], uv6[2]};
    c.v_axis = {uv6[3], uv6[4], uv6[5]};
    c.half_angle_rad = half_angle_rad;
    c.inverted = (inverted != 0);
    c.margin_offset = margin_offset; c.repel_enabled = (repel_enabled != 0); c.repel_strength = repel_strength;
    sc->colliders.push_back(std::move(c));
    return static_cast<int>(sc->colliders.size()) - 1;
}

PD_API int pd_scene_add_plane(void* ptr, int col_id, double px, double py, double pz, const double* axes9, double hx, double hy, int bounded, double margin_offset, int repel_enabled, double repel_strength) {
    if (!ptr || !axes9) return -1;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    pd::Collider c;
    c.col_id = col_id; c.type = pd::COL_PLANE; c.center = {px, py, pz};
    pd::load_mat3(axes9, c.axes); c.half_extents = {hx, hy, 0.0}; c.bounded = (bounded != 0); c.max_radius = std::max(hx, hy);
    c.margin_offset = margin_offset; c.repel_enabled = repel_enabled != 0; c.repel_strength = repel_strength;
    sc->colliders.push_back(std::move(c));
    return static_cast<int>(sc->colliders.size()) - 1;
}

PD_API int pd_scene_add_tri_mesh(
    void* ptr, int col_id, const double* verts, int n_verts, const double* normals, const int* faces, int n_faces,
    const uint8_t* open_flags, const double* verts_next, const double* normals_next, double interp_t, double max_radius,
    int is_submesh, int is_open_sheet, double margin_offset, int repel_enabled, double repel_strength
) {
    if (!ptr || !verts || !normals || !faces || n_verts <= 0 || n_faces <= 0) return -1;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    pd::Collider c;
    c.col_id = col_id; c.type = pd::COL_MESH_TRI; c.max_radius = max_radius;
    c.is_submesh = is_submesh != 0; c.is_open_sheet = is_open_sheet != 0;
    c.margin_offset = margin_offset; c.repel_enabled = repel_enabled != 0; c.repel_strength = repel_strength;
    c.mesh.verts.resize(n_verts); c.mesh.normals.resize(n_verts);
    for (int i = 0; i < n_verts; ++i) {
        c.mesh.verts[i] = {verts[i * 3], verts[i * 3 + 1], verts[i * 3 + 2]};
        c.mesh.normals[i] = {normals[i * 3], normals[i * 3 + 1], normals[i * 3 + 2]};
        c.bb.expand(verts[i * 3], verts[i * 3 + 1], verts[i * 3 + 2]);
    }
    if (verts_next != nullptr) {
        c.mesh.has_next = true; c.mesh.interp_t = interp_t; c.mesh.verts_next.resize(n_verts);
        for (int i = 0; i < n_verts; ++i) {
            c.mesh.verts_next[i] = {verts_next[i * 3], verts_next[i * 3 + 1], verts_next[i * 3 + 2]};
            c.bb.expand(verts_next[i * 3], verts_next[i * 3 + 1], verts_next[i * 3 + 2]);
        }
        if (normals_next != nullptr) {
            c.mesh.has_norm_next = true; c.mesh.normals_next.resize(n_verts);
            for (int i = 0; i < n_verts; ++i) {
                c.mesh.normals_next[i] = {normals_next[i * 3], normals_next[i * 3 + 1], normals_next[i * 3 + 2]};
            }
        }
    }
    c.mesh.faces.reserve(static_cast<size_t>(n_faces) * 3);
    c.mesh.open_flags.reserve(static_cast<size_t>(n_faces));
    for (int ti = 0; ti < n_faces; ++ti) {
        int i0 = faces[ti * 3], i1 = faces[ti * 3 + 1], i2 = faces[ti * 3 + 2];
        if (i0 < 0 || i0 >= n_verts || i1 < 0 || i1 >= n_verts || i2 < 0 || i2 >= n_verts || i0 == i1 || i1 == i2 || i0 == i2) continue;
        c.mesh.faces.push_back(i0); c.mesh.faces.push_back(i1); c.mesh.faces.push_back(i2);
        c.mesh.open_flags.push_back(open_flags ? open_flags[ti] : 0);
    }
    if (c.mesh.faces.empty()) return -1;
    c.mesh.build_bvh();
    sc->colliders.push_back(std::move(c));
    return static_cast<int>(sc->colliders.size()) - 1;
}

PD_API int pd_scene_update_mesh_pair_refit(
    void* ptr, int col_idx, const double* verts, int n_verts, const double* normals,
    const double* verts_next, const double* normals_next, double interp_t
) {
    if (!ptr || !verts || n_verts <= 0) return 0;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    if (col_idx < 0 || col_idx >= static_cast<int>(sc->colliders.size())) return 0;
    auto& c = sc->colliders[col_idx];
    if (c.type != pd::COL_MESH_TRI || static_cast<int>(c.mesh.verts.size()) != n_verts) return 0;
    double v_minx = 1e30, v_miny = 1e30, v_minz = 1e30;
    double v_maxx = -1e30, v_maxy = -1e30, v_maxz = -1e30;
    c.bb = pd::AABB{};
    for (int i = 0; i < n_verts; ++i) {
        double vx = verts[i * 3], vy = verts[i * 3 + 1], vz = verts[i * 3 + 2];
        c.mesh.verts[i] = {vx, vy, vz};
        if (normals) c.mesh.normals[i] = {normals[i * 3], normals[i * 3 + 1], normals[i * 3 + 2]};
        c.bb.expand(vx, vy, vz);
        if (vx < v_minx) v_minx = vx; if (vy < v_miny) v_miny = vy; if (vz < v_minz) v_minz = vz;
        if (vx > v_maxx) v_maxx = vx; if (vy > v_maxy) v_maxy = vy; if (vz > v_maxz) v_maxz = vz;
    }
    if (verts_next != nullptr) {
        c.mesh.has_next = true;
        c.mesh.interp_t = interp_t;
        c.mesh.verts_next.resize(n_verts);
        for (int i = 0; i < n_verts; ++i) {
            c.mesh.verts_next[i] = {verts_next[i * 3], verts_next[i * 3 + 1], verts_next[i * 3 + 2]};
            c.bb.expand(verts_next[i * 3], verts_next[i * 3 + 1], verts_next[i * 3 + 2]);
        }
        if (normals_next != nullptr) {
            c.mesh.has_norm_next = true;
            c.mesh.normals_next.resize(n_verts);
            for (int i = 0; i < n_verts; ++i) {
                c.mesh.normals_next[i] = {normals_next[i * 3], normals_next[i * 3 + 1], normals_next[i * 3 + 2]};
            }
        } else {
            c.mesh.has_norm_next = false;
            c.mesh.normals_next.clear();
        }
    } else {
        c.mesh.has_next = false;
        c.mesh.has_norm_next = false;
        c.mesh.verts_next.clear();
        c.mesh.normals_next.clear();
        c.mesh.interp_t = 0.0;
    }
    double dx_b = v_maxx - v_minx, dy_b = v_maxy - v_miny, dz_b = v_maxz - v_minz;
    c.max_radius = std::max(0.5, 0.5 * std::sqrt(dx_b * dx_b + dy_b * dy_b + dz_b * dz_b));
    c.center = {(v_minx + v_maxx) * 0.5, (v_miny + v_maxy) * 0.5, (v_minz + v_maxz) * 0.5};
    c.mesh.refit_bvh();
    return 1;
}

PD_API int pd_scene_update_analytic_geom(void* ptr, int col_idx, const double* params, int n_params) {
    if (!ptr || !params || n_params <= 0) return 0;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    if (col_idx < 0 || col_idx >= static_cast<int>(sc->colliders.size())) return 0;
    auto& c = sc->colliders[col_idx];
    switch (c.type) {
        case pd::COL_SPHERE: {
            if (n_params < 4) return 0;
            double cx = params[0], cy = params[1], cz = params[2];
            double r = std::max(1e-4, params[3]);
            c.center = {cx, cy, cz}; c.radius = r; c.max_radius = r;
            c.bb = {cx - r, cy - r, cz - r, cx + r, cy + r, cz + r};
            return 1;
        }
        case pd::COL_CAPSULE: {
            if (n_params < 7) return 0;
            double ax = params[0], ay = params[1], az = params[2];
            double bx = params[3], by = params[4], bz = params[5];
            double r = std::max(1e-4, params[6]);
            c.p0 = {ax, ay, az}; c.p1 = {bx, by, bz}; c.radius = r; c.max_radius = r;
            c.bb = {std::min(ax, bx) - r, std::min(ay, by) - r, std::min(az, bz) - r, std::max(ax, bx) + r, std::max(ay, by) + r, std::max(az, bz) + r};
            return 1;
        }
        case pd::COL_TAPERED_CAPSULE:
        case pd::COL_OPEN_SLEEVE: {
            if (n_params < 8) return 0;
            double ax = params[0], ay = params[1], az = params[2];
            double bx = params[3], by = params[4], bz = params[5];
            double r0 = std::max(1e-4, params[6]), r1 = std::max(1e-4, params[7]);
            c.p0 = {ax, ay, az}; c.p1 = {bx, by, bz}; c.r0 = r0; c.r1 = r1;
            c.max_radius = std::max(r0, r1);
            double rm = c.max_radius;
            c.bb = {std::min(ax, bx) - rm, std::min(ay, by) - rm, std::min(az, bz) - rm, std::max(ax, bx) + rm, std::max(ay, by) + rm, std::max(az, bz) + rm};
            return 1;
        }
        case pd::COL_ELLIPSOID: {
            if (n_params < 15) return 0;
            double cx = params[0], cy = params[1], cz = params[2];
            double rx = std::max(1e-4, params[12]), ry = std::max(1e-4, params[13]), rz = std::max(1e-4, params[14]);
            c.center = {cx, cy, cz};
            pd::load_mat3(params + 3, c.axes);
            c.radii = {rx, ry, rz};
            c.max_radius = std::max({rx, ry, rz});
            double ex = std::sqrt((c.axes.r0.x * rx) * (c.axes.r0.x * rx) + (c.axes.r1.x * ry) * (c.axes.r1.x * ry) + (c.axes.r2.x * rz) * (c.axes.r2.x * rz));
            double ey = std::sqrt((c.axes.r0.y * rx) * (c.axes.r0.y * rx) + (c.axes.r1.y * ry) * (c.axes.r1.y * ry) + (c.axes.r2.y * rz) * (c.axes.r2.y * rz));
            double ez = std::sqrt((c.axes.r0.z * rx) * (c.axes.r0.z * rx) + (c.axes.r1.z * ry) * (c.axes.r1.z * ry) + (c.axes.r2.z * rz) * (c.axes.r2.z * rz));
            c.bb = {cx - ex, cy - ey, cz - ez, cx + ex, cy + ey, cz + ez};
            return 1;
        }
        case pd::COL_OBB: {
            if (n_params < 15) return 0;
            double cx = params[0], cy = params[1], cz = params[2];
            double hx = std::max(1e-4, params[12]), hy = std::max(1e-4, params[13]), hz = std::max(1e-4, params[14]);
            c.center = {cx, cy, cz};
            pd::load_mat3(params + 3, c.axes);
            c.ux = c.axes.r0; c.uy = c.axes.r1; c.uz = c.axes.r2;
            c.half_extents = {hx, hy, hz};
            c.max_radius = std::sqrt(hx * hx + hy * hy + hz * hz);
            double ex = std::abs(c.ux.x) * hx + std::abs(c.uy.x) * hy + std::abs(c.uz.x) * hz;
            double ey = std::abs(c.ux.y) * hx + std::abs(c.uy.y) * hy + std::abs(c.uz.y) * hz;
            double ez = std::abs(c.ux.z) * hx + std::abs(c.uy.z) * hy + std::abs(c.uz.z) * hz;
            c.bb = {cx - ex, cy - ey, cz - ez, cx + ex, cy + ey, cz + ez};
            return 1;
        }
        case pd::COL_ARC_SHELL: {
            if (n_params < 15) return 0;
            double ax = params[0], ay = params[1], az = params[2];
            double bx = params[3], by = params[4], bz = params[5];
            double r0 = std::max(1e-4, params[6]), r1 = std::max(1e-4, params[7]);
            c.p0 = {ax, ay, az}; c.p1 = {bx, by, bz}; c.r0 = r0; c.r1 = r1;
            c.max_radius = std::max(r0, r1);
            c.u_axis = {params[8], params[9], params[10]};
            c.v_axis = {params[11], params[12], params[13]};
            c.half_angle_rad = params[14];
            return 1;
        }
        case pd::COL_PLANE: {
            if (n_params < 15) return 0;
            double px = params[0], py = params[1], pz = params[2];
            c.center = {px, py, pz};
            pd::load_mat3(params + 3, c.axes);
            c.half_extents = {params[12], params[13], 0.0};
            c.bounded = (params[14] > 0.5);
            c.max_radius = std::max(params[12], params[13]);
            return 1;
        }
        default:
            return 0;
    }
}

PD_API int pd_scene_update_mesh_verts_refit(void* ptr, int col_idx, const double* verts, int n_verts, const double* normals) {
    return pd_scene_update_mesh_pair_refit(ptr, col_idx, verts, n_verts, normals, nullptr, nullptr, 0.0);
}

PD_API void pd_scene_set_mesh_interp_t(void* ptr, int col_idx, double t) {
    if (!ptr) return;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    if (col_idx >= 0 && col_idx < static_cast<int>(sc->colliders.size())) {
        sc->colliders[col_idx].mesh.interp_t = t;
    }
}

PD_API void pd_resolve_point_soft(void* ptr, const double* in_pt3, int floor_enabled, double floor_z, double margin, double softness, double ref_scale, int sample_id, int fit_rest_pose, int has_com, double com_x, double com_y, int allow_relax_rest, double* out_pt3, double* out_hit_normal3, int* out_has_hit_normal, double* out_max_pen, int* out_soft_hit, double* out_repel3) {
    if (!ptr || !in_pt3 || !out_pt3) return;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    auto r = sc->resolve_point_soft({in_pt3[0], in_pt3[1], in_pt3[2]}, floor_enabled != 0, floor_z, margin, softness, ref_scale, sample_id, fit_rest_pose != 0, has_com != 0, com_x, com_y, allow_relax_rest != 0, sc->default_state);
    out_pt3[0] = r.p.x; out_pt3[1] = r.p.y; out_pt3[2] = r.p.z;
    if (out_hit_normal3) { out_hit_normal3[0] = r.hit_normal.x; out_hit_normal3[1] = r.hit_normal.y; out_hit_normal3[2] = r.hit_normal.z; }
    if (out_has_hit_normal) *out_has_hit_normal = r.has_hit_normal ? 1 : 0;
    if (out_max_pen) *out_max_pen = r.max_pen;
    if (out_soft_hit) *out_soft_hit = r.soft_hit ? 1 : 0;
    if (out_repel3) { out_repel3[0] = r.repel_vec.x; out_repel3[1] = r.repel_vec.y; out_repel3[2] = r.repel_vec.z; }
}

PD_API void pd_resolve_points_batch(void* ptr, int count, const double* in_pts, int floor_enabled, double floor_z, double margin, double softness, double ref_scale, const int* sample_ids, int fit_rest_pose, int has_com, double com_x, double com_y, int allow_relax_rest, double* out_pts, double* out_max_pens) {
    if (!ptr || !in_pts || !out_pts || count <= 0) return;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    for (int i = 0; i < count; ++i) {
        auto r = sc->resolve_point_soft({in_pts[i * 3], in_pts[i * 3 + 1], in_pts[i * 3 + 2]}, floor_enabled != 0, floor_z, margin, softness, ref_scale, sample_ids ? sample_ids[i] : -1, fit_rest_pose != 0, has_com != 0, com_x, com_y, allow_relax_rest != 0, sc->default_state);
        out_pts[i * 3] = r.p.x; out_pts[i * 3 + 1] = r.p.y; out_pts[i * 3 + 2] = r.p.z;
        if (out_max_pens) out_max_pens[i] = r.max_pen;
    }
}

PD_API void pd_resolve_points_batch_v2(void* ptr, int count, const double* in_pts, const double* ref_scales, int floor_enabled, double floor_z, double margin, double softness, const int* sample_ids, int fit_rest_pose, int has_com, double com_x, double com_y, int allow_relax_rest, double* out_pts, double* out_max_pens) {
    if (!ptr || !in_pts || !out_pts || count <= 0) return;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    for (int i = 0; i < count; ++i) {
        double rs = (ref_scales != nullptr) ? ref_scales[i] : 1.0;
        auto r = sc->resolve_point_soft({in_pts[i * 3], in_pts[i * 3 + 1], in_pts[i * 3 + 2]}, floor_enabled != 0, floor_z, margin, softness, rs, sample_ids ? sample_ids[i] : -1, fit_rest_pose != 0, has_com != 0, com_x, com_y, allow_relax_rest != 0, sc->default_state);
        out_pts[i * 3] = r.p.x; out_pts[i * 3 + 1] = r.p.y; out_pts[i * 3 + 2] = r.p.z;
        if (out_max_pens) out_max_pens[i] = r.max_pen;
    }
}

PD_API void pd_resolve_segment_ex(void* ptr, const double* joint3, const double* tip3, double length, const double* vel3, int floor_enabled, double floor_z, double margin, double friction, const double* side_hint3, double softness, int seg_id, double floor_layer_offset, int floor_spread, const double* outward_dir3, int fit_rest_pose, int has_com, double com_x, double com_y, int allow_relax_rest, double* out_tip3, double* out_vel3, int* out_collided, double* out_push3) {
    if (!ptr || !joint3 || !tip3 || !vel3 || !out_tip3 || !out_vel3) return;
    auto* sc = static_cast<pd::CollisionScene*>(ptr);
    pd::Vec3 sh, od;
    auto r = sc->resolve_segment_ex(
        {joint3[0], joint3[1], joint3[2]}, {tip3[0], tip3[1], tip3[2]}, length, {vel3[0], vel3[1], vel3[2]},
        floor_enabled != 0, floor_z, margin, friction,
        side_hint3 ? (sh = {side_hint3[0], side_hint3[1], side_hint3[2]}, &sh) : nullptr,
        softness, seg_id, floor_layer_offset, floor_spread != 0,
        outward_dir3 ? (od = {outward_dir3[0], outward_dir3[1], outward_dir3[2]}, &od) : nullptr,
        fit_rest_pose != 0, has_com != 0, com_x, com_y, allow_relax_rest != 0, sc->default_state);
    out_tip3[0] = r.tip.x; out_tip3[1] = r.tip.y; out_tip3[2] = r.tip.z;
    out_vel3[0] = r.vel.x; out_vel3[1] = r.vel.y; out_vel3[2] = r.vel.z;
    if (out_collided) *out_collided = r.collided ? 1 : 0;
    if (out_push3) { out_push3[0] = r.push_vec.x; out_push3[1] = r.push_vec.y; out_push3[2] = r.push_vec.z; }
}

PD_API void pd_spring_magic_step_chain(void* scene_ptr, int chain_idx, int n_joints, const double* lengths, const double* root3, const double* bf_flat, const double* rels_flat, const double* carry_root3, const double* outward_dir3, const double* params_arr, double* io_tips, double* io_dirs, double* io_sides, double* io_vels, double* out_frames_flat, double* out_pushes_flat, double* out_max_disp, int* out_any_hit) {
    if (!lengths || !root3 || !bf_flat || !rels_flat || !carry_root3 || !params_arr || !io_tips || !io_dirs || !io_sides || !io_vels || !out_frames_flat || n_joints <= 0) return;
    auto* sc = static_cast<pd::CollisionScene*>(scene_ptr);
    pd::SpringParams prm;
    pd::parse_params_36(params_arr, prm);
    std::vector<pd::Mat3> bf(n_joints), rels(n_joints), out_f(n_joints);
    std::vector<pd::Vec3> tips(n_joints), dirs(n_joints), sides(n_joints), vels(n_joints), pushes(n_joints);
    for (int i = 0; i < n_joints; ++i) {
        pd::load_mat3(bf_flat + i * 9, bf[i]);
        pd::load_mat3(rels_flat + i * 9, rels[i]);
        tips[i] = {io_tips[i * 3], io_tips[i * 3 + 1], io_tips[i * 3 + 2]};
        dirs[i] = {io_dirs[i * 3], io_dirs[i * 3 + 1], io_dirs[i * 3 + 2]};
        sides[i] = {io_sides[i * 3], io_sides[i * 3 + 1], io_sides[i * 3 + 2]};
        vels[i] = {io_vels[i * 3], io_vels[i * 3 + 1], io_vels[i * 3 + 2]};
    }
    pd::Vec3 outw;
    pd::ChainCollisionState dummy;
    double max_disp = 0.0;
    bool any_hit = false;
    pd::spring_magic_step_chain_impl(
        sc, sc ? sc->default_state : dummy, chain_idx, n_joints, lengths,
        {root3[0], root3[1], root3[2]}, bf.data(), rels.data(),
        {carry_root3[0], carry_root3[1], carry_root3[2]},
        outward_dir3 ? (outw = {outward_dir3[0], outward_dir3[1], outward_dir3[2]}, &outw) : nullptr,
        nullptr,
        prm, tips.data(), dirs.data(), sides.data(), vels.data(), out_f.data(),
        out_pushes_flat ? pushes.data() : nullptr, max_disp, any_hit);
    for (int i = 0; i < n_joints; ++i) {
        pd::store_mat3(out_f[i], out_frames_flat + i * 9);
        io_tips[i * 3] = tips[i].x; io_tips[i * 3 + 1] = tips[i].y; io_tips[i * 3 + 2] = tips[i].z;
        io_dirs[i * 3] = dirs[i].x; io_dirs[i * 3 + 1] = dirs[i].y; io_dirs[i * 3 + 2] = dirs[i].z;
        io_sides[i * 3] = sides[i].x; io_sides[i * 3 + 1] = sides[i].y; io_sides[i * 3 + 2] = sides[i].z;
        io_vels[i * 3] = vels[i].x; io_vels[i * 3 + 1] = vels[i].y; io_vels[i * 3 + 2] = vels[i].z;
        if (out_pushes_flat) {
            out_pushes_flat[i * 3] = pushes[i].x;
            out_pushes_flat[i * 3 + 1] = pushes[i].y;
            out_pushes_flat[i * 3 + 2] = pushes[i].z;
        }
    }
    if (out_max_disp) *out_max_disp = max_disp;
    if (out_any_hit) *out_any_hit = any_hit ? 1 : 0;
}

PD_API int pd_spring_magic_step_coupled_v2(void* scene_ptr, int n_chains, const int* chain_offsets, const int* chain_lens, const double* lengths_flat, const double* roots_flat, const double* bf_flat, const double* rels_flat, const double* carry_flat, const double* outward_flat, const double* rel_wind_flat, const double* params_arr, const int* weft_pairs, int n_weft_pairs, double weft_strength, double* io_tips_flat, double* io_dirs_flat, double* io_sides_flat, double* io_vels_flat, double* out_frames_flat, double* out_pushes_flat, double* out_max_disp) {
    if (!scene_ptr || n_chains <= 0 || !chain_offsets || !chain_lens || !lengths_flat || !roots_flat || !bf_flat || !rels_flat || !carry_flat || !params_arr || !io_tips_flat || !io_dirs_flat || !io_sides_flat || !io_vels_flat || !out_frames_flat) return -1;
    auto* sc = static_cast<pd::CollisionScene*>(scene_ptr);
    int total_joints = 0;
    for (int c = 0; c < n_chains; ++c) {
        if (chain_lens[c] < 0) return -1;
        total_joints += chain_lens[c];
    }
    if (total_joints <= 0) return -1;
    for (int c = 0; c < n_chains; ++c) {
        if (chain_offsets[c] < 0 || chain_offsets[c] + chain_lens[c] > total_joints) return -1;
    }
    pd::SpringParams prm;
    pd::parse_params_36(params_arr, prm);

    std::vector<pd::Mat3> bf(total_joints), rels(total_joints), out_f(total_joints);
    std::vector<pd::Vec3> tips(total_joints), dirs(total_joints), sides(total_joints), vels(total_joints), pushes(out_pushes_flat ? total_joints : 0), roots(n_chains);
    for (int c = 0; c < n_chains; ++c) roots[c] = {roots_flat[c * 3], roots_flat[c * 3 + 1], roots_flat[c * 3 + 2]};
    for (int i = 0; i < total_joints; ++i) {
        pd::load_mat3(bf_flat + i * 9, bf[i]);
        pd::load_mat3(rels_flat + i * 9, rels[i]);
        tips[i] = {io_tips_flat[i * 3], io_tips_flat[i * 3 + 1], io_tips_flat[i * 3 + 2]};
        dirs[i] = {io_dirs_flat[i * 3], io_dirs_flat[i * 3 + 1], io_dirs_flat[i * 3 + 2]};
        sides[i] = {io_sides_flat[i * 3], io_sides_flat[i * 3 + 1], io_sides_flat[i * 3 + 2]};
        vels[i] = {io_vels_flat[i * 3], io_vels_flat[i * 3 + 1], io_vels_flat[i * 3 + 2]};
    }

    if (sc != nullptr) sc->ensure_chain_states(n_chains);
    std::vector<pd::ChainCollisionState> local_dummies(sc == nullptr ? n_chains : 0);
    std::vector<double> c_disps(n_chains, 0.0);
    std::vector<uint8_t> c_hits(n_chains, 0);

    auto run_chain_range = [&](int c_begin, int c_end) {
        for (int c = c_begin; c < c_end; ++c) {
            int off = chain_offsets[c], nc = chain_lens[c];
            pd::Vec3 raw_carry{carry_flat[c * 3], carry_flat[c * 3 + 1], carry_flat[c * 3 + 2]};
            pd::Vec3 outw;
            const pd::Vec3* outw_p = nullptr;
            if (outward_flat) {
                outw = {outward_flat[c * 3], outward_flat[c * 3 + 1], outward_flat[c * 3 + 2]};
                if (pd::v_len2(outw) > 1e-10) outw_p = &outw;
            }
            pd::Vec3 rwv;
            const pd::Vec3* rwv_p = nullptr;
            if (rel_wind_flat) {
                rwv = {rel_wind_flat[c * 3], rel_wind_flat[c * 3 + 1], rel_wind_flat[c * 3 + 2]};
                if (pd::v_len2(rwv) > 1e-10) rwv_p = &rwv;
            }
            double cd = 0.0;
            bool ch = false;
            pd::ChainCollisionState& st = sc ? sc->chain_states[c] : local_dummies[c];
            pd::spring_magic_step_chain_impl(
                sc, st, c, nc, lengths_flat + off, roots[c], bf.data() + off, rels.data() + off,
                raw_carry, outw_p, rwv_p, prm, tips.data() + off, dirs.data() + off, sides.data() + off,
                vels.data() + off, out_f.data() + off, out_pushes_flat ? (pushes.data() + off) : nullptr, cd, ch);
            c_disps[c] = cd;
            c_hits[c] = ch ? 1 : 0;
        }
    };

    bool has_mesh_col = false;
    if (sc != nullptr) {
        for (const auto& col_chk : sc->colliders) {
            if (col_chk.type == pd::COL_MESH_TRI) {
                has_mesh_col = true;
                break;
            }
        }
    }
    int min_par_chains = has_mesh_col ? 4 : ((total_joints >= 64) ? 8 : (n_chains + 1));
    pd::global_thread_pool().parallel_for(n_chains, min_par_chains, run_chain_range);

    double global_max_disp = 0.0;
    bool global_any_hit = false;
    for (int c = 0; c < n_chains; ++c) {
        global_max_disp = std::max(global_max_disp, c_disps[c]);
        if (c_hits[c]) global_any_hit = true;
    }

    if (prm.col_enabled && sc != nullptr && prm.pin_env > 1e-4 && weft_pairs != nullptr && n_weft_pairs > 0 && weft_strength > 1e-4) {
        if (pd::resolve_weft_bridges_impl(*sc, sc->default_state, n_chains, chain_offsets, chain_lens, lengths_flat, roots.data(), weft_pairs, n_weft_pairs, prm, weft_strength, out_f.data(), tips.data(), dirs.data(), sides.data())) {
            global_any_hit = true;
        }
    }

    if (prm.self_col_radius > 1e-5 && n_chains >= 2 && prm.pin_env > 1e-4) {
        const auto* srd = (sc != nullptr && !sc->self_rest_dists.empty()) ? &sc->self_rest_dists : nullptr;
        pd::resolve_chain_self_collision_impl(srd, n_chains, chain_offsets, chain_lens, lengths_flat, roots.data(), prm.self_col_radius, prm.col_start_joint, out_f.data(), tips.data(), dirs.data(), sides.data());
    }

    for (int i = 0; i < total_joints; ++i) {
        pd::store_mat3(out_f[i], out_frames_flat + i * 9);
        io_tips_flat[i * 3] = tips[i].x; io_tips_flat[i * 3 + 1] = tips[i].y; io_tips_flat[i * 3 + 2] = tips[i].z;
        io_dirs_flat[i * 3] = dirs[i].x; io_dirs_flat[i * 3 + 1] = dirs[i].y; io_dirs_flat[i * 3 + 2] = dirs[i].z;
        io_sides_flat[i * 3] = sides[i].x; io_sides_flat[i * 3 + 1] = sides[i].y; io_sides_flat[i * 3 + 2] = sides[i].z;
        io_vels_flat[i * 3] = vels[i].x; io_vels_flat[i * 3 + 1] = vels[i].y; io_vels_flat[i * 3 + 2] = vels[i].z;
        if (out_pushes_flat) {
            out_pushes_flat[i * 3] = pushes[i].x;
            out_pushes_flat[i * 3 + 1] = pushes[i].y;
            out_pushes_flat[i * 3 + 2] = pushes[i].z;
        }
    }
    if (out_max_disp) *out_max_disp = global_max_disp;
    return global_any_hit ? 1 : 0;
}

PD_API int pd_spring_magic_step_coupled(void* scene_ptr, int n_chains, const int* chain_offsets, const int* chain_lens, const double* lengths_flat, const double* roots_flat, const double* bf_flat, const double* rels_flat, const double* carry_flat, const double* outward_flat, const double* params_arr, const int* weft_pairs, int n_weft_pairs, double weft_strength, double* io_tips_flat, double* io_dirs_flat, double* io_sides_flat, double* io_vels_flat, double* out_frames_flat, double* out_pushes_flat, double* out_max_disp) {
    return pd_spring_magic_step_coupled_v2(
        scene_ptr, n_chains, chain_offsets, chain_lens, lengths_flat, roots_flat, bf_flat, rels_flat,
        carry_flat, outward_flat, nullptr, params_arr, weft_pairs, n_weft_pairs, weft_strength,
        io_tips_flat, io_dirs_flat, io_sides_flat, io_vels_flat, out_frames_flat, out_pushes_flat, out_max_disp
    );
}

PD_API int pd_batch_compute_mesh_normals_v2(
    int n_frames, int orig_nv, int out_nv, int n_faces, int n_welds,
    const double* raw_verts_all,
    const int* group_offsets,
    const int* group_indices,
    const int* faces,
    const int* v_weld_id,
    const int* smooth_adj_offsets,
    const int* smooth_adj_indices,
    int smooth_iters,
    double* out_verts_all,
    double* out_norms_all,
    double* out_aabbs_all
) {
    if (n_frames <= 0 || orig_nv <= 0 || out_nv <= 0 || n_faces <= 0 || n_welds <= 0 ||
        !raw_verts_all || !faces || !v_weld_id || !out_norms_all || !out_aabbs_all) {
        return 0;
    }
    const bool has_groups = (group_offsets != nullptr && group_indices != nullptr);
    const bool has_smooth = (smooth_iters > 0 && smooth_adj_offsets != nullptr && smooth_adj_indices != nullptr);
    if (has_groups && !out_verts_all) return 0;
    if (!has_groups && out_nv != orig_nv) return 0;

    auto worker = [&](int f_begin, int f_end) {
        std::vector<pd::Vec3> weld_norm(static_cast<size_t>(n_welds));
        std::vector<pd::Vec3> weld_unit(static_cast<size_t>(n_welds));
        std::vector<pd::Vec3> weld_tmp(has_smooth ? static_cast<size_t>(n_welds) : 0);
        for (int fi = f_begin; fi < f_end; ++fi) {
            const double* raw_f = raw_verts_all + static_cast<size_t>(fi) * static_cast<size_t>(orig_nv) * 3;
            double* dst_v = out_verts_all ? (out_verts_all + static_cast<size_t>(fi) * static_cast<size_t>(out_nv) * 3) : nullptr;
            double* dst_n = out_norms_all + static_cast<size_t>(fi) * static_cast<size_t>(out_nv) * 3;
            double* dst_bb = out_aabbs_all + static_cast<size_t>(fi) * 6;

            const double* vf = raw_f;
            if (has_groups) {
                for (int gi = 0; gi < out_nv; ++gi) {
                    int g0 = group_offsets[gi];
                    int g1 = group_offsets[gi + 1];
                    int gl = g1 - g0;
                    if (gl <= 1) {
                        int vi = (gl == 1) ? group_indices[g0] : 0;
                        dst_v[gi * 3]     = raw_f[vi * 3];
                        dst_v[gi * 3 + 1] = raw_f[vi * 3 + 1];
                        dst_v[gi * 3 + 2] = raw_f[vi * 3 + 2];
                    } else {
                        double sx = 0.0, sy = 0.0, sz = 0.0;
                        for (int k = g0; k < g1; ++k) {
                            int vi = group_indices[k];
                            sx += raw_f[vi * 3];
                            sy += raw_f[vi * 3 + 1];
                            sz += raw_f[vi * 3 + 2];
                        }
                        double inv_g = 1.0 / static_cast<double>(gl);
                        dst_v[gi * 3]     = sx * inv_g;
                        dst_v[gi * 3 + 1] = sy * inv_g;
                        dst_v[gi * 3 + 2] = sz * inv_g;
                    }
                }
                vf = dst_v;
            } else if (dst_v != nullptr && dst_v != raw_f) {
                std::memcpy(dst_v, raw_f, static_cast<size_t>(out_nv) * 3 * sizeof(double));
                vf = dst_v;
            }

            double minx = 1e30, miny = 1e30, minz = 1e30;
            double maxx = -1e30, maxy = -1e30, maxz = -1e30;
            for (int vi = 0; vi < out_nv; ++vi) {
                double x = vf[vi * 3], y = vf[vi * 3 + 1], z = vf[vi * 3 + 2];
                if (x < minx) minx = x;
                if (y < miny) miny = y;
                if (z < minz) minz = z;
                if (x > maxx) maxx = x;
                if (y > maxy) maxy = y;
                if (z > maxz) maxz = z;
            }
            dst_bb[0] = minx; dst_bb[1] = miny; dst_bb[2] = minz;
            dst_bb[3] = maxx; dst_bb[4] = maxy; dst_bb[5] = maxz;

            for (int wi = 0; wi < n_welds; ++wi) weld_norm[wi] = {0.0, 0.0, 0.0};
            for (int ti = 0; ti < n_faces; ++ti) {
                int i0 = faces[ti * 3], i1 = faces[ti * 3 + 1], i2 = faces[ti * 3 + 2];
                double p0x = vf[i0 * 3], p0y = vf[i0 * 3 + 1], p0z = vf[i0 * 3 + 2];
                double e1x = vf[i1 * 3] - p0x, e1y = vf[i1 * 3 + 1] - p0y, e1z = vf[i1 * 3 + 2] - p0z;
                double e2x = vf[i2 * 3] - p0x, e2y = vf[i2 * 3 + 1] - p0y, e2z = vf[i2 * 3 + 2] - p0z;
                double nx = e1y * e2z - e1z * e2y;
                double ny = e1z * e2x - e1x * e2z;
                double nz = e1x * e2y - e1y * e2x;
                int w0 = v_weld_id[i0], w1 = v_weld_id[i1], w2 = v_weld_id[i2];
                weld_norm[w0].x += nx; weld_norm[w0].y += ny; weld_norm[w0].z += nz;
                weld_norm[w1].x += nx; weld_norm[w1].y += ny; weld_norm[w1].z += nz;
                weld_norm[w2].x += nx; weld_norm[w2].y += ny; weld_norm[w2].z += nz;
            }
            for (int wi = 0; wi < n_welds; ++wi) {
                weld_unit[wi] = pd::v_norm(weld_norm[wi], {0.0, 0.0, 1.0});
            }
            if (has_smooth) {
                for (int sit = 0; sit < smooth_iters; ++sit) {
                    for (int wi = 0; wi < n_welds; ++wi) {
                        int a0 = smooth_adj_offsets[wi];
                        int a1 = smooth_adj_offsets[wi + 1];
                        if (a1 <= a0) {
                            weld_tmp[wi] = weld_unit[wi];
                            continue;
                        }
                        const pd::Vec3& cur = weld_unit[wi];
                        pd::Vec3 acc = cur * 1.5;
                        for (int k = a0; k < a1; ++k) {
                            const pd::Vec3& nb = weld_unit[smooth_adj_indices[k]];
                            if (pd::v_dot(cur, nb) > 0.15) {
                                acc = acc + nb * 0.5;
                            }
                        }
                        weld_tmp[wi] = pd::v_norm(acc, cur);
                    }
                    weld_unit.swap(weld_tmp);
                }
            }
            for (int vi = 0; vi < out_nv; ++vi) {
                const pd::Vec3& u = weld_unit[v_weld_id[vi]];
                dst_n[vi * 3]     = u.x;
                dst_n[vi * 3 + 1] = u.y;
                dst_n[vi * 3 + 2] = u.z;
            }
        }
    };

    pd::global_thread_pool().parallel_for(n_frames, 4, worker);
    return 1;
}

PD_API int pd_batch_compute_mesh_normals(
    int n_frames, int orig_nv, int out_nv, int n_faces, int n_welds,
    const double* raw_verts_all,
    const int* group_offsets,
    const int* group_indices,
    const int* faces,
    const int* v_weld_id,
    double* out_verts_all,
    double* out_norms_all,
    double* out_aabbs_all
) {
    return pd_batch_compute_mesh_normals_v2(
        n_frames, orig_nv, out_nv, n_faces, n_welds,
        raw_verts_all, group_offsets, group_indices, faces, v_weld_id,
        nullptr, nullptr, 0, out_verts_all, out_norms_all, out_aabbs_all
    );
}
