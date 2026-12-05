#include <AP_HAL/AP_HAL.h>
#include <AP_Mission/AP_Mission.h>
#include <AP_Scheduler/AP_Scheduler.h>
#include <AP_Vehicle/AP_Vehicle.h>
#include <GCS_MAVLink/GCS.h>

#include <limits.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#ifdef __AFL_HAVE_MANUAL_CONTROL
__AFL_FUZZ_INIT();
#endif

#include <sys/wait.h>
extern "C" int __llvm_profile_write_file(void);
static int cov_argc;
static char **cov_argv;
extern const AP_HAL::HAL& hal;

static const uint32_t WARMUP_MS = 60000;
static const uint8_t LOOPS_PER_MESSAGE = 4;
static const uint8_t MAX_MESSAGES = 64;
static const size_t HEADER_LEN = 6;

static const char *input_path;

extern "C" [[noreturn]] void __wrap__ZN6AP_HAL5panicEPKcz(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    fprintf(stderr, "PANIC: ");
    vfprintf(stderr, fmt, ap);
    fprintf(stderr, "\n");
    va_end(ap);
    abort();
}

static size_t read_input(uint8_t *buf, size_t size)
{
    FILE *f = input_path ? fopen(input_path, "rb") : stdin;
    if (f == nullptr) {
        perror(input_path);
        _exit(1);
    }
    const size_t len = fread(buf, 1, size, f);
    if (input_path) {
        fclose(f);
    }
    return len;
}

static void run_testcase_buf(AP_Vehicle &vehicle, const uint8_t *buf, size_t len)
{
    GCS_MAVLINK *link = gcs().chan(0);
    if (link == nullptr) {
        fprintf(stderr, "no MAVLink channel 0\n");
        abort();
    }

    const mavlink_status_t status {};
    size_t off = 0;
    for (uint8_t n = 0; n < MAX_MESSAGES && len - off >= HEADER_LEN; n++) {
        const uint8_t *h = &buf[off];
        off += HEADER_LEN;

        mavlink_message_t msg {};
        msg.magic = MAVLINK_STX;
        msg.sysid = h[0];
        msg.compid = h[1];
        msg.msgid = h[2] | (h[3] << 8) | (uint32_t(h[4]) << 16);
        msg.len = MIN(size_t(h[5]), len - off);
        memcpy(_MAV_PAYLOAD_NON_CONST(&msg), &buf[off], msg.len);
        off += msg.len;

        link->raw_packetReceived(MAVLINK_FRAMING_OK, status, msg);
        for (uint8_t i = 0; i < LOOPS_PER_MESSAGE; i++) {
            vehicle.loop();
        }
    }
}

class FuzzCallbacks : public AP_HAL::HAL::Callbacks {
public:
    void setup() override {
        AP::vehicle()->setup();
    }

    void loop() override {
        AP_Vehicle &vehicle = *AP::vehicle();
        while (AP_HAL::millis() < WARMUP_MS) {
            vehicle.loop();
        }
        HAL_Semaphore &loop_sem = AP::scheduler().get_semaphore();
        loop_sem.give();
#ifdef __AFL_HAVE_MANUAL_CONTROL
        __AFL_INIT();
#endif

#ifdef __AFL_HAVE_MANUAL_CONTROL
        if (input_path == nullptr) {
            unsigned char *afl_buf = __AFL_FUZZ_TESTCASE_BUF;
            if (true) {
                size_t afl_len = __AFL_FUZZ_TESTCASE_LEN;
                run_testcase_buf(vehicle, afl_buf, afl_len);
            }
            _exit(0);
        }
#endif
        for (int a = 1; a < cov_argc; a++) {
            const pid_t pid = fork();
            if (pid == 0) {
                loop_sem.take_blocking();
                input_path = cov_argv[a];
                static uint8_t buf[MAX_MESSAGES * (HEADER_LEN + MAVLINK_MAX_PAYLOAD_LEN)];
                const size_t len = read_input(buf, sizeof(buf));
                run_testcase_buf(vehicle, buf, len);
                __llvm_profile_write_file();
                _exit(0);
            }
            int st = 0;
            waitpid(pid, &st, 0);
            if (!WIFEXITED(st) || WEXITSTATUS(st) != 0) {
                fprintf(stderr, "coverage: %s did not exit cleanly (status %d)\n", cov_argv[a], st);
            }
        }
        _exit(0);
    }
};

static FuzzCallbacks callbacks;

int main(int argc, char *argv[])
{
    cov_argc = argc;
    cov_argv = argv;

    static char defaults[PATH_MAX];
    const ssize_t n = readlink("/proc/self/exe", defaults, sizeof(defaults) - 32);
    if (n <= 0) {
        perror("readlink /proc/self/exe");
        return 1;
    }
    defaults[n] = '\0';
    strcat(defaults, ".parm");

    const char *instance = getenv("AP_FUZZ_INSTANCE");
    const char *null_port = "udpclient:127.0.0.1:9";
    const char *sitl_argv[] = {
        argv[0],
        "--model", "quad",
        "--speedup", "100000",
        "--wipe",
        "--instance", instance ? instance : "0",
        "--defaults", defaults,
        "--serial0", null_port, "--serial1", null_port, "--serial2", null_port,
        "--serial5", null_port, "--serial6", null_port, "--serial7", null_port,
        "--serial8", null_port,
        nullptr,
    };
    hal.run(ARRAY_SIZE(sitl_argv) - 1, (char * const *)sitl_argv, &callbacks);
    return 0;
}
