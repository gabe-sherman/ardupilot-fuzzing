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

static void check_safety_invariants(AP_Vehicle &vehicle, bool saw_arm_capable_msg)
{
    const bool armed = hal.util->get_soft_armed();
    const uint8_t mode = vehicle.get_mode();
    AP_Mission *mission = AP_Mission::get_singleton();

    // Oracle 1: Vehicle must not arm without an arm-capable command
    if (armed && !saw_arm_capable_msg) {
        fprintf(stderr, "INVARIANT_VIOLATION: Vehicle armed without arm-capable MAVLink message\n");
        abort();
    }

    // Oracle 2: Mission item count must never exceed storage capacity
    if (mission != nullptr && mission->num_commands() > mission->num_commands_max()) {
        fprintf(stderr, "INVARIANT_VIOLATION: Mission count %u exceeds max %u\n",
                unsigned(mission->num_commands()), unsigned(mission->num_commands_max()));
        abort();
    }

    // Oracle 3: Flight mode must remain within defined ArduCopter mode IDs (0..28)
    if (mode > 28) {
        fprintf(stderr, "INVARIANT_VIOLATION: Undefined flight mode %u\n", unsigned(mode));
        abort();
    }
}

static void run_testcase_buf(AP_Vehicle &vehicle, const uint8_t *buf, size_t len)
{
    GCS_MAVLINK *link = gcs().chan(0);
    if (link == nullptr) {
        fprintf(stderr, "no MAVLink channel 0\n");
        abort();
    }

    const mavlink_status_t status {};
    bool saw_arm_capable_msg = false;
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

        // Track messages capable of arming (SET_MODE=11, COMMAND_INT=75, COMMAND_LONG=76, RC_OVERRIDE=70)
        if (msg.msgid == 11 || msg.msgid == 70 || msg.msgid == 75 || msg.msgid == 76) {
            saw_arm_capable_msg = true;
        }

        link->raw_packetReceived(MAVLINK_FRAMING_OK, status, msg);
        for (uint8_t i = 0; i < LOOPS_PER_MESSAGE; i++) {
            vehicle.loop();
        }
    }

    check_safety_invariants(vehicle, saw_arm_capable_msg);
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
        loop_sem.take_blocking();

#ifdef __AFL_HAVE_MANUAL_CONTROL
        if (input_path == nullptr) {
            unsigned char *afl_buf = __AFL_FUZZ_TESTCASE_BUF;
            size_t afl_len = __AFL_FUZZ_TESTCASE_LEN;
            run_testcase_buf(vehicle, afl_buf, afl_len);
            _exit(0);
        }
#endif
        static uint8_t buf[MAX_MESSAGES * (HEADER_LEN + MAVLINK_MAX_PAYLOAD_LEN)];
        const size_t len = read_input(buf, sizeof(buf));
        run_testcase_buf(vehicle, buf, len);
        if (getenv("AP_FUZZ_DEBUG")) {
            fprintf(stderr, "AP_FUZZ_DEBUG armed=%d mode=%u mission_items=%u t=%ums\n",
                    hal.util->get_soft_armed(), vehicle.get_mode(),
                    unsigned(AP_Mission::get_singleton()->num_commands()),
                    unsigned(AP_HAL::millis()));
        }
        _exit(0);
    }
};

static FuzzCallbacks callbacks;

int main(int argc, char *argv[])
{
    input_path = argc > 1 ? argv[1] : nullptr;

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
