#include "afl-fuzz.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define MAX_MSGS 64
#define HDR_LEN 6
#define MAX_PAYLOAD 255
#define MAX_OUT_SIZE (MAX_MSGS * (HDR_LEN + MAX_PAYLOAD))

typedef struct {
    uint8_t sysid;
    uint8_t compid;
    uint32_t msgid;
    uint8_t len;
    uint8_t payload[MAX_PAYLOAD];
} mav_rec_t;

typedef struct {
    uint8_t *out_buf;
    uint32_t rng_state;
} my_mutator_t;

static const struct { uint32_t id; uint8_t len; } KNOWN_MSGS[] = {
    {0, 9}, {11, 6}, {20, 20}, {21, 2}, {23, 23},
    {39, 37}, {43, 2}, {44, 5}, {45, 3}, {47, 4},
    {48, 21}, {69, 11}, {70, 18}, {73, 38}, {75, 35},
    {76, 33}, {84, 53}, {110, 254}, {126, 79},
};
#define NUM_KNOWN (sizeof(KNOWN_MSGS) / sizeof(KNOWN_MSGS[0]))

static inline uint32_t xorshift32(my_mutator_t *m) {
    uint32_t x = m->rng_state;
    x ^= x << 13; x ^= x >> 17; x ^= x << 5;
    return m->rng_state = x;
}

void *afl_custom_init(afl_state_t *afl, unsigned int seed) {
    (void)afl;
    my_mutator_t *m = calloc(1, sizeof(my_mutator_t));
    if (!m) return NULL;
    m->out_buf = malloc(MAX_OUT_SIZE);
    m->rng_state = seed ? seed : 0x12345678;
    return m;
}

static size_t parse_records(const uint8_t *buf, size_t size, mav_rec_t *recs) {
    size_t off = 0, count = 0;
    while (count < MAX_MSGS && size - off >= HDR_LEN) {
        const uint8_t *h = buf + off;
        off += HDR_LEN;
        mav_rec_t *r = &recs[count++];
        r->sysid  = h[0];
        r->compid = h[1];
        r->msgid  = h[2] | ((uint32_t)h[3] << 8) | ((uint32_t)h[4] << 16);
        size_t rem = size - off;
        r->len = (h[5] < rem) ? h[5] : (uint8_t)rem;
        if (r->len > 0) memcpy(r->payload, buf + off, r->len);
        off += r->len;
    }
    return count;
}

static size_t serialize_records(const mav_rec_t *recs, size_t count,
                                uint8_t *out, size_t max_size) {
    size_t off = 0;
    for (size_t i = 0; i < count; i++) {
        if (off + HDR_LEN + recs[i].len > max_size) break;
        out[off++] = recs[i].sysid;
        out[off++] = recs[i].compid;
        out[off++] = recs[i].msgid & 0xFF;
        out[off++] = (recs[i].msgid >> 8) & 0xFF;
        out[off++] = (recs[i].msgid >> 16) & 0xFF;
        out[off++] = recs[i].len;
        if (recs[i].len > 0) {
            memcpy(out + off, recs[i].payload, recs[i].len);
            off += recs[i].len;
        }
    }
    return off;
}

size_t afl_custom_fuzz(void *data, uint8_t *buf, size_t buf_size,
                       uint8_t **out_buf, uint8_t *add_buf,
                       size_t add_buf_size, size_t max_size) {
    my_mutator_t *m = (my_mutator_t *)data;
    mav_rec_t recs[MAX_MSGS];
    size_t n = parse_records(buf, buf_size, recs);

    if (n == 0) {
        recs[0].sysid = 255; recs[0].compid = 190;
        recs[0].msgid = 0; recs[0].len = 9;
        memset(recs[0].payload, 0, 9);
        n = 1;
    }

    uint32_t op = xorshift32(m) % 6;
    size_t idx = xorshift32(m) % n;

    if (op == 0 && recs[idx].len > 0) {
        size_t p = xorshift32(m) % recs[idx].len;
        recs[idx].payload[p] ^= (uint8_t)(1 << (xorshift32(m) % 8));
    } else if (op == 1 && n < MAX_MSGS) {
        size_t k = xorshift32(m) % NUM_KNOWN;
        mav_rec_t *r = &recs[n++];
        r->sysid = 255; r->compid = 190;
        r->msgid = KNOWN_MSGS[k].id;
        r->len   = KNOWN_MSGS[k].len;
        for (size_t i = 0; i < r->len; i++) r->payload[i] = (uint8_t)xorshift32(m);
    } else if (op == 2 && n > 1) {
        size_t idx2 = xorshift32(m) % n;
        mav_rec_t tmp = recs[idx]; recs[idx] = recs[idx2]; recs[idx2] = tmp;
    } else if (op == 3 && n < MAX_MSGS) {
        recs[n++] = recs[idx];
    } else if (op == 4 && n > 1) {
        memmove(&recs[idx], &recs[idx + 1], (n - idx - 1) * sizeof(mav_rec_t));
        n--;
    } else if (op == 5 && add_buf && add_buf_size >= HDR_LEN && n < MAX_MSGS) {
        mav_rec_t add_recs[MAX_MSGS];
        size_t an = parse_records(add_buf, add_buf_size, add_recs);
        if (an > 0) recs[n++] = add_recs[xorshift32(m) % an];
    }

    size_t limit = max_size < MAX_OUT_SIZE ? max_size : MAX_OUT_SIZE;
    size_t out_len = serialize_records(recs, n, m->out_buf, limit);
    *out_buf = m->out_buf;
    return out_len;
}

void afl_custom_deinit(void *data) {
    my_mutator_t *m = (my_mutator_t *)data;
    if (m) { free(m->out_buf); free(m); }
}
