/* Moves the wall clock of a program by TTB_OFFSET seconds. Loaded with LD_PRELOAD.
 *
 * Only the wall clock moves. Monotonic clocks, sleeps and timeouts keep real time, so tests that wait
 * still work. Files written since TTB_START (real time) show moved times too, so "is this file new?"
 * gives the same answer as today. Older files keep their dates.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <semaphore.h>
#include <stdarg.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

#define REAL(name) static __typeof__(&name) real; if (!real) real = dlsym(RTLD_NEXT, #name)
#define WALL(id) ((id) == CLOCK_REALTIME || (id) == CLOCK_REALTIME_COARSE || (id) == CLOCK_TAI)

static long long offset, started;

__attribute__((constructor)) static void setup(void) {
    const char *text = getenv("TTB_OFFSET");
    offset = text ? atoll(text) : 0;
    text = getenv("TTB_START");
    started = text ? atoll(text) : 0;
}

/* The system call, so that nothing here depends on the functions below. */
static long real_clock(clockid_t id, struct timespec *out) {
#if defined(__x86_64__)
    long result;
    __asm__ volatile("syscall" : "=a"(result) : "a"(SYS_clock_gettime), "D"(id), "S"(out) : "rcx", "r11", "memory");
#elif defined(__aarch64__)
    register long number __asm__("x8") = SYS_clock_gettime;
    register long result __asm__("x0") = id;
    register void *target __asm__("x1") = out;
    __asm__ volatile("svc 0" : "+r"(result) : "r"(number), "r"(target) : "memory");
#else
#error "only x86-64 and arm64 are supported"
#endif
    return result;
}

int clock_gettime(clockid_t id, struct timespec *out) {
    long result = real_clock(id, out);
    if (result) {
        errno = -result;
        return -1;
    }
    if (WALL(id)) out->tv_sec += offset;
    return 0;
}

time_t time(time_t *out) {
    struct timespec now;
    clock_gettime(CLOCK_REALTIME_COARSE, &now);
    if (out) *out = now.tv_sec;
    return now.tv_sec;
}

int gettimeofday(struct timeval *restrict out, void *restrict zone) {
    struct timespec now;
    (void)zone;
    if (out) {
        clock_gettime(CLOCK_REALTIME, &now);
        out->tv_sec = now.tv_sec;
        out->tv_usec = now.tv_nsec / 1000;
    }
    return 0;
}

int timespec_get(struct timespec *out, int base) {
    if (base != TIME_UTC) return 0;
    clock_gettime(CLOCK_REALTIME, out);
    return base;
}

/* A deadline on the wall clock goes back to real time. Monotonic deadlines count from boot, so they are small. */
static const struct timespec *deadline(const struct timespec *when, struct timespec *copy) {
    if (!when || when->tv_sec < 1000000000) return when;
    *copy = *when;
    copy->tv_sec -= offset;
    if (copy->tv_sec < 0) copy->tv_sec = 0;
    return copy;
}

int sem_timedwait(sem_t *restrict sem, const struct timespec *restrict when) {
    struct timespec copy;
    REAL(sem_timedwait);
    return real(sem, deadline(when, &copy));
}

int pthread_mutex_timedlock(pthread_mutex_t *restrict mutex, const struct timespec *restrict when) {
    struct timespec copy;
    REAL(pthread_mutex_timedlock);
    return real(mutex, deadline(when, &copy));
}

int pthread_cond_timedwait(pthread_cond_t *restrict cond, pthread_mutex_t *restrict mutex,
                           const struct timespec *restrict when) {
    static __typeof__(&pthread_cond_timedwait) real;
    struct timespec copy;
#ifdef __GLIBC__
    /* glibc on x86-64 has two versions of this function, and the older one has another cond layout. */
    if (!real) real = dlvsym(RTLD_NEXT, "pthread_cond_timedwait", "GLIBC_2.3.2");
#endif
    if (!real) real = dlsym(RTLD_NEXT, "pthread_cond_timedwait");
    return real(cond, mutex, deadline(when, &copy));
}

int clock_nanosleep(clockid_t id, int flags, const struct timespec *when, struct timespec *left) {
    struct timespec copy;
    REAL(clock_nanosleep);
    return real(id, flags, WALL(id) && (flags & TIMER_ABSTIME) ? deadline(when, &copy) : when, left);
}

#ifdef __GLIBC__
#if __GLIBC_PREREQ(2, 30)
int sem_clockwait(sem_t *restrict sem, clockid_t id, const struct timespec *restrict when) {
    struct timespec copy;
    REAL(sem_clockwait);
    return real(sem, id, deadline(when, &copy));
}

int pthread_cond_clockwait(pthread_cond_t *restrict cond, pthread_mutex_t *restrict mutex, clockid_t id,
                           const struct timespec *restrict when) {
    struct timespec copy;
    REAL(pthread_cond_clockwait);
    return real(cond, mutex, id, deadline(when, &copy));
}
#endif
#endif

static int is_new(long long seconds) {
    struct timespec now;
    if (!offset || seconds < started) return 0;
    real_clock(CLOCK_REALTIME, &now);
    return seconds <= now.tv_sec + 1;
}

static int move_stat(int result, struct stat *out) {
    if (!result) {
        if (is_new(out->st_mtim.tv_sec)) out->st_mtim.tv_sec += offset;
        if (is_new(out->st_atim.tv_sec)) out->st_atim.tv_sec += offset;
        if (is_new(out->st_ctim.tv_sec)) out->st_ctim.tv_sec += offset;
    }
    return result;
}

static void move_statx(struct statx *out) {
    if (is_new(out->stx_mtime.tv_sec)) out->stx_mtime.tv_sec += offset;
    if (is_new(out->stx_atime.tv_sec)) out->stx_atime.tv_sec += offset;
    if (is_new(out->stx_ctime.tv_sec)) out->stx_ctime.tv_sec += offset;
    if (is_new(out->stx_btime.tv_sec)) out->stx_btime.tv_sec += offset;
}

/* struct stat and struct stat64 are the same on 64-bit systems. */
#define STAT(name, type, params, ...) \
    int name params { REAL(name); return move_stat(real(__VA_ARGS__), (struct stat *)out); }

STAT(stat, stat, (const char *restrict path, struct stat *restrict out), path, out)
STAT(lstat, stat, (const char *restrict path, struct stat *restrict out), path, out)
STAT(fstat, stat, (int fd, struct stat *out), fd, out)
STAT(fstatat, stat, (int fd, const char *restrict path, struct stat *restrict out, int flags), fd, path, out, flags)
#ifdef __GLIBC__
STAT(stat64, stat64, (const char *restrict path, struct stat64 *restrict out), path, out)
STAT(lstat64, stat64, (const char *restrict path, struct stat64 *restrict out), path, out)
STAT(fstat64, stat64, (int fd, struct stat64 *out), fd, out)
STAT(fstatat64, stat64, (int fd, const char *restrict path, struct stat64 *restrict out, int flags), fd, path, out, flags)

/* Programs built for glibc before 2.33 read file times through these. */
#define OLD_STAT(name, params, ...)                                               \
    int name params;                                                              \
    int name params {                                                             \
        static int(*real) params;                                                 \
        if (!real) real = dlsym(RTLD_NEXT, #name);                                \
        return move_stat(real(__VA_ARGS__), out);                                 \
    }

OLD_STAT(__xstat, (int version, const char *path, struct stat *out), version, path, out)
OLD_STAT(__xstat64, (int version, const char *path, struct stat *out), version, path, out)
OLD_STAT(__lxstat, (int version, const char *path, struct stat *out), version, path, out)
OLD_STAT(__lxstat64, (int version, const char *path, struct stat *out), version, path, out)
OLD_STAT(__fxstat, (int version, int fd, struct stat *out), version, fd, out)
OLD_STAT(__fxstat64, (int version, int fd, struct stat *out), version, fd, out)
OLD_STAT(__fxstatat, (int version, int fd, const char *path, struct stat *out, int flags), version, fd, path, out, flags)
OLD_STAT(__fxstatat64, (int version, int fd, const char *path, struct stat *out, int flags), version, fd, path, out, flags)
#endif

int statx(int fd, const char *restrict path, int flags, unsigned int mask, struct statx *restrict out) {
    REAL(statx);
    int result = real(fd, path, flags, mask, out);
    if (!result) move_statx(out);
    return result;
}

/* Node.js reads file times and some programs read the clock through syscall(). */
long syscall(long number, ...) {
    static long (*real)(long, ...);
    long a[6];
    va_list args;
    va_start(args, number);
    for (int i = 0; i < 6; i++) a[i] = va_arg(args, long);
    va_end(args);
    if (!real) real = dlsym(RTLD_NEXT, "syscall");
    if (number == SYS_clock_gettime) return clock_gettime((clockid_t)a[0], (struct timespec *)a[1]);
    long result = real(number, a[0], a[1], a[2], a[3], a[4], a[5]);
    if (number == SYS_statx && !result) move_statx((struct statx *)a[4]);
    return result;
}
