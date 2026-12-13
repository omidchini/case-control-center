#include "link_core.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

size_t format_line(char *out, size_t size, const char *kind, double uptime, const char *text)
{
    int head = snprintf(out, size, "%s\t%.2f\t", kind, uptime);
    if (head < 0 || (size_t)head + 2 > size)
        return 0;
    size_t length = (size_t)head;
    for (const unsigned char *c = (const unsigned char *)text; *c && length + 2 < size; c++)
        out[length++] = (*c < 0x20 || *c == 0x7f) ? ' ' : (char)*c;
    out[length++] = '\n';
    out[length] = '\0';
    return length;
}

static const struct {
    const char *word;
    Command command;
    int takes_argument;
} COMMANDS[] = {
    {"LOG on", COMMAND_LOG_ON, 0}, {"LOG off", COMMAND_LOG_OFF, 0}, {"PING", COMMAND_PING, 0},
    {"PUT", COMMAND_PUT, 1},       {"DATA", COMMAND_DATA, 1},       {"END", COMMAND_END, 0},
    {"READ", COMMAND_READ, 1},     {"RUN", COMMAND_RUN, 1},         {"RESTART", COMMAND_RESTART, 0},
    {"FORGET", COMMAND_FORGET, 0}, {"SHOW", COMMAND_SHOW, 1},     {"DIALS on", COMMAND_DIALS_ON, 0},
    {"DIALS off", COMMAND_DIALS_OFF, 0},
};

Command parse_command(const char *line, const char **argument)
{
    size_t length = strlen(line);
    while (length && (line[length - 1] == '\r' || line[length - 1] == '\n' || line[length - 1] == ' '))
        length--;
    *argument = NULL;
    if (length == 0)
        return COMMAND_NONE;
    for (size_t i = 0; i < sizeof COMMANDS / sizeof COMMANDS[0]; i++) {
        size_t word = strlen(COMMANDS[i].word);
        if (memcmp(line, COMMANDS[i].word, word < length ? word : length) != 0)
            continue;
        if (!COMMANDS[i].takes_argument && length == word)
            return COMMANDS[i].command;
        if (COMMANDS[i].takes_argument && length > word + 1 && line[word] == ' ') {
            *argument = line + word + 1;
            return COMMANDS[i].command;
        }
    }
    return COMMAND_UNKNOWN;
}

int is_update_name(const char *name)
{
    size_t length = strlen(name);
    if (length == 0 || length >= NAME_MAX_BYTES || name[0] == '.' || strcmp(name, "tries") == 0)
        return 0;
    for (const char *c = name; *c; c++)
        if (!((*c >= 'a' && *c <= 'z') || (*c >= '0' && *c <= '9') || *c == '-' || *c == '_' || *c == '.'))
            return 0;
    return 1;
}

int parse_put(const char *argument, Put *put)
{
    char size[24];
    if (sscanf(argument, "%63s %23s %64s", put->name, size, put->sha256) != 3)
        return 0;
    char *end;
    put->size = strtoul(size, &end, 10);
    if (*end || size[0] == '-' || put->size > UPDATE_MAX_BYTES || !is_update_name(put->name))
        return 0;
    if (strlen(put->sha256) != 64 || strspn(put->sha256, "0123456789abcdef") != 64)
        return 0;
    return 1;
}

static const unsigned int SHA256_K[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
};

#define ROTATE(x, n) (((x) >> (n)) | ((x) << (32 - (n))))

static void sha256_block(Sha256 *sha)
{
    unsigned int w[64], v[8];
    for (int i = 0; i < 16; i++)
        w[i] = (unsigned int)sha->block[4 * i] << 24 | (unsigned int)sha->block[4 * i + 1] << 16 |
               (unsigned int)sha->block[4 * i + 2] << 8 | sha->block[4 * i + 3];
    for (int i = 16; i < 64; i++)
        w[i] = w[i - 16] + (ROTATE(w[i - 15], 7) ^ ROTATE(w[i - 15], 18) ^ (w[i - 15] >> 3)) + w[i - 7] +
               (ROTATE(w[i - 2], 17) ^ ROTATE(w[i - 2], 19) ^ (w[i - 2] >> 10));
    memcpy(v, sha->state, sizeof v);
    for (int i = 0; i < 64; i++) {
        unsigned int t1 = v[7] + (ROTATE(v[4], 6) ^ ROTATE(v[4], 11) ^ ROTATE(v[4], 25)) +
                          ((v[4] & v[5]) ^ (~v[4] & v[6])) + SHA256_K[i] + w[i];
        unsigned int t2 = (ROTATE(v[0], 2) ^ ROTATE(v[0], 13) ^ ROTATE(v[0], 22)) +
                          ((v[0] & v[1]) ^ (v[0] & v[2]) ^ (v[1] & v[2]));
        memmove(v + 1, v, 7 * sizeof v[0]);
        v[4] += t1;
        v[0] = t1 + t2;
    }
    for (int i = 0; i < 8; i++)
        sha->state[i] += v[i];
}

void sha256_init(Sha256 *sha)
{
    static const unsigned int start[8] = {0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
                                          0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    memcpy(sha->state, start, sizeof start);
    sha->length = 0;
    sha->used = 0;
}

void sha256_add(Sha256 *sha, const void *bytes, size_t length)
{
    const unsigned char *c = bytes;
    sha->length += length;
    while (length--) {
        sha->block[sha->used++] = *c++;
        if (sha->used == 64) {
            sha256_block(sha);
            sha->used = 0;
        }
    }
}

void sha256_hex(Sha256 *sha, char hex[SHA256_HEX_BYTES])
{
    unsigned long long bits = sha->length * 8;
    unsigned char pad = 0x80;
    sha256_add(sha, &pad, 1);
    pad = 0;
    while (sha->used != 56)
        sha256_add(sha, &pad, 1);
    for (int i = 7; i >= 0; i--) {
        unsigned char byte = (unsigned char)(bits >> (8 * i));
        sha256_add(sha, &byte, 1);
    }
    for (int i = 0; i < 8; i++)
        snprintf(hex + 8 * i, 9, "%08x", sha->state[i]);
}

static const char BASE64[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

size_t base64_encode(const unsigned char *bytes, size_t length, char *out)
{
    size_t written = 0;
    for (size_t i = 0; i < length; i += 3) {
        unsigned int group = (unsigned int)bytes[i] << 16;
        if (i + 1 < length)
            group |= (unsigned int)bytes[i + 1] << 8;
        if (i + 2 < length)
            group |= bytes[i + 2];
        out[written++] = BASE64[group >> 18 & 63];
        out[written++] = BASE64[group >> 12 & 63];
        out[written++] = i + 1 < length ? BASE64[group >> 6 & 63] : '=';
        out[written++] = i + 2 < length ? BASE64[group & 63] : '=';
    }
    out[written] = '\0';
    return written;
}

long base64_decode(const char *text, unsigned char *out, size_t size)
{
    size_t length = strcspn(text, "\r\n");
    if (length % 4)
        return -1;
    size_t written = 0;
    for (size_t i = 0; i < length; i += 4) {
        unsigned int group = 0;
        int padding = 0;
        for (int j = 0; j < 4; j++) {
            char c = text[i + j];
            const char *at = c ? strchr(BASE64, c) : NULL;
            if (c == '=' && i + 4 == length && j >= 2)
                padding++;
            else if (!at || padding)
                return -1;
            group = group << 6 | (unsigned int)(at ? at - BASE64 : 0);
        }
        size_t bytes = 3 - (size_t)padding;
        if (written + bytes > size)
            return -1;
        for (size_t j = 0; j < bytes; j++)
            out[written++] = (unsigned char)(group >> (16 - 8 * j));
    }
    return (long)written;
}

int parse_kmsg(const char *record, size_t length, char *message, size_t size, double *seconds)
{
    const char *end = record + length;
    const char *separator = memchr(record, ';', length);
    if (!separator || size == 0)
        return 0;
    const char *field = record;
    for (int skip = 0; skip < 2; skip++) {
        field = memchr(field, ',', (size_t)(separator - field));
        if (!field)
            return 0;
        field++;
    }
    *seconds = strtoull(field, NULL, 10) / 1e6;
    const char *text = separator + 1;
    const char *newline = memchr(text, '\n', (size_t)(end - text));
    size_t text_length = (size_t)((newline ? newline : end) - text);
    if (text_length >= size)
        text_length = size - 1;
    memcpy(message, text, text_length);
    message[text_length] = '\0';
    return 1;
}

int is_picture_line(const char *message)
{
    return strstr(message, "urx:") != NULL;
}

int is_decoder_line(const char *message)
{
    return strstr(message, "VE real_freq=") != NULL;
}

static long value_after(const char *text, const char *key)
{
    size_t key_length = strlen(key);
    for (const char *line = text; line && *line; line = strchr(line, '\n'), line = line ? line + 1 : NULL)
        if (strncmp(line, key, key_length) == 0 && line[key_length] == ':')
            return strtol(line + key_length + 1, NULL, 10);
    return -1;
}

long meminfo_kb(const char *meminfo, const char *key)
{
    return value_after(meminfo, key);
}

long status_kb(const char *status, const char *key)
{
    return value_after(status, key);
}

int cpu_times(const char *stat, int core, CpuTimes *times)
{
    char name[16];
    snprintf(name, sizeof name, "cpu%d ", core);
    size_t name_length = strlen(name);
    for (const char *line = stat; line && *line; line = strchr(line, '\n'), line = line ? line + 1 : NULL) {
        if (strncmp(line, name, name_length) != 0)
            continue;
        unsigned long long field[8] = {0};
        char *cursor = (char *)line + name_length;
        for (int i = 0; i < 8; i++)
            field[i] = strtoull(cursor, &cursor, 10);
        times->total = 0;
        for (int i = 0; i < 8; i++)
            times->total += field[i];
        times->busy = times->total - field[3] - field[4];
        return 1;
    }
    return 0;
}

int cpu_percent(const CpuTimes *before, const CpuTimes *after)
{
    unsigned long long total = after->total - before->total;
    if (after->total <= before->total || after->busy < before->busy)
        return 0;
    return (int)(((after->busy - before->busy) * 100 + total / 2) / total);
}

void queue_init(Queue *queue)
{
    queue->start = 0;
    queue->length = 0;
    queue->dropped = 0;
}

int queue_push(Queue *queue, const char *line, size_t length)
{
    if (length > QUEUE_BYTES - queue->length) {
        queue->dropped++;
        return 0;
    }
    size_t end = (queue->start + queue->length) % QUEUE_BYTES;
    size_t first = length < QUEUE_BYTES - end ? length : QUEUE_BYTES - end;
    memcpy(queue->bytes + end, line, first);
    memcpy(queue->bytes, line + first, length - first);
    queue->length += length;
    return 1;
}

size_t queue_peek(const Queue *queue, const char **bytes)
{
    *bytes = queue->bytes + queue->start;
    size_t until_wrap = QUEUE_BYTES - queue->start;
    return queue->length < until_wrap ? queue->length : until_wrap;
}

void queue_take(Queue *queue, size_t count)
{
    queue->start = (queue->start + count) % QUEUE_BYTES;
    queue->length -= count;
}
