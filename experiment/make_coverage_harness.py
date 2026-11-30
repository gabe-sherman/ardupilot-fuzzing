#!/usr/bin/env python3
"""Turn the shmem harness (built without afl-cc) into a coverage replayer.

The stock harness replays one file and _exit()s, which skips the LLVM profile
writer and pays the ~15 s boot per input. This version boots once, then forks
a child per input file in argv, and each child flushes its profile before
_exit(). Use LLVM_PROFILE_FILE=...%m.profraw so children merge into one file.
"""
import sys

path = sys.argv[1]
src = open(path).read()

old_start = "        static uint8_t buf[MAX_MESSAGES * (HEADER_LEN + MAVLINK_MAX_PAYLOAD_LEN)];"
old_end = "        _exit(0);\n    }\n};"
i = src.index(old_start)
j = src.index(old_end, i) + len(old_end)
assert src.count(old_start) == 1

replay = r'''        for (int a = 1; a < cov_argc; a++) {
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
};'''
src = src[:i] + replay + src[j:]

# The parent stays released (like AFL's fork server); only children re-take it.
old_take = "        loop_sem.take_blocking();\n\n"
assert src.count(old_take) == 1
src = src.replace(old_take, "\n")

decls = '''#include <sys/wait.h>
extern "C" int __llvm_profile_write_file(void);
static int cov_argc;
static char **cov_argv;
'''
src = src.replace("extern const AP_HAL::HAL& hal;", decls + "extern const AP_HAL::HAL& hal;", 1)
old_main = "    input_path = argc > 1 ? argv[1] : nullptr;"
assert src.count(old_main) == 1
src = src.replace(old_main, "    cov_argc = argc;\n    cov_argv = argv;")
open(path, "w").write(src)
