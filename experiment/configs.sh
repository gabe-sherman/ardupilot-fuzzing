# Experiment configurations: name -> binary and optional custom mutator.
# Sourced by the other scripts. Binaries live in $EXP_ROOT/bin.
: "${AP_FUZZ_ROOT:=$HOME/apfuzz}"
: "${EXP_ROOT:=$AP_FUZZ_ROOT/experiment}"
: "${AFLPP_DIR:=$AP_FUZZ_ROOT/AFLplusplus}"
: "${HOURS:=6}"
: "${TRIALS:=2}"

CONFIGS=(stdin shmem persistent shmem_mut_v1 shmem_mut_v2 shmem_mut_v2_oracles)
declare -A CFG_BIN=(
    [stdin]=stdin [shmem]=shmem [persistent]=persistent
    [shmem_mut_v1]=shmem [shmem_mut_v2]=shmem [shmem_mut_v2_oracles]=oracles
)
declare -A CFG_MUT=( [shmem_mut_v1]=mutator_v1.so [shmem_mut_v2]=mutator_v2.so
    [shmem_mut_v2_oracles]=mutator_v2.so )
